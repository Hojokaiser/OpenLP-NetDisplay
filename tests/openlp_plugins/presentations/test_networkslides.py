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
Test presentations on network displays (networkslides and the network mode of the presentation Controller)
"""
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtCore

from openlp.core.common.registry import Registry
from openlp.core.display.screens import NetworkScreen, Screen, ScreenList
from openlp.core.ui import HideMode
from openlp.plugins.presentations.lib import networkslides
from openlp.plugins.presentations.lib.messagelistener import Controller
from openlp.plugins.presentations.lib.networkslides import export_slides, exported_slide_images, \
    is_network_display, network_display_size


@pytest.fixture
def network_display():
    """A laptop screen and a network display (1280x720) that is the display"""
    screen_list = ScreenList()
    screen_list.screens = [Screen(number=0, geometry=QtCore.QRect(0, 0, 1366, 768), is_primary=True),
                           NetworkScreen(1, receiver_id='tv-1', width=1280, height=720, is_display=True)]
    yield screen_list
    screen_list.screens = []
    networkslides._exported.clear()


def make_document(folder, count=3, exported=True):
    document = MagicMock(file_path=folder / 'talk.pptx', ui_slidenumber=1)
    document.get_slide_count.return_value = count
    document.get_temp_folder.return_value = folder

    def export(target, width, height):
        if not exported:
            return None
        paths = []
        for number in range(1, count + 1):
            path = target / 'slide{number}.png'.format(number=number)
            path.write_bytes(b'png')
            paths.append(path)
        return paths
    document.export_slide_images.side_effect = export
    document.get_thumbnail_path.side_effect = lambda number, check: folder / 'thumb{n}.png'.format(n=number)
    return document


def test_is_network_display(network_display):
    """
    Test that the network display and its size are found
    """
    assert is_network_display() is True
    assert network_display_size() == (1280, 720)
    network_display.set_display_screen(0)
    assert is_network_display() is False


def test_export_slides(network_display, tmp_path):
    """
    Test that slides are exported once at the size of the network display and found again by the file hash
    """
    # GIVEN: A presentation document
    document = make_document(tmp_path)

    # WHEN: The slides are exported twice
    first = export_slides(document, 'hash-1')
    second = export_slides(document, 'hash-1')

    # THEN: The controller exported once, at 1280x720, and the pictures belong to the service item with that hash
    assert document.export_slide_images.call_count == 1
    assert document.export_slide_images.call_args[0][1:] == (1280, 720)
    assert first == second and len(first) == 3
    assert first[0].parent.name == '1280x720'
    assert exported_slide_images(MagicMock(sha256_file_hash='hash-1')) == first
    assert exported_slide_images(MagicMock(sha256_file_hash='other')) == []


def test_export_slides_falls_back_to_thumbnails(network_display, tmp_path):
    """
    Test that the thumbnails are used when the controller can not export pictures
    """
    document = make_document(tmp_path, count=2, exported=False)
    assert export_slides(document) == [tmp_path / 'thumb1.png', tmp_path / 'thumb2.png']


def test_base_document_exports_nothing():
    """
    Test that a controller without its own exporter exports nothing
    """
    from openlp.plugins.presentations.lib.presentationcontroller import PresentationDocument
    assert PresentationDocument.export_slide_images(MagicMock(), None, 10, 10) is None


@pytest.fixture
def live_controller(registry):
    live_controller = MagicMock()
    live_controller.displays = [MagicMock()]
    Registry().register('live_controller', live_controller)
    events = []
    Registry().register_function('slidecontroller_live_change', lambda row: events.append(('change', row)))
    Registry().register_function('live_display_hide', lambda mode: events.append(('hide', mode)))
    live_controller.events = events
    return live_controller


def test_controller_network_mode(network_display, live_controller, tmp_path):
    """
    Test that a presentation on a network display is shown as pictures and stepped without a slide show
    """
    # GIVEN: A presentation controller (application) and a document
    document = make_document(tmp_path)
    document.load_presentation.return_value = True
    application = MagicMock(**{'add_document.return_value': document})
    controller = Controller(True)

    # WHEN: It goes live on slide 1
    controller.add_handler(application, tmp_path / 'talk.pptx', None, 0, 'uid', file_hash='hash-1')

    # THEN: No slide show was started, the first picture is in the live display
    assert controller.network_mode is True
    document.start_presentation.assert_not_called()
    display = live_controller.displays[0]
    display.set_single_image.assert_called_with('#000000', tmp_path / 'network' / '1280x720' / 'slide1.png')
    assert live_controller.events[-1] == ('change', 0)

    # WHEN: Next, next, next (past the end), previous, a slide by number
    assert controller.next() is False
    assert controller.next() is False
    assert controller.next() is True
    assert controller.previous() is False
    controller.slide(0)

    # THEN: The pictures followed and no slide show was ever started
    shown = [args[0][1].name for args in display.set_single_image.call_args_list]
    assert shown == ['slide1.png', 'slide2.png', 'slide3.png', 'slide2.png', 'slide1.png']
    document.start_presentation.assert_not_called()
    document.next_step.assert_not_called()
    assert controller.activate() is True


def test_controller_network_mode_blank(network_display, live_controller, tmp_path):
    """
    Test that blanking a presentation on a network display hides OpenLP's display and unblanking shows the slide
    """
    document = make_document(tmp_path)
    document.load_presentation.return_value = True
    controller = Controller(True)
    controller.add_handler(MagicMock(**{'add_document.return_value': document}), tmp_path / 'talk.pptx', None, 0,
                           'uid', file_hash='hash-1')
    display = live_controller.displays[0]
    display.set_single_image.reset_mock()

    controller.blank(HideMode.Blank)
    assert ('hide', HideMode.Blank) in live_controller.events
    controller.next()
    display.set_single_image.assert_not_called()
    controller.unblank()
    display.set_single_image.assert_called_once_with('#000000', tmp_path / 'network' / '1280x720' / 'slide2.png')
    document.blank_screen.assert_not_called()


def test_controller_physical_display_unchanged(network_display, live_controller, tmp_path):
    """
    Test that on a physical display the slide show starts as before
    """
    network_display.set_display_screen(0)
    document = make_document(tmp_path)
    document.load_presentation.return_value = True
    controller = Controller(True)
    with patch('openlp.plugins.presentations.lib.messagelistener.PresentationList'):
        controller.add_handler(MagicMock(**{'add_document.return_value': document}), tmp_path / 'talk.pptx', None,
                               0, 'uid')
    assert controller.network_mode is False
    document.start_presentation.assert_called_once()
