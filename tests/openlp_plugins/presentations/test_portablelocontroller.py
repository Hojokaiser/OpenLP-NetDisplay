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
Test the Impress (Portable) presentation controller, its settings group and (when a LibreOffice is found) the bridge
"""
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtCore

from openlp.core.common.registry import Registry
from openlp.core.display.screens import NetworkScreen, Screen, ScreenList
from openlp.plugins.presentations.lib import lolocate
from openlp.plugins.presentations.lib.lobridgeclient import BridgeClient, BridgeError, child_environment
from openlp.plugins.presentations.lib.portablelocontroller import PortableLOController, PortableLODocument


@pytest.fixture
def controller(settings, tmp_path):
    plugin = MagicMock()
    with patch('openlp.plugins.presentations.lib.presentationcontroller.AppLocation.get_section_data_path',
               return_value=tmp_path):
        controller = PortableLOController(plugin)
    yield controller


def test_controller_names(controller):
    """
    Test the controller's key, its name in the settings, and the files it opens
    """
    assert controller.name == 'LibreOfficePortable'
    assert controller.display_name == 'Impress (Portable)'
    assert 'odp' in controller.supports and 'pptx' in controller.also_supports


def test_available_when_found(controller):
    """
    Test that the controller is available when a usable LibreOffice is configured or found
    """
    controller.plugin.controllers = {}
    with patch.object(lolocate, 'program_dir', return_value='C:/LO/program'), \
            patch.object(lolocate, 'problem', return_value=None):
        assert controller.check_available() is True
    with patch.object(lolocate, 'program_dir', return_value=None):
        assert controller.check_available() is False


def test_reset_availability_stops_libreoffice(controller):
    """
    Test that a new folder makes the controller check again and stops the running LibreOffice
    """
    controller.available = True
    bridge = MagicMock()
    controller.bridge = bridge
    controller.reset_availability()
    assert controller.available is None
    bridge.stop.assert_called_once()
    assert controller.bridge is None


def test_get_bridge_without_libreoffice(controller):
    """
    Test that a missing LibreOffice gives a readable error
    """
    with patch.object(lolocate, 'program_dir', return_value=None), \
            patch.object(lolocate, 'configured_path', return_value=''):
        with pytest.raises(BridgeError) as error:
            controller.get_bridge()
    assert 'No Impress (Portable) folder' in str(error.value)


@pytest.fixture
def document(controller, tmp_path):
    with patch('openlp.plugins.presentations.lib.presentationcontroller.PresentationDocument._setup'):
        document = PortableLODocument(controller, tmp_path / 'talk.pptx')
    document.file_path = tmp_path / 'talk.pptx'
    controller.call = MagicMock()
    return document


def test_load_presentation(document, registry, settings):
    """
    Test that loading a presentation reads its slides, texts and thumbnails through the bridge
    """
    replies = {'load': 'doc-1', 'slide_count': 2, 'texts': [{'title': 'One', 'notes': 'n1', 'text': 't1'},
                                                            {'title': 'Two', 'notes': '', 'text': 't2'}]}
    document.controller.call.side_effect = lambda cmd, **args: replies[cmd]
    with patch.object(document, 'create_thumbnails'), patch.object(document, 'save_titles_and_notes') as saved, \
            patch.object(PortableLODocument, '_display_number', return_value=2):
        assert document.load_presentation() is True
    assert document.doc_id == 'doc-1'
    assert document.get_slide_count() == 2
    assert document.get_slide_text(1) == 't1' and document.get_slide_notes(1) == 'n1'
    assert document.get_slide_text(5) == ''
    saved.assert_called_once_with(['One', 'Two'], ['n1', ''])


def test_load_presentation_fails(document):
    """
    Test that a LibreOffice error makes loading fail without raising
    """
    document.controller.call.side_effect = BridgeError('crashed')
    with patch.object(PortableLODocument, '_display_number', return_value=0):
        assert document.load_presentation() is False
    assert document.doc_id is None


def test_export_slide_images(document, tmp_path):
    """
    Test that slides are exported for network displays at the requested size
    """
    document.doc_id = 'doc-1'
    document.controller.call.return_value = [str(tmp_path / 'slide1.png'), str(tmp_path / 'slide2.png')]
    paths = document.export_slide_images(tmp_path, 1280, 720)
    document.controller.call.assert_called_once_with('thumbnails', doc='doc-1', folder=str(tmp_path),
                                                     prefix='slide', width=1280, height=720)
    assert paths == [tmp_path / 'slide1.png', tmp_path / 'slide2.png']
    document.controller.call.side_effect = BridgeError('gone')
    assert document.export_slide_images(tmp_path, 1280, 720) is None


def test_steps_and_errors(document):
    """
    Test that navigation goes to the bridge and that its errors are not raised
    """
    document.doc_id = 'doc-1'
    document.controller.call.return_value = True
    assert document.next_step() is True
    document.goto_slide(3)
    document.controller.call.assert_called_with('goto', doc='doc-1', slide=3)
    document.controller.call.side_effect = BridgeError('gone')
    assert document.previous_step() is False
    assert document.get_slide_number() == 0
    assert document.is_blank() is False


@pytest.fixture
def screens():
    screen_list = ScreenList()
    screen_list.screens = [Screen(0, QtCore.QRect(0, 0, 1366, 768), is_primary=True),
                           Screen(1, QtCore.QRect(1366, 0, 1920, 1080), is_display=True)]
    yield screen_list
    screen_list.screens = []


def test_display_number(settings, screens):
    """
    Test the screen LibreOffice shows the slide show on: 2 for a second monitor, 0 for a network display
    """
    assert PortableLODocument._display_number() == 2
    screens.set_display_screen(0)
    assert PortableLODocument._display_number() == 1
    screens.screens.append(NetworkScreen(2, receiver_id='tv-1'))
    screens.set_display_screen(2)
    assert PortableLODocument._display_number() == 0
    settings.setValue('presentations/impress use display setting', QtCore.Qt.CheckState.Checked)
    screens.set_display_screen(1)
    assert PortableLODocument._display_number() == 0


def test_start_presentation_keeps_focus(document, registry, screens):
    """
    Test that OpenLP keeps the keyboard focus after the slide show starts on a second monitor
    """
    main_window = MagicMock()
    Registry().register('main_window', main_window)
    document.doc_id = 'doc-1'
    document.start_presentation()
    document.controller.call.assert_called_with('start', doc='doc-1')
    main_window.activateWindow.assert_called_once()


def test_child_environment_drops_frozen_variables():
    """
    Test that variables of a frozen OpenLP are not passed to LibreOffice's Python
    """
    import sys
    pyside = os.path.join(sys.prefix, 'Lib', 'site-packages', 'PySide6')
    other = os.path.join(os.sep, 'Tools', 'bin')
    with patch.dict(os.environ, {'PYTHONHOME': 'x', 'QT_PLUGIN_PATH': 'y', 'PYSIDE6_OPTION_PYTHON_ENUM': 'True',
                                 'KEEP_ME': 'z', 'PATH': os.pathsep.join([pyside, other])}):
        env = child_environment()
    assert 'PYTHONHOME' not in env and 'QT_PLUGIN_PATH' not in env and env['KEEP_ME'] == 'z'
    assert 'PYSIDE6_OPTION_PYTHON_ENUM' not in env
    path_key = [key for key in env if key.upper() == 'PATH'][0]
    assert env[path_key] == other


def test_settings_group_searches_only_when_asked(settings, tmp_path):
    """
    Test the Impress (Portable) group: an empty folder stays empty (nothing is searched) until Search is pressed; the
    folder found with Search is saved
    """
    from openlp.plugins.presentations.lib.portablelogroup import PortableLOGroupBox
    # GIVEN: A group, with Impress (Portable) in a folder that Search finds
    group = PortableLOGroupBox()
    changed = MagicMock()
    group.on_folder_changed = changed
    found = str(tmp_path / 'LibreOfficePortable')
    with patch.object(lolocate, 'candidates', return_value=[found]) as mocked_search, \
            patch.object(lolocate, 'problem', return_value=None), \
            patch.object(lolocate, 'resolve', side_effect=lambda path: path), \
            patch.object(lolocate, 'openlp_dir', return_value=str(tmp_path)):
        # WHEN: It is loaded with nothing saved
        group.load()
        # THEN: Nothing was searched, the box is empty and says to press Search
        mocked_search.assert_not_called()
        assert group.path_edit.text() == ''
        assert 'Press Search' in group.status_label.text()
        assert group.detect_button.text() == 'Search'
        # WHEN: Search is pressed and the settings are saved
        group.on_auto_detect()
        group.save()
    # THEN: The folder that was found is shown and saved (relative to OpenLP on the same drive)
    assert group.path_edit.text() == found
    assert 'Found with Search' in group.status_label.text()
    assert settings.value(lolocate.SETTING_PATH) == 'LibreOfficePortable'
    changed.assert_called_once()
    assert 'LibreOffice' not in group.title() and 'LibreOffice' not in group.path_label.text()


def test_search_finds_nothing(settings, tmp_path):
    """
    Test that Search says so when no Impress (Portable) is there
    """
    from openlp.plugins.presentations.lib.portablelogroup import PortableLOGroupBox
    group = PortableLOGroupBox()
    with patch.object(lolocate, 'candidates', return_value=[]), \
            patch.object(lolocate, 'openlp_dir', return_value=str(tmp_path)):
        group.on_auto_detect()
    assert 'was not found' in group.status_label.text()
    assert group.path_edit.text() == ''


def test_only_one_impress(controller):
    """
    Test that Impress (Portable) is not used when an installed Impress is available, so there is only one Impress
    """
    installed = MagicMock(**{'is_available.return_value': True})
    controller.plugin.controllers = {'Impress': installed, 'LibreOfficePortable': controller}
    with patch.object(lolocate, 'program_dir', return_value='C:/LO/program'), \
            patch.object(lolocate, 'problem', return_value=None):
        assert controller.check_available() is False
        installed.is_available.return_value = False
        assert controller.check_available() is True


def test_settings_group_reports_problem(settings, tmp_path):
    """
    Test that an unusable folder shows why
    """
    from openlp.plugins.presentations.lib.portablelogroup import PortableLOGroupBox
    group = PortableLOGroupBox()
    group.path_edit.setText(str(tmp_path / 'missing'))
    assert 'does not exist' in group.status_label.text()


LIBREOFFICE = None if os.environ.get('OPENLP_NO_LIBREOFFICE') else \
    (lolocate.candidates(os.getcwd()) or [None])[0]


@pytest.mark.skipif(LIBREOFFICE is None, reason='No LibreOffice found on this computer')
def test_bridge_with_real_libreoffice(tmp_path):
    """
    Start the LibreOffice that was found, ask its version and close it again
    """
    client = BridgeClient(LIBREOFFICE, str(tmp_path / 'profile'), str(tmp_path / 'logs'))
    try:
        client.start()
        version = client.call('version')
    finally:
        client.stop()
    assert version['name'] and version['version']
    assert Path(version['soffice']).name.lower().startswith('soffice')
    assert client.process is None
