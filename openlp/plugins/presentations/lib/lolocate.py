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
The :mod:`~openlp.plugins.presentations.lib.lolocate` module finds a LibreOffice ``program`` folder: from whatever
the user points at, or automatically (LibreOffice Portable next to OpenLP or in ``X:\\PortableApps``, and installed
LibreOffice).

``resolve(path)`` accepts the LibreOffice folder, its ``program`` folder, any DLL or soffice(.exe)
inside it, ``LibreOfficePortable.exe`` or the PortableApps ``LibreOfficePortable`` folder
(``App\\libreoffice\\program``), and on macOS ``LibreOffice.app``.
"""
import glob
import os
import shutil
import string
import sys

IS_WIN = os.name == 'nt'
IS_MAC = sys.platform == 'darwin'
SOFFICE = 'soffice.exe' if IS_WIN else 'soffice'


def soffice_path(program_dir):
    return os.path.join(program_dir, SOFFICE)


def python_path(program_dir):
    """LibreOffice's bundled Python, or None (Linux distributions use the system python3 + uno)."""
    names = ['python.exe'] if IS_WIN else ['python', 'python3']
    for name in names:
        candidate = os.path.join(program_dir, name)
        if os.path.isfile(candidate):
            return candidate
    if IS_MAC:
        candidate = os.path.join(os.path.dirname(program_dir), 'Resources', 'python')
        if os.path.isfile(candidate):
            return candidate
    return None


def _is_program_dir(path):
    return bool(path) and os.path.isfile(soffice_path(path))


def resolve(path):
    """Return the absolute LibreOffice ``program`` folder for ``path``, or None."""
    if not path:
        return None
    path = os.path.abspath(os.path.expanduser(str(path).strip().strip('"')))
    if os.path.isfile(path):
        # A file inside the program folder (DLL, soffice.exe, python.exe) or LibreOfficePortable.exe
        base = os.path.basename(path).lower()
        folder = os.path.dirname(path)
        if base.startswith('libreoffice') and base.endswith('portable.exe'):
            path = folder
        elif _is_program_dir(folder):
            return folder
        else:
            path = folder
    if not os.path.isdir(path):
        return None
    candidates = [
        path,
        os.path.join(path, 'program'),
        os.path.join(path, 'App', 'libreoffice', 'program'),
        os.path.join(path, 'LibreOfficePortable', 'App', 'libreoffice', 'program'),
        os.path.join(path, 'libreoffice', 'program'),
        os.path.join(path, 'Contents', 'MacOS'),
    ]
    for candidate in candidates:
        if _is_program_dir(candidate):
            return os.path.abspath(candidate)
    return None


def problem(path):
    """A readable reason why ``path`` is not usable, or None if it is."""
    if not path or not str(path).strip():
        return 'No LibreOffice folder is set.'
    raw = os.path.abspath(os.path.expanduser(str(path).strip().strip('"')))
    if not os.path.exists(raw):
        return 'The path does not exist: {}'.format(raw)
    program = resolve(raw)
    if program is None:
        return ('No {} was found there. Choose the LibreOffice folder, its "program" folder, '
                'LibreOfficePortable.exe or the PortableApps LibreOfficePortable folder.').format(SOFFICE)
    if IS_WIN and python_path(program) is None:
        return 'This LibreOffice has no bundled Python (program\\python.exe), which the bridge needs.'
    if not IS_WIN and python_path(program) is None and shutil.which('python3') is None:
        return 'No Python for LibreOffice was found (install the python3-uno package).'
    return None


def _drive_roots():
    if not IS_WIN:
        return []
    roots = []
    for letter in string.ascii_uppercase:
        root = '{}:\\'.format(letter)
        if os.path.isdir(root):
            roots.append(root)
    return roots


