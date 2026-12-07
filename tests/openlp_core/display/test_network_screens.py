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
Test the network screens in the openlp.core.display.screens module
"""
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtCore

from openlp.core.display.screens import NetworkScreen, Screen, ScreenList


@pytest.fixture
def screen_list():
    """A ScreenList with one physical screen (a laptop)"""
    screen_list = ScreenList()
    screen_list.screens = [Screen(number=0, geometry=QtCore.QRect(0, 0, 1366, 768), is_primary=True, is_display=True)]
    yield screen_list
    screen_list.screens = []


def test_network_screen_defaults():
    """
    Test that a network screen without a size is 1920x1080, drawn at (0, 0), and is not part of the desktop
    """
    # GIVEN / WHEN: A network screen without a size
    screen = NetworkScreen(receiver_id='tv-1', name='Hall TV')

    # THEN: It is 1920x1080 at (0, 0), has a number, is a network screen and can not be grabbed from the desktop
    assert screen.number == 0
    assert screen.is_network is True
    assert screen.display_geometry == QtCore.QRect(0, 0, 1920, 1080)
    assert screen.try_grab_screen_part(0, 0, 10, 10) is None
    assert str(screen) == 'Hall TV (network)'


def test_network_screen_custom_size():
    """
    Test that a chosen resolution is used without a position
    """
    # GIVEN: A network screen with a custom geometry that has a position
    screen = NetworkScreen(receiver_id='tv-1', width=3840, height=2160,
                           custom_geometry=QtCore.QRect(100, 100, 1280, 720))

    # WHEN: The display geometry is read
    geometry = screen.display_geometry

    # THEN: Only the size is used
    assert geometry == QtCore.QRect(0, 0, 1280, 720)


def test_network_screen_dict_round_trip():
    """
    Test that a network screen survives the settings
    """
    # GIVEN: A network screen that is the display
    screen = NetworkScreen(3, receiver_id='tv-1', name='Hall TV', width=1280, height=720, is_display=True)

    # WHEN: It is converted to a dict and back
    copy = NetworkScreen.from_dict(screen.to_dict())

    # THEN: Everything that matters is kept
    assert copy.receiver_id == 'tv-1'
    assert copy.name == 'Hall TV'
    assert copy.is_display is True
    assert copy.geometry == QtCore.QRect(0, 0, 1280, 720)
    assert screen.to_dict()['network'] == {'id': 'tv-1', 'name': 'Hall TV'}


def test_add_network_screen(screen_list):
    """
    Test that a network screen is added after the physical screens and does not become the display by itself
    """
    # WHEN: A receiver is added
    screen, changed = screen_list.add_network_screen('tv-1', 'Hall TV', 1280, 720, '192.168.1.20')

    # THEN: It is the second screen, online, not the display, and the physical screen counts are right
    assert changed is True
    assert screen.number == 1
    assert screen.is_online is True
    assert screen.is_display is False
    assert len(screen_list) == 2
    assert screen_list.physical_count == 1
    assert screen_list.network_screens == [screen]
    assert screen_list.current.number == 0


def test_add_network_screen_again(screen_list):
    """
    Test that adding a known receiver again changes nothing a user can see
    """
    # GIVEN: A known receiver
    screen_list.add_network_screen('tv-1', 'Hall TV', 1280, 720, '192.168.1.20')

    # WHEN: It is added again with the same details
    screen, changed = screen_list.add_network_screen('tv-1', 'Hall TV', 1280, 720, '192.168.1.20')

    # THEN: Nothing changed and there is still one network screen
    assert changed is False
    assert len(screen_list.network_screens) == 1


def test_display_network_screen_keeps_size(screen_list):
    """
    Test that the size of a network screen that is the display does not follow the receiver while running
    """
    # GIVEN: A network screen that is the display
    screen, _ = screen_list.add_network_screen('tv-1', 'Hall TV', 1280, 720)
    screen_list.set_display_screen(screen.number)

    # WHEN: The receiver reports another size
    screen_list.add_network_screen('tv-1', 'Hall TV', 1920, 1080)

    # THEN: The size is kept and the network screen is the current display
    assert screen.geometry == QtCore.QRect(0, 0, 1280, 720)
    assert screen_list.current is screen


def test_offline_network_screen_removed(screen_list):
    """
    Test that a receiver that went away is removed, unless it is the display
    """
    # GIVEN: Two receivers, the second is the display
    screen_list.add_network_screen('tv-1', 'Hall TV')
    display, _ = screen_list.add_network_screen('tv-2', 'Foyer TV')
    screen_list.set_display_screen(display.number)

    # WHEN: Both go offline
    removed = screen_list.set_network_screen_offline('tv-1')
    kept = screen_list.set_network_screen_offline('tv-2')

    # THEN: The first is removed, the display stays (offline) and the numbers are compact
    assert removed is True
    assert kept is True
    assert screen_list.get_network_screen('tv-1') is None
    assert display.is_online is False
    assert display.number == 1
    assert screen_list.set_network_screen_offline('unknown') is False


def test_find_new_display_screen_prefers_network(screen_list):
    """
    Test that with one physical screen a network screen is chosen as the display
    """
    # GIVEN: A laptop and a TV
    screen, _ = screen_list.add_network_screen('tv-1', 'Hall TV')

    # WHEN: A new display screen is chosen
    screen_list.find_new_display_screen()

    # THEN: The TV is the display
    assert screen.is_display is True
    assert screen_list.screens[0].is_display is False


def test_find_new_display_screen_prefers_second_monitor(screen_list):
    """
    Test that a second physical monitor is still preferred over a network screen
    """
    # GIVEN: A laptop, a projector and a TV
    screen_list.screens.append(Screen(number=1, geometry=QtCore.QRect(1366, 0, 1024, 768)))
    screen_list.add_network_screen('tv-1', 'Hall TV')

    # WHEN: A new display screen is chosen
    screen_list.find_new_display_screen()

    # THEN: The projector is the display
    assert screen_list[1].is_display is True
    assert screen_list.physical_count == 2


def test_screen_settings_only_keep_used_network_screens(screen_list):
    """
    Test that network screens are only saved when they are the display or have a chosen size
    """
    # GIVEN: Three receivers: the display, one with a chosen size and one that was only seen
    display, _ = screen_list.add_network_screen('tv-1')
    sized, _ = screen_list.add_network_screen('tv-2')
    screen_list.add_network_screen('tv-3')
    screen_list.set_display_screen(display.number)
    sized.custom_geometry = QtCore.QRect(0, 0, 1280, 720)

    # WHEN: The settings are made
    saved = screen_list.screen_settings_dict()

    # THEN: The laptop screen and the first two receivers are saved
    ids = [value.get('network', {}).get('id') for value in saved.values()]
    assert ids == [None, 'tv-1', 'tv-2']


@patch('openlp.core.display.screens.QtWidgets.QApplication.screens')
def test_saved_network_display_restored(mocked_screens, settings):
    """
    Test that a saved network display is the display again after a restart, also when it is switched off
    """
    # GIVEN: One physical screen and a saved network display
    mocked_application = MagicMock()
    mocked_screen = MagicMock(**{'geometry.return_value': QtCore.QRect(0, 0, 1366, 768)})
    mocked_application.screens.return_value = [mocked_screen]
    mocked_application.primaryScreen.return_value = mocked_screen
    settings.setValue('core/screens', {
        '0': {'number': 0, 'geometry': {'x': 0, 'y': 0, 'width': 1366, 'height': 768}, 'is_primary': True,
              'is_display': False},
        '1': {'number': 1, 'geometry': {'x': 0, 'y': 0, 'width': 1280, 'height': 720}, 'is_primary': False,
              'is_display': True, 'network': {'id': 'tv-1', 'name': 'Hall TV'}}})

    # WHEN: The screen list is created
    screen_list = ScreenList.create(mocked_application)

    # THEN: The network screen is the display, offline, at its saved size
    current = screen_list.current
    assert current.is_network is True
    assert current.receiver_id == 'tv-1'
    assert current.is_online is False
    assert current.display_geometry == QtCore.QRect(0, 0, 1280, 720)
    screen_list.screens = []


def test_display_that_lost_its_id_is_recognised(screen_list):
    """
    Test that a saved display that comes back with a new id (its browser forgot it) is recognised by name and address
    """
    # GIVEN: A saved display that is switched off
    old, _ = screen_list.add_network_screen('web-old', 'Hall TV', 1920, 1080, '10.0.0.20')
    screen_list.set_display_screen(old.number)
    screen_list.set_network_screen_offline('web-old')

    # WHEN: The same TV comes back with a new id
    screen, changed = screen_list.add_network_screen('web-new', 'Hall TV', 1920, 1080, '10.0.0.20')

    # THEN: It is the same display, not a second one
    assert screen is old and changed
    assert screen.receiver_id == 'web-new' and screen.is_display and screen.is_online
    assert len(screen_list.network_screens) == 1


def test_other_display_with_same_name_is_not_merged(screen_list):
    """
    Test that a display on another address is a different display, even with the same name
    """
    screen_list.add_network_screen('tv-1', 'TV', 1920, 1080, '10.0.0.20')
    first = screen_list.get_network_screen('tv-1')
    first.is_display = True
    screen_list.set_network_screen_offline('tv-1')
    screen_list.add_network_screen('tv-2', 'TV', 1920, 1080, '10.0.0.21')
    assert len(screen_list.network_screens) == 2
