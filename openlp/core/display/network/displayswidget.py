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
The :mod:`~openlp.core.display.network.displayswidget` module puts the network displays into the Projector/Smart TV
Controller panel's list, next to the projectors: every TV, receiver app or projector on the network, its type, whether
it is connected, whether it is the display, whether it is blanked and how much of the service it has downloaded. The
panel's toolbar works on them too (Blank, Show, information, Delete).
"""
from PySide6 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList
from openlp.core.ui.icons import UiIcons
from openlp.core.widgets.toolbar import OpenLPToolbar

REFRESH_MS = 2000
ID_ROLE = QtCore.Qt.ItemDataRole.UserRole


def _manager():
    registry = Registry()
    if hasattr(registry, 'service_list') and registry.has('network_display_manager'):
        return registry.get('network_display_manager')
    return None


def device_type_name(device):
    """
    The type shown for a network display, from the "device" its receiver reports

    :param str device: e.g. 'androidtv', 'browser', 'windows', 'kiosk', 'projector', or '' when unknown
    :rtype: str
    """
    names = {
        'androidtv': translate('OpenLP.NetworkDisplays', 'Smart TV'),
        'tv': translate('OpenLP.NetworkDisplays', 'Smart TV'),
        'browser': translate('OpenLP.NetworkDisplays', 'Web browser'),
        'windows': translate('OpenLP.NetworkDisplays', 'Windows receiver'),
        'kiosk': translate('OpenLP.NetworkDisplays', 'Receiver (kiosk)'),
        'projector': translate('OpenLP.NetworkDisplays', 'Network projector'),
    }
    return names.get((device or '').lower(), translate('OpenLP.NetworkDisplays', 'Network display'))


def toolbar_labels(kind):
    """
    The toolbar's labels for what is selected, so a display is never called a projector.

    :param str kind: 'projector' (projectors only, or nothing), 'display' (network displays only) or 'mixed'
    :return: {action name: (text, tooltip)}
    :rtype: dict
    """
    if kind == 'display':
        one, many = translate('OpenLP.ProjectorManager', 'display'), translate('OpenLP.ProjectorManager', 'displays')
    elif kind == 'mixed':
        one = many = translate('OpenLP.ProjectorManager', 'projectors and displays')
    else:
        one = translate('OpenLP.ProjectorManager', 'projector')
        many = translate('OpenLP.ProjectorManager', 'projectors')
    labels = {
        'connect_projector': translate('OpenLP.ProjectorManager', 'Connect the selected {what}'),
        'connect_projector_multiple': translate('OpenLP.ProjectorManager', 'Connect the selected {whats}'),
        'disconnect_projector': translate('OpenLP.ProjectorManager', 'Disconnect the selected {what}'),
        'disconnect_projector_multiple': translate('OpenLP.ProjectorManager', 'Disconnect the selected {whats}'),
        'poweron_projector': translate('OpenLP.ProjectorManager', 'Switch on the selected {what}'),
        'poweron_projector_multiple': translate('OpenLP.ProjectorManager', 'Switch on the selected {whats}'),
        'poweroff_projector': translate('OpenLP.ProjectorManager', 'Put the selected {what} in standby'),
        'poweroff_projector_multiple': translate('OpenLP.ProjectorManager', 'Put the selected {whats} in standby'),
        'blank_projector': translate('OpenLP.ProjectorManager', 'Blank the selected {what}'),
        'blank_projector_multiple': translate('OpenLP.ProjectorManager', 'Blank the selected {whats}'),
        'show_projector': translate('OpenLP.ProjectorManager', 'Show the selected {what} again'),
        'show_projector_multiple': translate('OpenLP.ProjectorManager', 'Show the selected {whats} again'),
    }
    result = {name: (text.format(what=one, whats=many),) * 2 for name, text in labels.items()}
    if kind == 'display':
        result['delete_projector'] = (translate('OpenLP.ProjectorManager', 'Forget the selected display'),) * 2
        result['view_projector'] = (translate('OpenLP.ProjectorManager', 'Information about the selected display'),
                                    translate('OpenLP.ProjectorManager', 'Show information about the selected display, '
                                              'and show its name on it.'))
    else:
        result['delete_projector'] = (translate('OpenLP.ProjectorManager', 'Delete Projector'),
                                      translate('OpenLP.ProjectorManager', 'Delete selected projector.'))
        result['view_projector'] = (translate('OpenLP.ProjectorManager', 'View Projector'),
                                    translate('OpenLP.ProjectorManager', 'View selected projector information.'))
    return result


class NetworkDisplayEntry(object):
    """
    What a network display's row in the Projector/Smart TV Controller list holds (projector rows hold a ProjectorItem)
    """
    def __init__(self, receiver_id):
        self.receiver_id = receiver_id

    @property
    def screen(self):
        return ScreenList().get_network_screen(self.receiver_id)


def is_network_item(list_item):
    """
    Is this row of the Projector/Smart TV Controller list a network display?
    """
    return list_item is not None and isinstance(list_item.data(ID_ROLE), NetworkDisplayEntry)


def display_rows():
    """
    One row per network display: its screen in the screen list joined with what its connection reports.

    :return: dicts with id, name, type, address, size, is_display, online, connected, cache (text) and blank
    :rtype: list[dict]
    """
    manager = _manager()
    clients = {}
    if manager is not None and manager.server is not None:
        for status in manager.server.client_status():
            clients[status.get('id') or 'ip-{address}'.format(address=status.get('address'))] = status
    rows = []
    for screen in ScreenList().network_screens:
        client = clients.get(screen.receiver_id)
        geometry = screen.display_geometry
        cache = ''
        device = ''
        if client is not None:
            device = (client.get('capabilities') or {}).get('device', '')
            progress = client.get('progress') or {}
            if progress.get('items_total'):
                cache = '{ready}/{total}'.format(ready=progress.get('items_ready', 0), total=progress['items_total'])
        rows.append({'id': screen.receiver_id, 'name': str(screen), 'address': screen.address,
                     'type': device_type_name(device), 'device': device,
                     'size': '{width} x {height}'.format(width=geometry.width(), height=geometry.height()),
                     'is_display': screen.is_display, 'online': screen.is_online, 'connected': client is not None,
                     'cache': cache, 'number': screen.number,
                     'blank': bool(manager is not None and manager.is_blank(screen)),
                     'power': manager.power(screen) if manager is not None else 'on'})
    return rows


def status_text(row):
    """
    The status of one network display, for example "Display, connected, service 3/5"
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
    if row.get('power') == 'paused':
        parts.append(translate('OpenLP.NetworkDisplays', 'paused'))
    elif row.get('power') == 'standby':
        parts.append(translate('OpenLP.NetworkDisplays', 'standby'))
    if row.get('blank'):
        parts.append(translate('OpenLP.NetworkDisplays', 'blanked'))
    if row['cache']:
        parts.append(translate('OpenLP.NetworkDisplays', 'service {progress}').format(progress=row['cache']))
    text = ', '.join(parts)
    return text[0].upper() + text[1:]


