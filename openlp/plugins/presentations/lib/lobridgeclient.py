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
The :mod:`~openlp.plugins.presentations.lib.lobridgeclient` module starts ``lobridge.py`` under a LibreOffice's own
Python and talks to it. It is used for a LibreOffice that is not installed or registered (e.g. LibreOffice Portable).
"""
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading

from openlp.plugins.presentations.lib import lolocate as locate

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000
STRIP_PREFIXES = ('PYTHON', '_MEI', '_PYI', 'QT_', 'PYSIDE', 'SHIBOKEN', 'TCL_', 'TK_', 'SSL_CERT')
PATH_ARGS = ('path', 'folder')


def bridge_script():
    """
    lobridge.py, which LibreOffice's own Python runs: in OpenLP's plugins folder (for a frozen build next to
    OpenLP.exe, where the build copies the plugins as files), or next to this module
    """
    from openlp.core.common.applocation import AppLocation
    script = os.path.join(str(AppLocation.get_directory(AppLocation.PluginsDir)), 'presentations', 'lib', 'lobridge.py')
    if os.path.isfile(script):
        return script
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lobridge.py')


class BridgeError(Exception):
    pass


def _is_own_folder(folder):
    """
    Is ``folder`` part of the Python (or the frozen OpenLP) this program runs in? PySide6 puts its folder, full of Qt
    and other DLLs, at the front of PATH; LibreOffice must not load those (soffice then quits at once).
    """
    if not folder:
        return False
    folder = os.path.normcase(os.path.abspath(folder))
    roots = {sys.prefix, sys.base_prefix, getattr(sys, '_MEIPASS', '')}
    for root in roots:
        if root and (folder + os.sep).startswith(os.path.normcase(os.path.abspath(root)) + os.sep):
            return True
    return any(name in folder for name in ('pyside6', 'shiboken6', 'pyqt'))


def child_environment():
    """
    The environment for LibreOffice's Python. Frozen OpenLP (PyInstaller) sets PYTHONHOME/PYTHONPATH,
    _MEIPASS2, QT_PLUGIN_PATH, SSL_CERT_FILE, ... which would break another interpreter, and PySide6 adds its own
    folder to PATH.
    """
    env = {}
    for key, value in os.environ.items():
        if key.upper().startswith(STRIP_PREFIXES):
            continue
        env[key] = value
    for key in [key for key in env if key.upper() == 'PATH']:
        env[key] = os.pathsep.join(folder for folder in env[key].split(os.pathsep) if not _is_own_folder(folder))
    # PyInstaller on Linux replaces LD_LIBRARY_PATH and keeps the original in LD_LIBRARY_PATH_ORIG.
    if 'LD_LIBRARY_PATH_ORIG' in env:
        env['LD_LIBRARY_PATH'] = env.pop('LD_LIBRARY_PATH_ORIG')
    elif sys.platform.startswith('linux') and getattr(sys, 'frozen', False):
        env.pop('LD_LIBRARY_PATH', None)
    return env


def bridge_python(program_dir):
    """The interpreter that can import uno for this LibreOffice."""
    python = locate.python_path(program_dir)
    if python:
        return python
    if os.name != 'nt':
        return shutil.which('python3')
    return None


class BridgeClient(object):
    """Starts lobridge.py and talks JSON lines to it. Thread safe."""

    def __init__(self, program_dir, profile_dir, log_dir=None, start_timeout=90):
        self.program_dir = os.path.abspath(program_dir)
        self.profile_dir = os.path.abspath(profile_dir)
        self.log_dir = os.path.abspath(log_dir) if log_dir else None
        self.start_timeout = start_timeout
        self.process = None
        self.sock = None
        self._reader = None
        self._lock = threading.Lock()
        self._id = 0

    # ------------------------------------------------------------------ lifecycle
    @property
    def running(self):
        return self.process is not None and self.process.poll() is None and self.sock is not None

    def start(self):
        if self.running:
            return
        python = bridge_python(self.program_dir)
        if not python:
            raise BridgeError(locate.problem(self.program_dir) or 'No Python found for LibreOffice')
        os.makedirs(self.profile_dir, exist_ok=True)
        log_file = None
        stderr = subprocess.DEVNULL
        if self.log_dir:
            os.makedirs(self.log_dir, exist_ok=True)
            log_file = os.path.join(self.log_dir, 'lobridge.log')
            stderr = open(os.path.join(self.log_dir, 'lobridge-stderr.log'), 'ab')
        command = [python, bridge_script(), '--soffice', locate.soffice_path(self.program_dir),
                   '--profile', self.profile_dir]
        if log_file:
            command += ['--log', log_file]
        log.info('Starting LibreOffice bridge: %s', command)
        kwargs = {}
        if os.name == 'nt':
            kwargs['creationflags'] = CREATE_NO_WINDOW
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                                            cwd=self.program_dir, env=child_environment(), **kwargs)
        finally:
            if stderr is not subprocess.DEVNULL:
                stderr.close()
        # select() does not work on Windows pipes: read the first line on a thread.
        result = {}

        def read_first_line():
            try:
                result['line'] = self.process.stdout.readline().decode('utf-8', 'replace').strip()
            except Exception as error:
                result['line'] = 'LOBRIDGE ERROR {}'.format(error)

        reader = threading.Thread(target=read_first_line, daemon=True)
        reader.start()
        reader.join(self.start_timeout)
        line = result.get('line')
        if line is None:
            self.kill()
            raise BridgeError('LibreOffice did not start within {} s'.format(self.start_timeout))
        if not line.startswith('LOBRIDGE PORT '):
            self.kill()
            if line.startswith('LOBRIDGE ERROR '):
                raise BridgeError(line[len('LOBRIDGE ERROR '):])
            raise BridgeError('Unexpected output from the LibreOffice bridge: {!r}'.format(line))
        port = int(line.split()[2])
        self.sock = socket.create_connection(('127.0.0.1', port), timeout=10)
        self.sock.settimeout(None)
        self._reader = self.sock.makefile('r', encoding='utf-8', newline='\n')

    def stop(self, timeout=20):
        """Ask the bridge to quit (closes LibreOffice), then make sure it is gone."""
        if self.process is None:
            return
        if self.sock is not None:
            try:
                self.call('quit', timeout=5)
            except Exception:
                pass
        try:
            self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            self.kill()
        self._close_socket()
        self.process = None

    def kill(self):
        if self.process is None:
            return
        try:
            if os.name == 'nt':
                subprocess.call(['taskkill', '/F', '/T', '/PID', str(self.process.pid)], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            else:
                self.process.kill()
            self.process.wait(5)
        except Exception:
            pass
        self._close_socket()
        self.process = None

    def _close_socket(self):
        for item in (self._reader, self.sock):
            try:
                if item is not None:
                    item.close()
            except Exception:
                pass
        self._reader = None
        self.sock = None

    # ------------------------------------------------------------------ calls
    def call(self, cmd, timeout=120, **args):
        """Send one command and return its result. Raises BridgeError."""
        for key in PATH_ARGS:
            if args.get(key) is not None:
                # The bridge runs with LibreOffice's program folder as its working directory.
                args[key] = os.path.abspath(str(args[key]))
        with self._lock:
            if self.sock is None:
                raise BridgeError('The LibreOffice bridge is not running')
            self._id += 1
            request = dict(args, id=self._id, cmd=cmd)
            try:
                self.sock.settimeout(timeout)
                self.sock.sendall((json.dumps(request) + '\n').encode('utf-8'))
                while True:
                    line = self._reader.readline()
                    if not line:
                        raise BridgeError('The LibreOffice bridge closed the connection')
                    response = json.loads(line)
                    if response.get('id') == self._id:
                        break
            except (OSError, ValueError) as error:
                self._close_socket()
                raise BridgeError('LibreOffice bridge failed: {}'.format(error))
            finally:
                if self.sock is not None:
                    self.sock.settimeout(None)
        if not response.get('ok'):
            raise BridgeError(response.get('error') or 'unknown error')
        return response.get('result')
