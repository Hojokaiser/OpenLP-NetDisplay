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
Test the openlp.core.display.network.watcher module
"""
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtCore, QtGui
from PySide6.QtMultimedia import QMediaPlayer

from openlp.core.common.registry import Registry
from openlp.core.display.network.watcher import LiveWatcher, encode_image, media_of, player_state
from openlp.core.display.screens import NetworkScreen, Screen, ScreenList
from openlp.core.lib import ItemCapabilities
from openlp.core.ui import HideMode
from openlp.core.ui.media import MediaPlayItem, MediaType


@pytest.fixture
def video_file(tmp_path):
    path = tmp_path / 'clip.mp4'
    path.write_bytes(b'not really a video')
    return path


def make_controller(item=None, media_type=MediaType.Unused, media_file=None, is_background=False,
                    is_theme_background=False):
    controller = MagicMock(current_hide_mode=None, selected_row=0, service_item=item)
    play_item = MediaPlayItem()
    play_item.media_type = media_type
    play_item.media_file = media_file
    play_item.is_background = is_background
    play_item.is_theme_background = is_theme_background
    controller.media_play_item = play_item
    return controller


def make_item(is_media=False, capabilities=()):
    item = MagicMock(unique_identifier='item-1')
    item.is_media.return_value = is_media
    item.is_capable.side_effect = lambda capability: capability in capabilities
    return item


def test_media_of_video(video_file):
    """
    Test that a media item is played by the displays
    """
    controller = make_controller(make_item(is_media=True), MediaType.Video, video_file)
    assert media_of(controller) == ('video', str(video_file))


def test_media_of_background(video_file):
    """
    Test that a theme video or a song's background video is looped by the displays behind the words
    """
    controller = make_controller(make_item(), MediaType.Dual, video_file, is_background=True,
                                 is_theme_background=True)
    assert media_of(controller) == ('background', str(video_file))
    controller = make_controller(make_item(capabilities=(ItemCapabilities.HasBackgroundVideo,)), MediaType.Video,
                                 video_file, is_background=True)
    assert media_of(controller) == ('background', str(video_file))


def test_media_of_nothing(video_file):
    """
    Test that song background audio, streams, missing files and no media are not sent
    """
    assert media_of(make_controller(make_item(), MediaType.Audio, video_file, is_background=True)) == (None, None)
    assert media_of(make_controller(make_item(is_media=True), MediaType.NetworkStream, video_file)) == (None, None)
    assert media_of(make_controller(make_item(is_media=True), MediaType.Video, video_file.parent / 'x.mp4')) == \
        (None, None)
    assert media_of(make_controller(None, MediaType.Video, video_file)) == (None, None)


def test_player_state():
    """
    Test that the QtMultimedia player's clock is read in seconds
    """
    controller = MagicMock()
    controller.media_player.media_player.position.return_value = 12500
    controller.media_player.media_player.playbackState.return_value = QMediaPlayer.PlaybackState.PlayingState
    controller.media_player.media_player.playbackRate.return_value = 1.0
    assert player_state(controller) == (12.5, True, 1.0)
    controller.media_player = None
    assert player_state(controller) is None


def test_encode_image():
    """
    Test that pictures are encoded as JPEG and PNG
    """
    image = QtGui.QImage(16, 9, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtCore.Qt.GlobalColor.red)
    assert encode_image(image, 'JPG').startswith(b'\xff\xd8')
    assert encode_image(image, 'PNG').startswith(b'\x89PNG')


@pytest.fixture
def screens():
    screen_list = ScreenList()
    screen_list.screens = [Screen(number=0, geometry=QtCore.QRect(0, 0, 1366, 768), is_primary=True)]
    yield screen_list
    screen_list.screens = []


def test_mode_for(registry, screens):
    """
    Test the mode chosen for blank, video, presentations and everything else
    """
    watcher = LiveWatcher(MagicMock())
    presentation = make_item(capabilities=(ItemCapabilities.ProvidesOwnDisplay,))
    controller = make_controller(presentation)
    controller.current_hide_mode = HideMode.Blank
    assert watcher._mode_for(controller, presentation, None) == 'black'
    controller.current_hide_mode = HideMode.Screen
    assert watcher._mode_for(controller, presentation, None) == 'black'
    controller.current_hide_mode = None
    assert watcher._mode_for(controller, presentation, 'video') == 'video'
    # A presentation shows its own window on a physical display: the screen is grabbed
    screens.screens[0].is_display = True
    assert watcher._mode_for(controller, presentation, None) == 'screen'
    # On a network display it is shown as pictures in OpenLP's own display
    screens.screens[0].is_display = False
    screens.screens.append(NetworkScreen(1, receiver_id='tv-1', is_display=True))
    assert watcher._mode_for(controller, presentation, None) == 'frame'
    assert watcher._mode_for(controller, make_item(), None) == 'frame'


def test_cached_item_sent_as_slide_number(registry, screens):
    """
    Test that a service item the displays have cached is sent as "item and slide"
    """
    # GIVEN: A text item that the service sync knows, live on slide 2
    server = MagicMock()
    sync = MagicMock(**{'entry_for.return_value': 'item-1:abc'})
    watcher = LiveWatcher(server, sync=sync)
    controller = make_controller(make_item())
    controller.selected_row = 2
    controller.displays = []
    Registry().register('live_controller', controller)

    # WHEN: The watcher polls
    watcher._poll_inner()

    # THEN: The state says which item and slide
    server.set_state.assert_called_once_with('frame', background=None, cached={'id': 'item-1:abc', 'slide': 2})


def test_video_clock(registry, screens, video_file):
    """
    Test that "playing" is only published once the player's time moves, and that seeks are forwarded
    """
    # GIVEN: A video that went live
    server = MagicMock(**{'register_media.return_value': '/media/x/clip.mp4'})
    watcher = LiveWatcher(server)
    controller = make_controller(make_item(is_media=True), MediaType.Video, video_file)
    media_player = controller.media_player.media_player
    media_player.playbackRate.return_value = 1.0
    media_player.position.return_value = 0
    media_player.playbackState.return_value = QMediaPlayer.PlaybackState.PlayingState
    controller.displays = []
    Registry().register('live_controller', controller)
    with patch('openlp.core.display.network.watcher.saved_looping_playback', return_value=False):
        watcher._poll_inner()
    assert server.set_state.call_args[0][0] == 'video'
    assert server.set_state.call_args[1]['video']['playing'] is False

    # WHEN: The player still stands at 0, then moves
    watcher._poll_inner()
    assert server.set_clock.call_args[0][1] is False
    media_player.position.return_value = 40
    watcher._poll_inner()

    # THEN: Playing is published
    assert server.set_clock.call_args[0][:2] == (0.04, True)

    # WHEN: The player jumps (seek)
    media_player.position.return_value = 30000
    watcher._poll_inner()

    # THEN: The new position is published
    assert server.set_clock.call_args[0][0] == 30.0