def row_text(row):
    """
    The two lines of a network display's row: its name, then its type, status, address and size
    """
    details = [row['type'], status_text(row)]
    if row['address']:
        details.append(row['address'])
    details.append(row['size'])
    return '{name}\n{details}'.format(name=row['name'], details=' - '.join(details))


def identify_screens(screens):
    """
    Show each display's name on the display itself
    """
    manager = _manager()
    if manager is not None:
        for screen in screens:
            manager.identify(screen)


def display_information(screen):
    """
    What is known about one network display, as HTML for an information window

    :param openlp.core.display.screens.NetworkScreen screen: The display
    :rtype: str
    """
    row = next((row for row in display_rows() if row['id'] == screen.receiver_id), None)
    client = {}
    manager = _manager()
    if manager is not None and manager.server is not None:
        for status in manager.server.client_status():
            if (status.get('id') or 'ip-' + status.get('address', '')) == screen.receiver_id:
                client = status
    capabilities = client.get('capabilities') or {}
    unknown = translate('OpenLP.NetworkDisplays', 'unknown')
    facts = [
        (translate('OpenLP.NetworkDisplays', 'Name'), str(screen)),
        (translate('OpenLP.NetworkDisplays', 'Type'), row['type'] if row else unknown),
        (translate('OpenLP.NetworkDisplays', 'Status'), status_text(row) if row else unknown),
        (translate('OpenLP.NetworkDisplays', 'Address'), screen.address or unknown),
        (translate('OpenLP.NetworkDisplays', 'Live display drawn at'), row['size'] if row else unknown),
        (translate('OpenLP.NetworkDisplays', 'Screen of the display'),
         '{width} x {height}'.format(width=client['width'], height=client['height'])
         if client.get('width') else unknown),
        (translate('OpenLP.NetworkDisplays', 'Receiver protocol'), str(client.get('protocol', unknown))),
        (translate('OpenLP.NetworkDisplays', 'Plays videos'),
         ', '.join(codec.upper() for codec in capabilities.get('codecs', [])) or unknown),
        (translate('OpenLP.NetworkDisplays', 'Sound'),
         {True: translate('OpenLP.NetworkDisplays', 'yes'), False: translate('OpenLP.NetworkDisplays', 'muted')}.get(
             capabilities.get('audio'), unknown)),
        (translate('OpenLP.NetworkDisplays', 'Network (MAC) address'), capabilities.get('mac') or unknown),
        (translate('OpenLP.NetworkDisplays', 'Id'), screen.receiver_id),
    ]
    html = ''.join('<b>{title}</b>: {value}<br />'.format(title=title, value=value) for title, value in facts)
    if not client:
        html += '<br />' + translate('OpenLP.NetworkDisplays', 'The display is not connected now.')
    return html


