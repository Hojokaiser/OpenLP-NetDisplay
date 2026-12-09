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
The :mod:`~openlp.plugins.presentations.lib.portablelocontroller` module contains the "Impress (Portable)"
presentation controller: a LibreOffice that is not installed or registered, such as LibreOffice Portable from
PortableApps.com. It is found automatically (next to OpenLP Portable, in ``X:/PortableApps`` on every drive, and in
the usual install folders), or the user chooses its folder in Settings -> Presentations.

OpenLP's own Python can not import LibreOffice's ``uno`` module, so the controller starts ``lobridge.py`` under
LibreOffice's own Python and talks to it (see :mod:`~openlp.plugins.presentations.lib.lobridgeclient`).
"""
import logging
import threading
from pathlib import Path

from PySide6 import QtCore

from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList
from openlp.plugins.presentations.lib import lolocate
from openlp.plugins.presentations.lib.lobridgeclient import BridgeClient, BridgeError
from openlp.plugins.presentations.lib.presentationcontroller import PresentationController, PresentationDocument

log = logging.getLogger(__name__)

CONTROLLER_NAME = 'LibreOfficePortable'
DISPLAY_NAME = 'Impress (Portable)'


class PortableLOController(PresentationController):
    """
    Controller for a LibreOffice that is not installed (Impress (Portable))
    """
    log.info('PortableLOController loaded')

    def __init__(self, plugin):
        super().__init__(plugin, CONTROLLER_NAME, PortableLODocument, display_name=DISPLAY_NAME)
        self.supports = ['odp']
        self.also_supports = ['ppt', 'pps', 'pptx', 'ppsx', 'pptm', 'potx', 'otp']
        self.bridge = None
        self._start_lock = threading.Lock()
        self._start_thread = None

    def check_available(self):
        """
        Impress (Portable) is used when there is no installed Impress (so there is only ever one Impress) and its folder
        is set and usable
        """
        installed = getattr(self.plugin, 'controllers', {}).get('Impress') if self.plugin is not None else None
        if installed is not None and installed is not self and installed.is_available():
            log.debug('Impress is installed: Impress (Portable) is not used')
            return False
        program = lolocate.program_dir()
        available = program is not None and lolocate.problem(program) is None
        log.debug('Impress (Portable) available: %s (%s)', available, program)
        return available

    def reset_availability(self):
        """
        The LibreOffice folder changed: check again, and stop the LibreOffice that runs from the old folder
        """
        self.available = None
        self.kill()

    def start_process(self):
        """
        Start LibreOffice in the background, so that OpenLP's start-up is not delayed
        """
        with self._start_lock:
            if self._start_thread is not None and self._start_thread.is_alive():
                return
            self._start_thread = threading.Thread(target=self._start_bridge, name='portablelo-start', daemon=True)
            self._start_thread.start()

    def _start_bridge(self):
        try:
            self.get_bridge()
        except BridgeError as error:
            log.warning('Impress (Portable) did not start: %s', error)

    def get_bridge(self):
        """
        The running bridge, started when needed

        :raises BridgeError: when LibreOffice can not be started
        """
        with self._start_lock:
            if self.bridge is not None and self.bridge.running:
                return self.bridge
            program = lolocate.program_dir()
            if program is None:
                raise BridgeError(lolocate.problem(lolocate.configured_path()) or 'LibreOffice was not found')
            bridge = BridgeClient(program, lolocate.profile_dir(), lolocate.log_dir())
            bridge.start()
            self.bridge = bridge
            return bridge

    def call(self, cmd, **args):
        return self.get_bridge().call(cmd, **args)

    def kill(self):
        """
        Close the documents and LibreOffice
        """
        log.debug('Kill Impress (Portable)')
        while self.docs:
            self.docs[0].close_presentation()
        with self._start_lock:
            if self.bridge is not None:
                self.bridge.stop()
                self.bridge = None


class PortableLODocument(PresentationDocument):
    """
    One presentation opened in Impress (Portable)
    """

    def __init__(self, controller, document_path):
        super().__init__(controller, document_path)
        self.doc_id = None
        self.texts = []
        self.slide_count = 0

    def _call(self, cmd, **args):
        return self.controller.call(cmd, doc=self.doc_id, **args)

    def _safe(self, cmd, **args):
        try:
            return self._call(cmd, **args)
        except BridgeError as error:
            log.warning('Impress (Portable) %s failed: %s', cmd, error)
            return None

    @staticmethod
    def _display_number():
        """
        The screen for the slide show: LibreOffice numbers the primary screen 1 and the other one 2, 0 means "use
        LibreOffice's own setting" (same rule as the Impress controller)
        """
        use_impress_setting = Registry().get('settings').value('presentations/impress use display setting')
        if use_impress_setting == QtCore.Qt.CheckState.Checked:
            return 0
        current = ScreenList().current
        if current is None or current.is_network:
            return 0
        return 1 if current.is_primary else 2

    def load_presentation(self):
        log.debug('Load presentation (Impress (Portable)) %s', self.file_path)
        try:
            self.doc_id = self.controller.call('load', path=str(self.file_path), display=self._display_number())
            self.slide_count = int(self._call('slide_count'))
            self.texts = self._call('texts') or []
        except BridgeError as error:
            log.warning('Impress (Portable) could not load %s: %s', self.file_path, error)
            self.doc_id = None
            return False
        self.create_thumbnails()
        self.create_titles_and_notes()
        return True

    def create_thumbnails(self):
        if self.check_thumbnails():
            return
        try:
            files = self._call('thumbnails', folder=str(self.get_temp_folder()), prefix='lo', width=1280, height=720)
        except BridgeError as error:
            log.warning('Thumbnail export failed: %s', error)
            return
        for index, name in enumerate(files or [], 1):
            path = Path(name)
            self.convert_thumbnail(path, index)
            path.unlink(missing_ok=True)

    def export_slide_images(self, folder, width, height):
        """
        Export every slide as a PNG picture for displays on the network (see PresentationDocument)
        """
        try:
            files = self._call('thumbnails', folder=str(folder), prefix='slide', width=width, height=height)
        except BridgeError as error:
            log.warning('Slide export failed: %s', error)
            return None
        return [Path(name) for name in files or []]

    def create_titles_and_notes(self):
        titles = [item.get('title') or '' for item in self.texts]
        notes = [item.get('notes') or '' for item in self.texts]
        self.save_titles_and_notes(titles, notes)

    def close_presentation(self):
        log.debug('Close presentation (Impress (Portable))')
        if self.doc_id is not None:
            bridge = self.controller.bridge
            if bridge is not None and bridge.running:
                try:
                    bridge.call('close', doc=self.doc_id)
                except BridgeError:
                    pass
            self.doc_id = None
        self.controller.remove_doc(self)

    def is_loaded(self):
        bridge = self.controller.bridge
        if self.doc_id is None or bridge is None or not bridge.running:
            return False
        # After LibreOffice crashed and the bridge restarted it, the document is gone: report "not loaded" so the
        # message listener loads it again.
        try:
            return bool(bridge.call('has_doc', doc=self.doc_id))
        except BridgeError:
            return False

    def is_active(self):
        if not self.is_loaded():
            return False
        try:
            return bool(self._call('is_active'))
        except BridgeError:
            return False

    def unblank_screen(self):
        return self._safe('unblank')

    def blank_screen(self):
        return self._safe('blank')

    def is_blank(self):
        return bool(self._safe('is_blank'))

    def stop_presentation(self):
        return self._safe('stop')

    def start_presentation(self):
        try:
            self._call('start')
        except BridgeError as error:
            log.warning('Could not start the slide show: %s', error)
            return
        # Keep the keyboard focus in OpenLP on multi screen set-ups, like the Impress controller
        if ScreenList().physical_count > 1:
            Registry().get('main_window').activateWindow()

    def get_slide_number(self):
        try:
            return int(self._call('current'))
        except (BridgeError, TypeError, ValueError):
            return 0

    def get_slide_count(self):
        return self.slide_count

    def goto_slide(self, slide_no):
        self._safe('goto', slide=int(slide_no))

    def next_step(self):
        return bool(self._safe('next'))

    def previous_step(self):
        return bool(self._safe('previous'))

    def get_slide_text(self, slide_no):
        try:
            return self.texts[slide_no - 1].get('text', '')
        except (IndexError, AttributeError):
            return ''

    def get_slide_notes(self, slide_no):
        try:
            return self.texts[slide_no - 1].get('notes', '')
        except (IndexError, AttributeError):
            return ''