def candidates(openlp_dir=None):
    """Auto-detected LibreOffice program folders, best first (no duplicates)."""
    places = []
    if openlp_dir:
        # Next to OpenLP Portable: X:\PortableApps\OpenLPPortable\App\OpenLP -> X:\PortableApps
        here = os.path.abspath(str(openlp_dir))
        for _ in range(5):
            places.append(os.path.join(here, 'LibreOfficePortable'))
            places.append(os.path.join(here, 'PortableApps', 'LibreOfficePortable'))
            parent = os.path.dirname(here)
            if parent == here:
                break
            here = parent
    for root in _drive_roots():
        places.append(os.path.join(root, 'PortableApps', 'LibreOfficePortable'))
        places.append(os.path.join(root, 'PortableApps', 'PortableApps', 'LibreOfficePortable'))
    if IS_WIN:
        for env in ('ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432'):
            base = os.environ.get(env)
            if base:
                places.extend(sorted(glob.glob(os.path.join(base, 'LibreOffice*'))))
    elif IS_MAC:
        places.extend(['/Applications/LibreOffice.app', os.path.expanduser('~/Applications/LibreOffice.app')])
    else:
        places.extend(['/usr/lib/libreoffice', '/usr/lib64/libreoffice', '/usr/local/lib/libreoffice',
                       '/opt/libreoffice'] + sorted(glob.glob('/opt/libreoffice*')) +
                      ['/snap/libreoffice/current/lib/libreoffice'])
    found = []
    for place in places:
        program = resolve(place)
        if program and os.path.normcase(program) not in [os.path.normcase(p) for p in found]:
            if problem(program) is None:
                found.append(program)
    return found


SETTING_PATH = 'presentations/libreoffice portable path'


def openlp_dir():
    """
    The folder OpenLP runs from (for OpenLP Portable: ``X:/PortableApps/OpenLPPortable/App/OpenLP``)
    """
    from openlp.core.common.applocation import AppLocation
    return str(AppLocation.get_directory(AppLocation.AppDir))


def data_dir():
    """
    Where Impress (Portable) keeps its private LibreOffice profile and its logs
    """
    from openlp.core.common.applocation import AppLocation
    return os.path.join(str(AppLocation.get_section_data_path('presentations')), 'libreoffice-portable')


# LibreOffice creates files about 120 characters deep inside its profile, and crashes at start-up when that goes past
# Windows' 260 character path limit (its crash handler then exits with code 0)
MAX_PROFILE_PATH = 120


def profile_dir():
    """
    The private LibreOffice profile of Impress (Portable): in OpenLP's data folder, or in a short folder in the temp
    folder when that path would be too long for LibreOffice on Windows
    """
    path = os.path.join(data_dir(), 'profile')
    if IS_WIN and len(path) > MAX_PROFILE_PATH:
        import hashlib
        import tempfile
        path = os.path.join(tempfile.gettempdir(), 'openlp-lo-' + hashlib.sha1(path.encode('utf-8')).hexdigest()[:8])
    return path


def log_dir():
    return os.path.join(data_dir(), 'logs')


def to_setting(path):
    """
    The value to save for a LibreOffice folder: relative to OpenLP's folder when it is on the same drive, so it keeps
    working when a USB drive gets another letter.

    :param str path: The folder the user chose
    :rtype: str
    """
    if not path:
        return ''
    path = os.path.abspath(path)
    base = openlp_dir()
    if os.path.splitdrive(path)[0].lower() == os.path.splitdrive(base)[0].lower():
        try:
            return os.path.relpath(path, base)
        except ValueError:
            pass
    return path


def from_setting(value):
    """
    The absolute LibreOffice folder for a saved value (see :func:`to_setting`)

    :param str value: The saved value
    :rtype: str
    """
    if not value:
        return ''
    value = str(value)
    if os.path.isabs(value):
        return value
    return os.path.normpath(os.path.join(openlp_dir(), value))


def configured_path():
    """
    The LibreOffice folder the user chose in the settings, or ''
    """
    from openlp.core.common.registry import Registry
    return from_setting(Registry().get('settings').value(SETTING_PATH))


def program_dir():
    """
    The LibreOffice ``program`` folder to use: the one chosen in the settings, otherwise the first one found

    :rtype: str | None
    """
    configured = configured_path()
    if configured:
        return resolve(configured)
    found = candidates(openlp_dir())
    return found[0] if found else None