def show_information(screens, parent=None):
    """
    Show the information window of each display, and its name on the display itself
    """
    identify_screens(screens)
    for screen in screens:
        QtWidgets.QMessageBox.information(parent, translate('OpenLP.NetworkDisplays', 'Display information'),
                                          display_information(screen))


def blank_screens(screens, is_blank):
    """
    Black out displays (for example the entrance), or show the live output on them again
    """
    manager = _manager()
    if manager is not None:
        for screen in screens:
            manager.set_blank(screen, is_blank)


def set_screens_power(screens, power):
    """
    Connect / switch on ('on'), disconnect ('paused') or put in standby ('standby') displays
    """
    manager = _manager()
    if manager is not None:
        for screen in screens:
            manager.set_power(screen, power)


def forget_screens(screens):
    """
    Forget displays that are not the display: their saved size is removed, and they disappear from the lists when they
    are switched off. They come back when they are found again.
    """
    screen_list = ScreenList()
    for screen in screens:
        if screen.is_display:
            continue
        screen.custom_geometry = None
        if not screen.is_online:
            screen_list.set_network_screen_offline(screen.receiver_id)
    Registry().get('settings').setValue('core/screens', screen_list.screen_settings_dict())


class NetworkDisplayList(QtCore.QObject):
    """
    Keeps the network displays' rows in a list widget (the Projector/Smart TV Controller list) up to date, and carries
    out the actions on them. Rows of projectors in the same list are left alone.
    """

    def __init__(self, list_widget, parent=None):
        super().__init__(parent)
        self.list_widget = list_widget
        self._registered = hasattr(Registry(), 'service_list')
        if self._registered:
            Registry().register_function('network_screens_changed', self.refresh)
            Registry().register_function('config_screen_changed', self.refresh)
            # A list in a dialog (the first time wizard) goes away before OpenLP does
            list_widget.destroyed.connect(lambda *args: self.unregister())
        self._timer_id = self.startTimer(REFRESH_MS)
        self.refresh()

    def timerEvent(self, event):
        """
        Refresh now and then, for the download progress of the displays
        """
        if event.timerId() == self._timer_id and self.list_widget.isVisible():
            self.refresh()

    def unregister(self, *args):
        """
        Stop following changes (the list widget is gone)
        """
        if self._registered:
            self._registered = False
            Registry().remove_function('network_screens_changed', self.refresh)
            Registry().remove_function('config_screen_changed', self.refresh)
        self.stop_refreshing()

    def stop_refreshing(self):
        if self._timer_id:
            try:
                self.killTimer(self._timer_id)
            except RuntimeError:
                pass        # already being deleted together with its widget
            self._timer_id = 0

    # ------------------------------------------------------------------ rows
    def network_items(self):
        return [self.list_widget.item(row) for row in range(self.list_widget.count())
                if is_network_item(self.list_widget.item(row))]

    def refresh(self):
        """
        Add, update and remove the network displays' rows; the selection is kept
        """
        rows = {row['id']: row for row in display_rows()}
        existing = {item.data(ID_ROLE).receiver_id: item for item in self.network_items()}
        for receiver_id, item in existing.items():
            if receiver_id not in rows:
                self.list_widget.takeItem(self.list_widget.row(item))
        for receiver_id, row in rows.items():
            item = existing.get(receiver_id)
            if item is None:
                item = QtWidgets.QListWidgetItem(UiIcons().desktop, '')
                item.setData(ID_ROLE, NetworkDisplayEntry(receiver_id))
                item.setToolTip(translate('OpenLP.NetworkDisplays',
                                          'Blank and Show work on this display; double-click shows its name on it.'))
                self.list_widget.addItem(item)
            text = row_text(row)
            if item.text() != text:
                item.setText(text)
            font = item.font()
            if font.bold() != row['is_display']:
                font.setBold(row['is_display'])
                item.setFont(font)

    # ------------------------------------------------------------------ selection
    def selected_screens(self):
        """
        The network screens selected in the list
        """
        screens = [item.data(ID_ROLE).screen for item in self.list_widget.selectedItems() if is_network_item(item)]
        return [screen for screen in screens if screen is not None]

    # ------------------------------------------------------------------ actions
    def identify(self, screens=None):
        """
        Show each selected display's name on the display itself
        """
        identify_screens(self.selected_screens() if screens is None else screens)

    def blank_selected(self, is_blank):
        """
        Black out the selected displays (for example the entrance) or show the live output on them again
        """
        blank_screens(self.selected_screens(), is_blank)
        self.refresh()

    def set_power_selected(self, power):
        """
        Connect ('on'), disconnect ('paused'), switch on ('on') or put in standby ('standby') the selected displays
        """
        set_screens_power(self.selected_screens(), power)
        self.refresh()

    def use_as_display(self, screen=None):
        """
        Make a network display the display, save it, and rebuild the live display for it
        """
        screens = self.selected_screens()
        screen = screen or (screens[0] if screens else None)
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

    def forget_selected(self):
        """
        Forget the selected displays that are not the display: their saved size is removed, and they disappear from the
        list when they are switched off. They come back when they are found again.
        """
        forget_screens(self.selected_screens())
        self.refresh()

    def context_menu(self, point, item):
        """
        The right-click menu of a network display's row
        """
        screen = item.data(ID_ROLE).screen
        if screen is None:
            return
        menu = QtWidgets.QMenu(self.list_widget)
        menu.addAction(UiIcons().info, translate('OpenLP.NetworkDisplays', 'Information...'),
                       lambda: show_information([screen], self.list_widget))
        menu.addAction(UiIcons().desktop, translate('OpenLP.NetworkDisplays', 'Identify'),
                       lambda: self.identify([screen]))
        use_action = menu.addAction(translate('OpenLP.NetworkDisplays', 'Use as display'),
                                    lambda: self.use_as_display(screen))
        use_action.setEnabled(not screen.is_display)
        menu.addSeparator()
        menu.addAction(UiIcons().blank, translate('OpenLP.NetworkDisplays', 'Blank this display'),
                       lambda: self.blank_selected(True))
        menu.addAction(translate('OpenLP.NetworkDisplays', 'Show the live output'),
                       lambda: self.blank_selected(False))
        menu.addSeparator()
        menu.addAction(translate('OpenLP.NetworkDisplays', 'Pause (disconnect)'),
                       lambda: self.set_power_selected('paused'))
        menu.addAction(translate('OpenLP.NetworkDisplays', 'Standby'), lambda: self.set_power_selected('standby'))
        menu.addAction(translate('OpenLP.NetworkDisplays', 'Switch on / resume'), lambda: self.set_power_selected('on'))
        menu.addSeparator()
        forget_action = menu.addAction(UiIcons().delete, translate('OpenLP.NetworkDisplays', 'Forget this display'),
                                       self.forget_selected)
        forget_action.setEnabled(not screen.is_display)
        menu.exec(self.list_widget.mapToGlobal(point))


