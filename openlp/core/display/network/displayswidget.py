# -*- coding: utf-8 -*-

##########################################################################
# OpenLP - Open Source Lyrics Projection                                 #
# ---------------------------------------------------------------------- #
# Copyright (c) 2008 OpenLP Developers                                   #
# ---------------------------------------------------------------------- #
# This program is free software: you can redistribute it and/or modify   #
# it under the terms of the GNU General Public License as published by   #
# the Free Software Foundation, either version 3 of the License, or      #
# (at your option) any later version.                                    #
#                                                                        #
# This program is distributed in the hope that it will be useful,        #
# but WITHOUT ANY WARRANTY; without even the implied warranty of         #
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the          #
# GNU General Public License for more details.                           #
#                                                                        #
# You should have received a copy of the GNU General Public License      #
# along with this program.  If not, see <https://www.gnu.org/licenses/>. #
##########################################################################
"""
The :mod:`~openlp.core.display.network.displayswidget` module contains the list of network displays shown in the
Projector Controller panel: every TV, receiver app or projector on the network, whether it is connected, whether it is
the display, and how much of the service it has downloaded.
"""
from PySide6 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList

REFRESH_MS = 2000
ID_ROLE = QtCore.Qt.ItemDataRole.UserRole


def _manager():
    registry = Registry()
    if hasattr(registry, 'service_list') and registry.has('network_display_manager'):
        return registry.get('network_display_manager')
    return None


def display_rows():
    """
    One row per network display: its screen in the screen list joined with what its connection reports.

    :return: dicts with id, name, address, size, is_display, online, connected, device and cache (text)
    :rtype: list[dict]
    """
    manager = _manager()
    clients = {}
    if manager is not None and manager.server is not None:
        for status in manager.server.client_status():
            if status.get('id'):
                clients[status['id']] = status
            else:
                clients['ip-{address}'.format(address=status.get('address'))] = status
    rows = []
    for screen in ScreenList().network_screens:
        client = clients.get(screen.receiver_id)
        geometry = screen.display_geometry
        cache = ''
        if client is not None:
            progress = client.get('progress') or {}
            if progress.get('items_total'):
                cache = '{ready}/{total}'.format(ready=progress.get('items_ready', 0), total=progress['items_total'])
        rows.append({'id': screen.receiver_id, 'name': str(screen), 'address': screen.address,
                     'size': '{width} x {height}'.format(width=geometry.width(), height=geometry.height()),
                     'is_display': screen.is_display, 'online': screen.is_online, 'connected': client is not None,
                     'device': (client or {}).get('capabilities', {}).get('device', '') if client else '',
                     'cache': cache, 'number': screen.number,
                     'blank': bool(manager is not None and manager.is_blank(screen))})
    return rows


