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
Test the network displays in the Projector/Smart TV Controller list
"""
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtCore, QtWidgets

from openlp.core.common.registry import Registry
from openlp.core.display.network.displayswidget import ID_ROLE, NetworkDisplayList, device_type_name, \
    display_rows, is_network_item, row_text, status_text
from openlp.core.display.screens import Screen, ScreenList


@pytest.fixture
def rooms(registry, settings):
    """A laptop and three TVs: the church (the display, connected), the mothers' room (connected) and the entrance
    (offline, saved because it has a chosen size)"""
    screen_list = ScreenList()
    screen_list.screens = [Screen(0, QtCore.QRect(0, 0, 1366, 768), is_primary=True)]
    church, _ = screen_list.add_network_screen('tv-church', 'Church', 1920, 1080, '10.0.0.10')
    screen_list.add_network_screen('tv-mothers', "Mothers' room", 1280, 720, '10.0.0.11')
    entrance, _ = screen_list.add_network_screen('tv-entrance', 'Entrance', 1920, 1080, '10.0.0.12')
    entrance.custom_geometry = QtCore.QRect(0, 0, 1280, 720)
    screen_list.set_network_screen_offline('tv-entrance')
    screen_list.set_display_screen(church.number)
    manager = MagicMock(**{'is_blank.return_value': False})
    manager.server.client_status.return_value = [
        {'id': 'tv-church', 'address': '10.0.0.10', 'capabilities': {'device': 'androidtv'},
         'progress': {'items_ready': 3, 'items_total': 5}},
        {'id': 'tv-mothers', 'address': '10.0.0.11', 'capabilities': {'device': 'browser'}, 'progress': {}}]
    Registry().register('network_display_manager', manager)
    yield screen_list, manager
    screen_list.screens = []


@pytest.fixture
def panel(rooms):
    """The Projector/Smart TV Controller list with one projector row, and the network displays added to it"""
    list_widget = QtWidgets.QListWidget()
    list_widget.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
    projector = QtWidgets.QListWidgetItem('Hall projector\nProjector (PJLink) - 10.0.0.50', list_widget)
    projector.setData(ID_ROLE, MagicMock(name='ProjectorItem'))
    network_list = NetworkDisplayList(list_widget)
    network_list.stop_refreshing()
    yield list_widget, network_list
    list_widget.deleteLater()


def select(list_widget, *receiver_ids):
    for row in range(list_widget.count()):
        item = list_widget.item(row)
        item.setSelected(is_network_item(item) and item.data(ID_ROLE).receiver_id in receiver_ids)


def test_device_type_name():
    """
    Test the type shown for each kind of receiver
    """
    assert device_type_name('androidtv') == 'Smart TV'
    assert device_type_name('browser') == 'Web browser'
    assert device_type_name('projector') == 'Network projector'
    assert device_type_name('') == 'Network display'


def test_display_rows(rooms):
    """
    Test that every room is listed with its type and state
    """
    rows = {row['id']: row for row in display_rows()}
    assert set(rows) == {'tv-church', 'tv-mothers', 'tv-entrance'}
    assert rows['tv-church']['is_display'] and rows['tv-church']['connected']
    assert rows['tv-church']['cache'] == '3/5' and rows['tv-church']['type'] == 'Smart TV'
    assert rows['tv-mothers']['type'] == 'Web browser'
    assert not rows['tv-entrance']['online'] and rows['tv-entrance']['type'] == 'Network display'
    assert rows['tv-entrance']['size'] == '1280 x 720'
    assert row_text(rows['tv-church']) == \
        'Church (network)\nSmart TV - Display, connected, service 3/5 - 10.0.0.10 - 1920 x 1080'


def test_status_text():
    """
    Test the status part of a row
    """
    row = {'is_display': True, 'connected': True, 'online': True, 'cache': '3/5'}
    assert status_text(row) == 'Display, connected, service 3/5'
    assert status_text({'is_display': False, 'connected': False, 'online': False, 'cache': ''}) == 'Offline'
    assert status_text({'is_display': False, 'connected': False, 'online': True, 'cache': ''}) == 'Found'
    assert status_text({'is_display': False, 'connected': True, 'online': True, 'cache': '', 'blank': True}) == \
        'Connected, blanked'


def test_rooms_join_the_projector_list(panel):
    """
    Test that the rooms are added to the list next to the projector, and removed again when they go away
    """
    list_widget, network_list = panel
    assert list_widget.count() == 4
    assert not is_network_item(list_widget.item(0))
    assert len(network_list.network_items()) == 3
    church = [item for item in network_list.network_items() if item.data(ID_ROLE).receiver_id == 'tv-church'][0]
    assert church.font().bold()
    ScreenList().set_network_screen_offline('tv-mothers')
    network_list.refresh()
    assert list_widget.count() == 3
    assert list_widget.item(0).text().startswith('Hall projector')


def test_selection_is_kept(panel):
    """
    Test that refreshing keeps the selected rooms selected
    """
    list_widget, network_list = panel
    select(list_widget, 'tv-mothers', 'tv-entrance')
    network_list.refresh()
    assert sorted(screen.receiver_id for screen in network_list.selected_screens()) == ['tv-entrance', 'tv-mothers']


def test_blank_identify_and_forget(panel, rooms):
    """
    Test that the selected rooms are blanked and identified, and that a saved room that is switched off can be
    forgotten while the display is kept
    """
    list_widget, network_list = panel
    screen_list, manager = rooms
    select(list_widget, 'tv-entrance', 'tv-church')
    network_list.blank_selected(True)
    assert sorted(call.args[0].receiver_id for call in manager.set_blank.call_args_list) == ['tv-church',
                                                                                             'tv-entrance']
    network_list.identify()
    assert manager.identify.call_count == 2
    network_list.forget_selected()
    assert screen_list.get_network_screen('tv-entrance') is None
    assert screen_list.get_network_screen('tv-church') is not None


def test_use_as_display(panel, rooms):
    """
    Test that "Use as display" makes the room the saved display without the "screen setup changed" message
    """
    list_widget, network_list = panel
    screen_list, _ = rooms
    main_window = MagicMock(should_show_screen_change_message=True)
    Registry().register('main_window', main_window)
    changed = MagicMock()
    Registry().register_function('config_screen_changed', changed)
    select(list_widget, 'tv-mothers')
    network_list.use_as_display()
    assert screen_list.current.receiver_id == 'tv-mothers'
    assert main_window.should_show_screen_change_message is False
    changed.assert_called_once()
    saved = Registry().get('settings').value('core/screens')
    assert any((value.get('network') or {}).get('id') == 'tv-mothers' and value['is_display']
               for value in saved.values())


def test_power_selected(panel, rooms):
    """
    Test that the selected rooms are paused, put in standby or switched on, and that the status says so
    """
    list_widget, network_list = panel
    _, manager = rooms
    select(list_widget, 'tv-mothers')
    network_list.set_power_selected('standby')
    assert manager.set_power.call_args.args[0].receiver_id == 'tv-mothers'
    assert manager.set_power.call_args.args[1] == 'standby'
    row = {'is_display': False, 'connected': True, 'online': True, 'cache': '', 'power': 'paused'}
    assert status_text(row) == 'Connected, paused'


def test_projector_toolbar_drives_displays(panel):
    """
    Test that the Projector/Smart TV Controller's buttons act on the selected displays
    """
    from openlp.core.projectors.manager import ProjectorManager
    list_widget, network_list = panel
    manager = MagicMock(projector_list_widget=list_widget, network_displays=MagicMock())
    manager.selected_projector_items.return_value = []
    for handler, power in ((ProjectorManager.on_connect_projector, 'on'),
                           (ProjectorManager.on_disconnect_projector, 'paused'),
                           (ProjectorManager.on_poweron_projector, 'on'),
                           (ProjectorManager.on_poweroff_projector, 'standby')):
        handler(manager)
        manager.network_displays.set_power_selected.assert_called_with(power)
    ProjectorManager.on_blank_projector(manager)
    manager.network_displays.blank_selected.assert_called_with(True)
    ProjectorManager.on_show_projector(manager)
    manager.network_displays.blank_selected.assert_called_with(False)


def test_toolbar_labels_follow_the_selection():
    """
    Test that with only displays selected no button speaks of a projector, and that projectors keep their names
    """
    from openlp.core.projectors.manager import toolbar_labels
    for text, tooltip in toolbar_labels('display').values():
        assert 'projector' not in text.lower() and 'projector' not in tooltip.lower()
    assert toolbar_labels('display')['poweroff_projector'][0] == 'Put the selected display in standby'
    assert toolbar_labels('projector')['connect_projector'][0] == 'Connect the selected projector'
    assert toolbar_labels('mixed')['blank_projector_multiple'][0] == 'Blank the selected projectors and displays'


def test_display_information(rooms):
    """
    Test the information shown for a display, connected or not
    """
    from openlp.core.display.network.displayswidget import display_information, show_information
    screen_list, manager = rooms
    manager.server.client_status.return_value = [
        {'id': 'tv-church', 'address': '10.0.0.10', 'protocol': 2, 'width': 3840, 'height': 2160,
         'capabilities': {'device': 'androidtv', 'codecs': ['h264', 'hevc'], 'audio': True,
                          'mac': 'a4:5e:60:12:34:56'}}]
    church = screen_list.get_network_screen('tv-church')
    html = display_information(church)
    for text in ('Church (network)', 'Smart TV', '10.0.0.10', '3840 x 2160', 'H264, HEVC', 'a4:5e:60:12:34:56'):
        assert text in html
    assert 'not connected' in display_information(screen_list.get_network_screen('tv-entrance'))
    with patch('openlp.core.display.network.displayswidget.QtWidgets.QMessageBox.information') as mocked_info:
        show_information([church])
    mocked_info.assert_called_once()
    manager.identify.assert_called_once_with(church)