class NetworkDisplaysPanel(QtWidgets.QWidget):
    """
    The network displays with the Projector/Smart TV Controller's toolbar and list rows, for places that show only
    network displays (Settings -> Screens). The buttons have the same names, icons and labels as in the panel.
    """
    # Toolbar buttons in the Projector/Smart TV Controller's order: (name, icon)
    BUTTONS = (('delete_projector', 'delete'), ('view_projector', 'info'), None,
               ('connect_projector', 'projector_select_connect'),
               ('disconnect_projector', 'projector_select_disconnect'), None,
               ('poweron_projector', 'projector_power_on'), ('poweroff_projector', 'projector_power_off'), None,
               ('blank_projector', 'blank'), ('show_projector', 'desktop'), None,
               ('use_display', 'live'))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('network_displays_panel')
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.toolbar = OpenLPToolbar(self)
        self.toolbar.setObjectName('network_displays_toolbar')
        handlers = {
            'delete_projector': lambda: self._act(forget_screens),
            'view_projector': lambda: self._act(show_information, self),
            'connect_projector': lambda: self._act(set_screens_power, 'on'),
            'disconnect_projector': lambda: self._act(set_screens_power, 'paused'),
            'poweron_projector': lambda: self._act(set_screens_power, 'on'),
            'poweroff_projector': lambda: self._act(set_screens_power, 'standby'),
            'blank_projector': lambda: self._act(blank_screens, True),
            'show_projector': lambda: self._act(blank_screens, False),
            'use_display': self.on_use_as_display,
        }
        for button in self.BUTTONS:
            if button is None:
                self.toolbar.addSeparator()
                continue
            name, icon = button
            self.toolbar.add_toolbar_action(name, icon=getattr(UiIcons(), icon), triggers=handlers[name])
        layout.addWidget(self.toolbar)
        self.list_widget = QtWidgets.QListWidget(self)
        self.list_widget.setObjectName('network_displays_list')
        self.list_widget.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_widget.setAlternatingRowColors(True)
        self.list_widget.setIconSize(QtCore.QSize(90, 50))
        self.list_widget.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        layout.addWidget(self.list_widget)
        self.displays = NetworkDisplayList(self.list_widget, self)
        self.list_widget.customContextMenuRequested.connect(self.on_context_menu)
        self.list_widget.itemDoubleClicked.connect(
            lambda item: self.displays.identify([item.data(ID_ROLE).screen]))
        self.list_widget.itemSelectionChanged.connect(self.update_buttons)
        self.on_use_as_display_requested = None     # set by a settings page that applies the display itself
        self.retranslate_ui()
        self.update_buttons()

    def retranslate_ui(self):
        labels = toolbar_labels('display')
        labels['use_display'] = (translate('OpenLP.NetworkDisplays', 'Use the selected display as the display'),) * 2
        for name, (text, tooltip) in labels.items():
            action = self.toolbar.actions_map.get(name)
            if action is not None:
                action.setText(text)
                action.setToolTip(tooltip)

    def refresh(self):
        self.displays.refresh()
        self.update_buttons()

    def selected_screens(self):
        return self.displays.selected_screens()

    def _act(self, action, *args):
        screens = self.selected_screens()
        if screens:
            action(screens, *args)
        self.refresh()

    def on_use_as_display(self):
        screens = self.selected_screens()
        if len(screens) != 1:
            return
        if self.on_use_as_display_requested is not None:
            self.on_use_as_display_requested(screens[0])
        else:
            self.displays.use_as_display(screens[0])
        self.refresh()

    def on_context_menu(self, point):
        item = self.list_widget.itemAt(point)
        if item is not None:
            self.displays.context_menu(point, item)
            self.refresh()

    def update_buttons(self):
        screens = self.selected_screens()
        has_manager = _manager() is not None
        for name, action in self.toolbar.actions_map.items():
            enabled = bool(screens) and has_manager
            if name == 'delete_projector':
                enabled = bool(screens) and not any(screen.is_display for screen in screens)
            elif name == 'use_display':
                enabled = len(screens) == 1 and not screens[0].is_display
            action.setEnabled(enabled)
