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
The :mod:`~openlp.plugins.presentations.lib.portablelogroup` module contains the "Impress (Portable) - office suite
folder" group of the Presentations settings page.
"""
import os
import tempfile
import threading

from PySide6 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.plugins.presentations.lib import lolocate
from openlp.plugins.presentations.lib.lobridgeclient import BridgeClient


class PortableLOGroupBox(QtWidgets.QGroupBox):
    """
    The LibreOffice folder of Impress (Portable): a path box, Browse, Locate file, Auto-detect, Test and a status.
    When no folder is saved, the folder that was found automatically is shown, so it can be seen and changed.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('portablelo_group_box')
        self._detected = ''
        self._test_result = None
        self.on_folder_changed = None       # called with no arguments when save() stored another folder
        self.setup_ui()
        self.retranslate_ui()

    def setup_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        self.path_label = QtWidgets.QLabel(self)
        self.path_label.setWordWrap(True)
        layout.addWidget(self.path_label)
        self.path_edit = QtWidgets.QLineEdit(self)
        self.path_edit.setObjectName('portablelo_path_edit')
        self.path_edit.textChanged.connect(self.update_status)
        layout.addWidget(self.path_edit)
        buttons = QtWidgets.QGridLayout()
        self.browse_button = QtWidgets.QPushButton(self)
        self.browse_button.setObjectName('portablelo_browse_button')
        self.browse_button.clicked.connect(self.on_browse_folder)
        self.locate_button = QtWidgets.QPushButton(self)
        self.locate_button.setObjectName('portablelo_locate_button')
        self.locate_button.clicked.connect(self.on_locate_file)
        self.detect_button = QtWidgets.QPushButton(self)
        self.detect_button.setObjectName('portablelo_detect_button')
        self.detect_button.clicked.connect(self.on_auto_detect)
        self.test_button = QtWidgets.QPushButton(self)
        self.test_button.setObjectName('portablelo_test_button')
        self.test_button.clicked.connect(self.on_test)
        buttons.addWidget(self.browse_button, 0, 0)
        buttons.addWidget(self.locate_button, 0, 1)
        buttons.addWidget(self.detect_button, 1, 0)
        buttons.addWidget(self.test_button, 1, 1)
        layout.addLayout(buttons)
        self.status_label = QtWidgets.QLabel(self)
        self.status_label.setObjectName('portablelo_status_label')
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status_label)
        self._test_timer = QtCore.QTimer(self)
        self._test_timer.setInterval(200)
        self._test_timer.timeout.connect(self._check_test)

    def retranslate_ui(self):
        self.setTitle(translate('PresentationPlugin.PresentationTab', 'Impress (Portable) - office suite folder'))
        self.path_label.setText(translate(
            'PresentationPlugin.PresentationTab',
            'An office suite with Impress that does not need to be installed, for example LibreOffice Portable from '
            'PortableApps.com, Collabora Office or another suite built on LibreOffice. '
            'Leave empty to find it automatically. On the same drive as OpenLP it is saved as a relative path.'))
        self.browse_button.setText(translate('PresentationPlugin.PresentationTab', 'Browse folder...'))
        self.locate_button.setText(translate('PresentationPlugin.PresentationTab', 'Locate file...'))
        self.detect_button.setText(translate('PresentationPlugin.PresentationTab', 'Auto-detect'))
        self.test_button.setText(translate('PresentationPlugin.PresentationTab', 'Test'))

    @property
    def settings(self):
        return Registry().get('settings')

    # ------------------------------------------------------------------ status
    def _set_status(self, is_ok, text):
        mark = '✔' if is_ok else '✘'
        self.status_label.setText('{mark} {text}'.format(mark=mark, text=text))
        self.status_label.setProperty('ok', is_ok)

    def update_status(self):
        """
        Show whether the folder in the box (or, when it is empty, an automatically found one) can be used
        """
        path = self.path_edit.text().strip()
        if not path:
            found = lolocate.candidates(lolocate.openlp_dir())
            if found:
                self._set_status(True, translate('PresentationPlugin.PresentationTab',
                                                 'Not set; found automatically: {path}').format(path=found[0]))
            else:
                # Say why a suite that was found can not be used (e.g. OpenOffice only brings Python 2)
                unusable = lolocate.candidates(lolocate.openlp_dir(), usable_only=False)
                if unusable:
                    self._set_status(False, '{path}: {reason}'.format(path=unusable[0],
                                                                      reason=lolocate.problem(unusable[0])))
                else:
                    self._set_status(False, translate('PresentationPlugin.PresentationTab',
                                                      'No office suite with Impress was found. Choose its folder.'))
            return
        problem = lolocate.problem(path)
        if problem:
            self._set_status(False, problem)
        elif path == self._detected:
            self._set_status(True, translate('PresentationPlugin.PresentationTab',
                                             'Found automatically: {path}').format(path=lolocate.resolve(path)))
        else:
            self._set_status(True, translate('PresentationPlugin.PresentationTab',
                                             'Found: {path}').format(path=lolocate.resolve(path)))

    # ------------------------------------------------------------------ buttons
    def on_browse_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, translate('PresentationPlugin.PresentationTab', 'Select the office suite\'s folder'),
            self.path_edit.text())
        if folder:
            self.path_edit.setText(os.path.normpath(folder))

    def on_locate_file(self):
        file_filter = 'Office suite (soffice.exe *Portable.exe *.dll *.exe)' if os.name == 'nt' else \
            'Office suite (soffice *)'
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, translate('PresentationPlugin.PresentationTab', 'Locate a file of the office suite'),
            self.path_edit.text(), file_filter)
        if path:
            self.path_edit.setText(os.path.normpath(lolocate.resolve(path) or path))

    def on_auto_detect(self):
        found = lolocate.candidates(lolocate.openlp_dir())
        if found:
            self._detected = found[0]
            self.path_edit.setText(found[0])
            self.update_status()
        else:
            self._set_status(False, translate('PresentationPlugin.PresentationTab',
                                              'No office suite with Impress was found.'))

    def on_test(self):
        """
        Start the LibreOffice in the box (or the one found) with a temporary profile and show its version
        """
        path = self.path_edit.text().strip()
        program = lolocate.resolve(path) if path else (lolocate.candidates(lolocate.openlp_dir()) or [None])[0]
        if program is None or lolocate.problem(program):
            self.update_status()
            return
        self.test_button.setEnabled(False)
        self.status_label.setText(translate('PresentationPlugin.PresentationTab',
                                            'Starting the office suite... (the first start can take up to a '
                                            'minute)'))
        self._test_result = None

        def run():
            client = BridgeClient(program, os.path.join(tempfile.gettempdir(), 'openlp-libreoffice-portable-test'),
                                  lolocate.log_dir())
            try:
                client.start()
                version = client.call('version')
                self._test_result = (True, '{name} {version} (Python {python})'.format(
                    name=version.get('name'), version=version.get('version'), python=version.get('python')))
            except Exception as error:
                self._test_result = (False, str(error))
            finally:
                client.stop()

        threading.Thread(target=run, daemon=True).start()
        self._test_timer.start()

    def _check_test(self):
        if self._test_result is None:
            return
        self._test_timer.stop()
        self.test_button.setEnabled(True)
        self._set_status(*self._test_result)

    # ------------------------------------------------------------------ load / save
    def load(self):
        path = lolocate.from_setting(self.settings.value(lolocate.SETTING_PATH))
        self._detected = ''
        if not path:
            found = lolocate.candidates(lolocate.openlp_dir())
            if found:
                path = self._detected = found[0]
        self.path_edit.setText(path)
        self.update_status()

    def save(self):
        """
        Save the folder. A folder that was only found automatically is not saved, so it is found again when it moves.
        """
        path = self.path_edit.text().strip()
        value = '' if path == self._detected else lolocate.to_setting(path)
        if value != (self.settings.value(lolocate.SETTING_PATH) or ''):
            self.settings.setValue(lolocate.SETTING_PATH, value)
            if self.on_folder_changed is not None:
                self.on_folder_changed()
