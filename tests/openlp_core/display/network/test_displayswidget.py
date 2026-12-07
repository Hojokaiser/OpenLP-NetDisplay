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
Test the list of network displays in the Projector Controller panel
"""
from unittest.mock import MagicMock

import pytest
from PySide6 import QtCore

from openlp.core.common.registry import Registry
from openlp.core.display.network.displayswidget import NetworkDisplaysWidget, display_rows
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
    manager = MagicMock()
    manager.server.client_status.return_value = [
        {'id': 'tv-church', 'address': '10.0.0.10', 'capabilities': {'device': 'androidtv'},
         'progress': {'items_ready': 3, 'items_total': 5}},
        {'id': 'tv-mothers', 'address': '10.0.0.11', 'capabilities': {}, 'progress': {}}]
    manager.urls.return_value = ['http://10.0.0.2:4318/']
    Registry().register('network_display_manager', manager)
    yield screen_list, manager
    screen_list.screens = []


def test_display_rows(rooms):
    """
    Test that every room is listed with its state
    """
    rows = {row['id']: row for row in display_rows()}
    assert set(rows) == {'tv-church', 'tv-mothers', 'tv-entrance'}
    assert rows['tv-church']['is_display'] and rows['tv-church']['connected']
    assert rows['tv-church']['cache'] == '3/5' and rows['tv-church']['device'] == 'androidtv'
    assert rows['tv-mothers']['connected'] and not rows['tv-mothers']['is_display']
    assert not rows['tv-entrance']['online'] and not rows['tv-entrance']['connected']
    assert rows['tv-entrance']['size'] == '1280 x 720'


def test_status_text():
    """
    Test the status column
    """
    row = {'is_display': True, 'connected': True, 'online': True, 'cache': '3/5'}
    assert NetworkDisplaysWidget.status_text(row) == 'Display, connected, service 3/5'
    row = {'is_display': False, 'connected': False, 'online': False, 'cache': ''}
    assert NetworkDisplaysWidget.status_text(row) == 'Offline'
    row = {'is_display': False, 'connected': False, 'online': True, 'cache': ''}
    assert NetworkDisplaysWidget.status_text(row) == 'Found'


def test_widget_lists_rooms_and_keeps_selection(rooms):
    """
    Test that the widget shows every room and keeps the selected one when it refreshes
    """
    widget = NetworkDisplaysWidget()
    widget.stop_refreshing()
    assert widget.tree.topLevelItemCount() == 3
    assert widget.empty_label.isHidden()
    widget.tree.topLevelItem(1).setSelected(True)
    selected = widget.selected_id()
    widget.refresh()
    assert widget.selected_id() == selected
    assert widget.identify_button.isEnabled()


def test_identify_and_use_as_display(rooms):
    """
    Test that Identify reaches the manager and "Use as display" makes the room the saved display
    """
    screen_list, manager = rooms
    main_window = MagicMock(should_show_screen_change_message=True)
    Registry().register('main_window', main_window)
    changed = MagicMock()
    Registry().register_function('config_screen_changed', changed)
    widget = NetworkDisplaysWidget()
    widget.stop_refreshing()
    item = [widget.tree.topLevelItem(index) for index in range(3)
            if widget.tree.topLevelItem(index).data(0, QtCore.Qt.ItemDataRole.UserRole) == 'tv-mothers'][0]
    item.setSelected(True)
    widget.on_identify()
    manager.identify.assert_called_once_with(screen_list.get_network_screen('tv-mothers'))
    widget.on_use_as_display()
    assert screen_list.current.receiver_id == 'tv-mothers'
    assert main_window.should_show_screen_change_message is False
    changed.assert_called_once()
    saved = Registry().get('settings').value('core/screens')
    assert any((value.get('network') or {}).get('id') == 'tv-mothers' and value['is_display']
               for value in saved.values())


def test_widget_without_displays(registry, settings):
    """
    Test the hint shown when no display was found yet
    """
    manager = MagicMock(**{'is_running.return_value': True, 'urls.return_value': ['http://10.0.0.2:4318/']})
    Registry().register('network_display_manager', manager)
    ScreenList().screens = []
    widget = NetworkDisplaysWidget()
    widget.stop_refreshing()
    assert widget.tree.topLevelItemCount() == 0
    assert 'http://10.0.0.2:4318/' in widget.empty_label.text()
    assert not widget.use_button.isEnabled()


def test_blank_and_forget_selected(rooms):
    """
    Test that the selected rooms can be blanked and that a saved room that is switched off can be forgotten
    """
    screen_list, manager = rooms
    manager.is_blank.return_value = False
    widget = NetworkDisplaysWidget()
    widget.stop_refreshing()
    for index in range(widget.tree.topLevelItemCount()):
        item = widget.tree.topLevelItem(index)
        item.setSelected(item.data(0, QtCore.Qt.ItemDataRole.UserRole) in ('tv-entrance', 'tv-church'))
    widget.blank_selected(True)
    blanked = sorted(call.args[0].receiver_id for call in manager.set_blank.call_args_list)
    assert blanked == ['tv-church', 'tv-entrance']
    assert all(call.args[1] is True for call in manager.set_blank.call_args_list)
    # The church is the display and is kept; the entrance is offline and forgotten
    widget.forget_selected()
    assert screen_list.get_network_screen('tv-entrance') is None
    assert screen_list.get_network_screen('tv-church') is not None


def test_status_blanked():
    """
    Test that a blanked room says so
    """
    row = {'is_display': False, 'connected': True, 'online': True, 'cache': '', 'blank': True}
    assert NetworkDisplaysWidget.status_text(row) == 'Connected, blanked'
