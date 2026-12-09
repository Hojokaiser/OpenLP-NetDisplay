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
Test the openlp.plugins.presentations.lib.lolocate module (finding a LibreOffice that is not installed)
"""
import os
from unittest.mock import patch

import pytest

from openlp.plugins.presentations.lib import lolocate


def make_libreoffice(root, with_python=True):
    """Create the files of a LibreOffice 'program' folder under ``root`` and return the program folder"""
    program = root / 'App' / 'libreoffice' / 'program'
    program.mkdir(parents=True)
    (program / lolocate.SOFFICE).write_bytes(b'')
    if with_python:
        (program / ('python.exe' if lolocate.IS_WIN else 'python')).write_bytes(b'')
    return program


@pytest.fixture
def portable(tmp_path):
    """A PortableApps-style LibreOfficePortable folder"""
    root = tmp_path / 'PortableApps' / 'LibreOfficePortable'
    program = make_libreoffice(root)
    (root / 'LibreOfficePortable.exe').write_bytes(b'')
    return root, program


def test_resolve_accepts_what_users_point_at(portable):
    """
    Test that the PortableApps folder, LibreOfficePortable.exe, the program folder and a file in it all resolve
    """
    root, program = portable
    expected = os.path.abspath(str(program))
    assert lolocate.resolve(str(root)) == expected
    assert lolocate.resolve(str(root / 'LibreOfficePortable.exe')) == expected
    assert lolocate.resolve(str(program)) == expected
    assert lolocate.resolve(str(program / lolocate.SOFFICE)) == expected
    assert lolocate.resolve('"{path}"'.format(path=root)) == expected
    # The folder that holds LibreOfficePortable is accepted too
    assert lolocate.resolve(str(root.parent)) == expected
    empty = root.parent.parent / 'empty'
    empty.mkdir()
    assert lolocate.resolve(str(empty)) is None
    assert lolocate.resolve('') is None


def test_problem_messages(tmp_path, portable):
    """
    Test the reasons given for folders that can not be used
    """
    _, program = portable
    assert lolocate.problem(str(program)) is None
    assert 'No Impress (Portable) folder' in lolocate.problem('')
    assert 'does not exist' in lolocate.problem(str(tmp_path / 'missing'))
    assert 'was found there' in lolocate.problem(str(tmp_path))


@pytest.mark.skipif(not lolocate.IS_WIN, reason='Windows needs the bundled Python')
def test_problem_without_bundled_python(tmp_path):
    """
    Test that a LibreOffice without its own Python is refused on Windows
    """
    program = make_libreoffice(tmp_path / 'LO', with_python=False)
    assert 'no Python of its own' in lolocate.problem(str(program))


def test_candidates_finds_portable_next_to_openlp(tmp_path):
    """
    Test that LibreOffice Portable next to OpenLP Portable is found first
    """
    # GIVEN: X:/PortableApps/OpenLPPortable/App/OpenLP and X:/PortableApps/LibreOfficePortable
    openlp_dir = tmp_path / 'PortableApps' / 'OpenLPPortable' / 'App' / 'OpenLP'
    openlp_dir.mkdir(parents=True)
    program = make_libreoffice(tmp_path / 'PortableApps' / 'LibreOfficePortable')

    # WHEN: LibreOffice is searched for, without looking on other drives or in Program Files
    with patch('openlp.plugins.presentations.lib.lolocate._drive_roots', return_value=[]), \
            patch.dict(os.environ, {'ProgramFiles': str(tmp_path / 'none'), 'ProgramFiles(x86)': '',
                                    'ProgramW6432': ''}):
        found = lolocate.candidates(str(openlp_dir))

    # THEN: It is found, once
    assert found[0] == os.path.abspath(str(program))
    assert len([path for path in found if path == found[0]]) == 1


def test_candidates_scans_portableapps_on_drives(tmp_path):
    """
    Test that X:/PortableApps/LibreOfficePortable and X:/PortableApps/PortableApps/LibreOfficePortable are found
    """
    program = make_libreoffice(tmp_path / 'PortableApps' / 'PortableApps' / 'LibreOfficePortable')
    with patch('openlp.plugins.presentations.lib.lolocate._drive_roots', return_value=[str(tmp_path)]), \
            patch.dict(os.environ, {'ProgramFiles': '', 'ProgramFiles(x86)': '', 'ProgramW6432': ''}):
        found = lolocate.candidates(None)
    assert os.path.abspath(str(program)) in found


def test_setting_is_relative_on_the_same_drive(tmp_path):
    """
    Test that a folder on OpenLP's drive is saved relative to OpenLP, and read back as an absolute folder
    """
    openlp_dir = tmp_path / 'OpenLPPortable' / 'App' / 'OpenLP'
    folder = tmp_path / 'LibreOfficePortable'
    with patch('openlp.plugins.presentations.lib.lolocate.openlp_dir', return_value=str(openlp_dir)):
        value = lolocate.to_setting(str(folder))
        assert not os.path.isabs(value)
        assert lolocate.from_setting(value) == os.path.normpath(str(folder))
        assert lolocate.to_setting('') == ''
        assert lolocate.from_setting('') == ''


def test_program_dir_is_only_the_setting(settings, portable, tmp_path):
    """
    Test that only the saved folder is used: nothing is searched for until the user presses Search
    """
    _, program = portable
    other = make_libreoffice(tmp_path / 'Other')
    with patch('openlp.plugins.presentations.lib.lolocate.candidates', return_value=[str(other)]) as mocked_search:
        assert lolocate.program_dir() is None
        mocked_search.assert_not_called()
        settings.setValue(lolocate.SETTING_PATH, str(program))
        assert lolocate.program_dir() == os.path.abspath(str(program))
        settings.setValue(lolocate.SETTING_PATH, str(tmp_path / 'missing'))
        assert lolocate.program_dir() is None


def test_profile_dir_short_enough(tmp_path):
    """
    Test that the LibreOffice profile is moved to a short folder when OpenLP's data folder is too deep for LibreOffice
    """
    deep = tmp_path / ('x' * 120)
    with patch('openlp.plugins.presentations.lib.lolocate.data_dir', return_value=str(deep)):
        path = lolocate.profile_dir()
    if lolocate.IS_WIN:
        assert len(path) <= lolocate.MAX_PROFILE_PATH and 'openlp-lo-' in path
    else:
        assert path == os.path.join(str(deep), 'profile')
    with patch('openlp.plugins.presentations.lib.lolocate.data_dir', return_value='C:/OpenLP/data'):
        assert lolocate.profile_dir() == os.path.join('C:/OpenLP/data', 'profile')


def test_openoffice_is_found_but_explained(tmp_path):
    """
    Test that Apache OpenOffice Portable is found, but reported as not usable because it only brings Python 2
    """
    # GIVEN: X:/PortableApps/OpenOfficePortable with Python 2.7
    root = tmp_path / 'PortableApps' / 'OpenOfficePortable'
    program = root / 'App' / 'openoffice' / 'program'
    program.mkdir(parents=True)
    (program / lolocate.SOFFICE).write_bytes(b'')
    (program / ('python.exe' if lolocate.IS_WIN else 'python')).write_bytes(b'')
    (program / 'python-core-2.7.18').mkdir()
    (root / 'OpenOfficePortable.exe').write_bytes(b'')

    # WHEN / THEN: It resolves from its folder and its launcher, is explained, and is only listed when asked for
    expected = os.path.abspath(str(program))
    assert lolocate.resolve(str(root)) == expected
    assert lolocate.resolve(str(root / 'OpenOfficePortable.exe')) == expected
    assert 'Python 2' in lolocate.problem(str(program))
    with patch('openlp.plugins.presentations.lib.lolocate._drive_roots', return_value=[str(tmp_path)]), \
            patch.dict(os.environ, {'ProgramFiles': '', 'ProgramFiles(x86)': '', 'ProgramW6432': ''}):
        assert expected not in lolocate.candidates(None)
        assert expected in lolocate.candidates(None, usable_only=False)


def test_collabora_portable_is_found(tmp_path):
    """
    Test that a portable Collabora Office (built on LibreOffice, with Python 3) is found
    """
    root = tmp_path / 'PortableApps' / 'CollaboraOfficePortable'
    program = make_libreoffice(root)
    with patch('openlp.plugins.presentations.lib.lolocate._drive_roots', return_value=[str(tmp_path)]), \
            patch.dict(os.environ, {'ProgramFiles': '', 'ProgramFiles(x86)': '', 'ProgramW6432': ''}):
        assert os.path.abspath(str(program)) in lolocate.candidates(None)
