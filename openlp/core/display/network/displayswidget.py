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
        if hasattr(Registry(), 'service_list'):
            Registry().register_function('network_screens_changed', self.refresh)
            Registry().register_function('config_screen_changed', self.refresh)
        self._timer_id = self.startTimer(REFRESH_MS)
        self.refresh()

    def timerEvent(self, event):
        """
        Refresh now and then, for the download progress of the displays
        """
        if event.timerId() == self._timer_id and self.list_widget.isVisible():
            self.refresh()

    def stop_refreshing(self):
        if self._timer_id:
            self.killTimer(self._timer_id)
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
