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
Test the openlp.core.display.network.manager module
"""
import time
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtCore

from openlp.core.common.registry import Registry
from openlp.core.display.network.manager import ANNOUNCEMENT_TIMEOUT, NetworkDisplayManager, receiver_key
from openlp.core.display.screens import Screen, ScreenList


@pytest.fixture
def laptop():
    """A ScreenList with one physical screen"""
    screen_list = ScreenList()
    screen_list.application = MagicMock()
    screen_list.screens = [Screen(number=0, geometry=QtCore.QRect(0, 0, 1366, 768), is_primary=True, is_display=True)]
    yield screen_list
    screen_list.screens = []


@pytest.fixture
def manager(settings):
    manager = NetworkDisplayManager()
    yield manager
    manager.stop()


def client(receiver_id='', name='', address='10.0.0.5', width=0, height=0, role='display', capabilities=None):
    mocked_client = MagicMock(receiver_id=receiver_id, address=(address, 50000), width=width, height=height,
                              role=role, capabilities=capabilities or {})
    mocked_client.name = name
    return mocked_client


def test_receiver_key():
    """
    Test that receivers without an id get one from their address
    """
    assert receiver_key('tv-1', '10.0.0.5') == 'tv-1'
    assert receiver_key('', '10.0.0.5') == 'ip-10.0.0.5'


def test_manager_registers(manager):
    """
    Test that the manager is in the Registry and is found again
    """
    assert Registry().get('network_display_manager') is manager
    assert NetworkDisplayManager.get_instance() is manager


def test_start_disabled(manager, settings):
    """
    Test that nothing is started when network displays are switched off
    """
    settings.setValue('core/network displays enabled', False)
    assert manager.start() is False
    assert manager.is_running() is False
    assert manager.urls() == []


def test_start_port_in_use(manager, settings):
    """
    Test that a port in use is reported, not raised
    """
    with patch('openlp.core.display.network.server.NetworkDisplayServer.start', side_effect=OSError('in use')):
        assert manager.start() is False
    assert 'in use' in manager.error


def test_start_and_stop(manager, settings):
    """
    Test that the server starts on the configured port with a stable server id
    """
    settings.setValue('core/network display port', 0)
    settings.setValue('core/network display name', 'Church')
    assert manager.start() is True
    assert manager.start() is True
    assert manager.server.name == 'Church'
    server_id = manager.server.server_id
    assert server_id and server_id == manager.server_id()
    assert manager.urls()
    manager.stop()
    assert manager.is_running() is False


def test_receivers_merge_announcements_and_clients(manager):
    """
    Test that a receiver that announces itself and is connected is listed once, with the connection's details
    """
    # GIVEN: An announcement and a connected client of the same receiver, plus a remote control connection
    manager._announcements['tv-1'] = {'id': 'tv-1', 'name': 'Hall', 'width': 1280, 'height': 720,
                                      'address': '10.0.0.5', 'seen': time.monotonic()}
    manager.server = MagicMock(**{'clients.return_value': [
        client('tv-1', 'Hall TV', width=1920, height=1080, capabilities={'device': 'androidtv'}),
        client('remote', role='control')]})

    # WHEN: The receivers are listed
    receivers = manager.receivers()

    # THEN: There is one, connected, with the connection's name and size
    assert receivers == [{'id': 'tv-1', 'name': 'Hall TV', 'address': '10.0.0.5', 'device': 'androidtv',
                          'width': 1920, 'height': 1080, 'connected': True}]
    manager.server = None


def test_old_announcements_expire(manager):
    """
    Test that a receiver that stopped announcing itself is forgotten
    """
    manager._announcements['tv-1'] = {'id': 'tv-1', 'address': '10.0.0.5',
                                      'seen': time.monotonic() - ANNOUNCEMENT_TIMEOUT - 1}
    assert manager.receivers() == []
    assert manager._announcements == {}


def test_refresh_adds_and_removes_screens(manager, laptop):
    """
    Test that receivers become network screens and are removed when they go away
    """
    # GIVEN: A receiver that announced itself
    events = []
    Registry().register_function('network_screens_changed', lambda: events.append('changed'))
    manager._on_announcement('10.0.0.5', {'id': 'tv-1', 'name': 'Hall', 'width': 1280, 'height': 720})

    # THEN: It is a network screen
    screen = laptop.get_network_screen('tv-1')
    assert screen is not None and screen.address == '10.0.0.5'
    assert events == ['changed']

    # WHEN: It is not seen any more
    manager._announcements.clear()
    manager.refresh()

    # THEN: The screen is removed
    assert laptop.get_network_screen('tv-1') is None
    assert events == ['changed', 'changed']


def test_streaming_wanted(manager, laptop, settings):
    """
    Test that streaming is wanted for a network display, or when mirroring is on
    """
    manager.server = MagicMock()
    assert manager.is_streaming_wanted() is False
    settings.setValue('core/network display mirror', True)
    assert manager.is_streaming_wanted() is True
    settings.setValue('core/network display mirror', False)
    screen, _ = laptop.add_network_screen('tv-1')
    laptop.set_display_screen(screen.number)
    assert manager.is_streaming_wanted() is True
    manager.server = None
    assert manager.is_streaming_wanted() is False


def test_identify(manager):
    """
    Test that identify is sent to the receiver of the screen, or to all receivers without an id
    """
    manager.server = MagicMock()
    manager.identify(MagicMock(receiver_id='tv-1', __str__=lambda self: 'Hall (network)'))
    manager.server.identify.assert_called_once_with('Hall (network)', 'tv-1')
    manager.identify(MagicMock(receiver_id='ip-10.0.0.5', __str__=lambda self: 'TV (network)'))
    manager.server.identify.assert_called_with('TV (network)', None)
    manager.server = None


def test_update_streaming(manager, laptop, settings):
    """
    Test that the watcher starts when a network screen is the display and stops when it is not
    """
    # GIVEN: A live controller and a network display
    Registry().register('live_controller', MagicMock())
    manager.server = MagicMock()
    screen, _ = laptop.add_network_screen('tv-1')
    laptop.set_display_screen(screen.number)
    with patch('openlp.core.display.network.watcher.LiveWatcher') as mocked_watcher, \
            patch('openlp.core.display.network.servicesync.ServiceSync') as mocked_sync:
        # WHEN: Streaming is updated
        manager.update_streaming()
        # THEN: Both run
        mocked_watcher.return_value.start.assert_called_once()
        mocked_sync.return_value.start.assert_called_once()
        # WHEN: The laptop screen is the display again
        laptop.set_display_screen(0)
        manager.update_streaming()
        # THEN: Both stop and the displays go black
        mocked_watcher.return_value.stop.assert_called_once()
        mocked_sync.return_value.stop.assert_called_once()
        manager.server.set_state.assert_called_with('black')
    manager.server = None


def test_send_wake_on_lan():
    """
    Test the Wake-on-LAN magic packet
    """
    from openlp.core.display.network.manager import send_wake_on_lan
    with patch('openlp.core.display.network.manager.socket.socket') as mocked_socket:
        assert send_wake_on_lan('A4:5E:60:12:34:56') is True
    packet, address = mocked_socket.return_value.sendto.call_args[0]
    assert packet[:6] == b'\xff' * 6 and packet[6:12] == bytes.fromhex('a45e60123456') and len(packet) == 102
    assert address == ('255.255.255.255', 9)
    assert send_wake_on_lan('not a mac') is False


def test_set_power_wakes_known_devices(manager):
    """
    Test that switching a display on also sends Wake-on-LAN when its receiver told us its MAC address
    """
    manager.server = MagicMock(**{'client_status.return_value': [{'id': 'tv-1', 'mac': 'a4:5e:60:12:34:56'}]})
    screen = MagicMock(receiver_id='tv-1')
    with patch('openlp.core.display.network.manager.send_wake_on_lan') as mocked_wol:
        manager.set_power(screen, 'standby')
        mocked_wol.assert_not_called()
        manager.set_power(screen, 'on')
        mocked_wol.assert_called_once_with('a4:5e:60:12:34:56')
    manager.server.set_receiver_power.assert_called_with('tv-1', 'on')
    manager.server = None