class NetworkDisplaysWidget(QtWidgets.QWidget):
    """
    The network displays, for the Projector Controller panel
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('network_displays_widget')
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(2)
        header = QtWidgets.QHBoxLayout()
        self.title_label = QtWidgets.QLabel(self)
        self.title_label.setObjectName('network_displays_title')
        font = self.title_label.font()
        font.setBold(True)
        self.title_label.setFont(font)
        header.addWidget(self.title_label, 1)
        self.identify_button = QtWidgets.QToolButton(self)
        self.identify_button.setObjectName('network_displays_identify')
        self.identify_button.clicked.connect(self.on_identify)
        header.addWidget(self.identify_button)
        self.use_button = QtWidgets.QToolButton(self)
        self.use_button.setObjectName('network_displays_use')
        self.use_button.clicked.connect(self.on_use_as_display)
        header.addWidget(self.use_button)
        layout.addLayout(header)
        self.tree = QtWidgets.QTreeWidget(self)
        self.tree.setObjectName('network_displays_tree')
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setAlternatingRowColors(True)
        self.tree.setColumnCount(4)
        self.tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.on_context_menu)
        self.tree.itemDoubleClicked.connect(lambda *args: self.on_identify())
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        layout.addWidget(self.tree)
        self.empty_label = QtWidgets.QLabel(self)
        self.empty_label.setObjectName('network_displays_empty')
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)
        self.retranslate_ui()
        if hasattr(Registry(), 'service_list'):
            Registry().register_function('network_screens_changed', self.refresh)
            Registry().register_function('config_screen_changed', self.refresh)
        self._timer_id = self.startTimer(REFRESH_MS)
        self.refresh()

    def timerEvent(self, event):
        """
        Refresh now and then, for the download progress of the displays
        """
        if event.timerId() == self._timer_id and self.isVisible():
            self.refresh()

    def stop_refreshing(self):
        if self._timer_id:
            self.killTimer(self._timer_id)
            self._timer_id = 0

    def retranslate_ui(self):
        self.title_label.setText(translate('OpenLP.NetworkDisplays', 'Network displays'))
        self.identify_button.setText(translate('OpenLP.NetworkDisplays', 'Identify'))
        self.identify_button.setToolTip(translate('OpenLP.NetworkDisplays', 'Show the name on the selected display'))
        self.use_button.setText(translate('OpenLP.NetworkDisplays', 'Use as display'))
        self.use_button.setToolTip(translate('OpenLP.NetworkDisplays',
                                             'Show the live output on the network displays, drawn for this one'))
        self.tree.setHeaderLabels([translate('OpenLP.NetworkDisplays', 'Name'),
                                   translate('OpenLP.NetworkDisplays', 'Status'),
                                   translate('OpenLP.NetworkDisplays', 'Address'),
                                   translate('OpenLP.NetworkDisplays', 'Size')])

    @staticmethod
    def status_text(row):
        """
        The status of one display, for example "Display, connected, service 3/5"
        """
        parts = []
        if row['is_display']:
            parts.append(translate('OpenLP.NetworkDisplays', 'Display'))
        if row['connected']:
            parts.append(translate('OpenLP.NetworkDisplays', 'connected'))
        elif row['online']:
            parts.append(translate('OpenLP.NetworkDisplays', 'found'))
        else:
            parts.append(translate('OpenLP.NetworkDisplays', 'offline'))
        if row.get('blank'):
            parts.append(translate('OpenLP.NetworkDisplays', 'blanked'))
        if row['cache']:
            parts.append(translate('OpenLP.NetworkDisplays', 'service {progress}').format(progress=row['cache']))
        text = ', '.join(parts)
        return text[0].upper() + text[1:]

    def refresh(self):
        """
        Show the network displays as they are now, keeping the selection
        """
        selected = set(item.data(0, ID_ROLE) for item in self.tree.selectedItems())
        current = self.selected_id()
        rows = display_rows()
        self.tree.clear()
        for row in rows:
            item = QtWidgets.QTreeWidgetItem([row['name'], self.status_text(row), row['address'] or '', row['size']])
            item.setData(0, ID_ROLE, row['id'])
            if row['is_display']:
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
            if not row['online'] and not row['connected']:
                for column in range(4):
                    item.setForeground(column, self.palette().brush(QtGui.QPalette.ColorGroup.Disabled,
                                                                    QtGui.QPalette.ColorRole.Text))
            self.tree.addTopLevelItem(item)
            if row['id'] in selected:
                item.setSelected(True)
            if row['id'] == current:
                self.tree.setCurrentItem(item, 0, QtCore.QItemSelectionModel.SelectionFlag.NoUpdate)
        for column in range(4):
            self.tree.resizeColumnToContents(column)
        manager = _manager()
        if rows:
            self.empty_label.setVisible(False)
        else:
            urls = ', '.join(manager.urls()) if manager is not None and manager.is_running() else ''
            if urls:
                text = translate('OpenLP.NetworkDisplays', 'No displays found yet. Open {urls} on a TV, or start '
                                                           'the OpenLP receiver app.').format(urls=urls)
            else:
                text = translate('OpenLP.NetworkDisplays', 'Displays on the network are switched off '
                                                           '(Settings - Screens).')
            self.empty_label.setText(text)
            self.empty_label.setVisible(True)
        self._update_buttons()

    def selected_id(self):
        items = self.tree.selectedItems()
        return items[0].data(0, ID_ROLE) if items else None

    def selected_screens(self):
        """
        The network screens selected in the list
        """
        screen_list = ScreenList()
        screens = [screen_list.get_network_screen(item.data(0, ID_ROLE)) for item in self.tree.selectedItems()]
        return [screen for screen in screens if screen is not None]

    def blank_selected(self, is_blank):
        """
        Black out the selected displays (for example the entrance) or show the live output on them again
        """
        manager = _manager()
        if manager is None:
            return
        for screen in self.selected_screens():
            manager.set_blank(screen, is_blank)
        self.refresh()

    def forget_selected(self):
        """
        Forget the selected displays that are not the display: their saved size is removed, and they disappear from the
        list when they are switched off. They come back when they are found again.
        """
        screen_list = ScreenList()
        for screen in self.selected_screens():
            if screen.is_display:
                continue
            screen.custom_geometry = None
            if not screen.is_online:
                screen_list.set_network_screen_offline(screen.receiver_id)
        Registry().get('settings').setValue('core/screens', screen_list.screen_settings_dict())
        self.refresh()

    def _selected_screen(self):
        receiver_id = self.selected_id()
        return ScreenList().get_network_screen(receiver_id) if receiver_id else None

    def _update_buttons(self):
        screen = self._selected_screen()
        self.identify_button.setEnabled(screen is not None and _manager() is not None)
        self.use_button.setEnabled(screen is not None and not screen.is_display and
                                   len(self.tree.selectedItems()) == 1)

    def on_identify(self):
        screen = self._selected_screen()
        manager = _manager()
        if screen is not None and manager is not None:
            manager.identify(screen)

    def on_use_as_display(self):
        """
        Make the selected network display the display, save it, and rebuild the live display for it
        """
        screen = self._selected_screen()
        if screen is None:
            return
        screen_list = ScreenList()
        screen_list.set_display_screen(screen.number)
        Registry().get('settings').setValue('core/screens', screen_list.screen_settings_dict())
        registry = Registry()
        main_window = registry.get('main_window') if registry.has('main_window') else None
        if main_window is not None:
            # The user changed it here on purpose: no "the screen setup has changed" message
            main_window.should_show_screen_change_message = False
        Registry().execute('config_screen_changed')
        self.refresh()

    def on_context_menu(self, point):
        item = self.tree.itemAt(point)
        if item is None:
            return
        self.tree.setCurrentItem(item)
        menu = QtWidgets.QMenu(self)
        menu.addAction(self.identify_button.text(), self.on_identify)
        use_action = menu.addAction(self.use_button.text(), self.on_use_as_display)
        use_action.setEnabled(self.use_button.isEnabled())
        menu.addSeparator()
        menu.addAction(translate('OpenLP.NetworkDisplays', 'Blank this display'), lambda: self.blank_selected(True))
        menu.addAction(translate('OpenLP.NetworkDisplays', 'Show the live output'),
                       lambda: self.blank_selected(False))
        menu.exec(self.tree.viewport().mapToGlobal(point))
