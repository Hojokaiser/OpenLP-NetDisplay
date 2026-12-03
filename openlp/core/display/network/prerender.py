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
The :mod:`~openlp.core.display.network.prerender` module draws service items ahead of time with OpenLP's own
display code, in a private display window that is never shown on screen.

For every text item (songs, Bibles, custom slides) it produces
  * one "words layer" per slide: the slide drawn with the item's theme on a TRANSPARENT background
    (text, outline, shadow, footer), as a PNG with alpha, and
  * one "background layer" per theme: the theme drawn with no text (solid, gradient or image), or, for
    video themes, the video file itself.

The TV stacks the two layers. Everything runs from a QTimer, one small step at a time, so OpenLP's
user interface never freezes while a service is being prepared.
"""
import copy
import hashlib
import json
import logging
from collections import deque

from PySide6 import QtCore, QtGui, QtWidgets

log = logging.getLogger(__name__)

STEP_MS = 30            # pause between steps (keeps OpenLP responsive)
SETTLE_MS = 220         # time the display page gets to lay out a slide before it is grabbed
INIT_TIMEOUT_MS = 20000


def theme_key(theme, size):
    """Stable key for a theme at a size (export_theme gives every property as JSON)."""
    try:
        data = theme.export_theme()
    except Exception:
        data = repr(sorted(vars(theme).items()))
    return hashlib.sha1('{}|{}x{}'.format(data, size.width(), size.height()).encode('utf-8')).hexdigest()


def slides_key(slides):
    """Stable key for the text of a text item's rendered slides."""
    keep = [{k: slide.get(k) for k in ('text', 'footer', 'verse', 'title')} for slide in slides]
    return hashlib.sha1(json.dumps(keep, sort_keys=True, default=str).encode('utf-8')).hexdigest()


def encode_png(image):
    data = QtCore.QByteArray()
    buffer = QtCore.QBuffer(data)
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    buffer.close()
    return bytes(data)


class Prerenderer(QtCore.QObject):
    """
    Queue of render jobs. Results are reported through callbacks:

      on_words(job_id, index, png_bytes)        one per slide
      on_background(theme_key, png_bytes)       one per (theme, size)
      on_done(job_id)                           all slides of a job are drawn
    """

    def __init__(self, size_provider, on_words, on_background, on_done, parent=None):
        super().__init__(parent)
        self.size_provider = size_provider
        self.on_words = on_words
        self.on_background = on_background
        self.on_done = on_done
        self.window = None
        self._prepared = False
        self._jobs = deque()
        self._steps = deque()
        self._busy = False
        self._started = None
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._run_step)
        self.rendered_backgrounds = set()

    # ------------------------------------------------------------------ public
    def add_job(self, job_id, slides, theme):
        """Queue all slides of a text item. ``slides`` is service_item.rendered_slides."""
        self._jobs.append((job_id, [dict(s) for s in slides], theme))
        self._kick()

    def cancel(self, job_id=None):
        if job_id is None:
            self._jobs.clear()
        else:
            self._jobs = deque(j for j in self._jobs if j[0] != job_id)

    @property
    def pending(self):
        return len(self._jobs) + (1 if self._busy else 0)

    def close(self):
        self._timer.stop()
        self._jobs.clear()
        self._steps.clear()
        if self.window is not None:
            try:
                self.window.deregister_display()
            except Exception:
                pass
            try:
                self.window.close()
            except Exception:
                pass
            self.window = None

    # ------------------------------------------------------------------ window
    def _ensure_window(self):
        size = self.size_provider()
        if self.window is not None:
            if self.window.size() != size:
                self.window.resize(size)
            if not self.window.is_initialised:
                return False
            if not self._prepared:
                # Non-live display windows show a checkerboard where the theme is transparent (OpenLP's
                # preview marker). The words layer must be truly see-through, so remove it.
                self.window.webview.page().runJavaScript("document.body.classList.remove('checkerboard');")
                self._prepared = True
                return False
            return True
        from openlp.core.display.window import DisplayWindow
        window = DisplayWindow(None, screen=None, can_show_startup_screen=False, start_hidden=True,
                               window_title='Network display renderer')
        # Rendered and grabbable, but never shown on any screen.
        window.setAttribute(QtCore.Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        window.resize(size)
        window.show()
        self.window = window
        self._started = QtCore.QElapsedTimer()
        self._started.start()
        return False

    def _kick(self):
        if not self._timer.isActive():
            self._timer.start(STEP_MS)

    # ------------------------------------------------------------------ steps
    def _run_step(self):
        try:
            self._step()
        except Exception:
            log.exception('Network display pre-render step failed')
            self._steps.clear()
            self._busy = False
            self._kick()

    def _step(self):
        if not self._ensure_window():
            if self._started is not None and self._started.elapsed() > INIT_TIMEOUT_MS:
                log.error('Network display renderer did not initialise; pre-rendering disabled')
                self._jobs.clear()
                return
            self._timer.start(100)
            return
        if not self._steps:
            if not self._jobs:
                self._busy = False
                return
            self._busy = True
            self._plan(*self._jobs.popleft())
        delay, action = self._steps.popleft()
        action()
        self._timer.start(delay)

    def _plan(self, job_id, slides, theme):
        """Turn one job into small steps: (background), words theme, verses, then slide by slide."""
        size = self.size_provider()
        window = self.window
        key = theme_key(theme, size)
        background_type = getattr(theme, 'background_type', 'solid')
        if key not in self.rendered_backgrounds and background_type not in ('video', 'stream', 'transparent'):
            background_theme = self._static_theme(theme)
            self._steps.append((STEP_MS, lambda: window.set_theme(background_theme, is_sync=True)))
            self._steps.append((SETTLE_MS, lambda: window.load_verses(
                [{'verse': 'V1', 'text': '', 'title': '', 'footer': ''}], is_sync=True)))
            self._steps.append((STEP_MS, lambda: self._grab_background(key)))
        words_theme = self._words_theme(theme)
        self._steps.append((STEP_MS, lambda: window.set_theme(words_theme, is_sync=True)))
        self._steps.append((STEP_MS, lambda: window.load_verses(slides, is_sync=True)))
        for index in range(len(slides)):
            self._steps.append((SETTLE_MS, lambda i=index: window.go_to_slide(i)))
            self._steps.append((STEP_MS, lambda i=index: self._grab_words(job_id, i)))
        self._steps.append((STEP_MS, lambda: self.on_done(job_id)))

    @staticmethod
    def _no_transitions(theme):
        theme = copy.deepcopy(theme)
        theme.display_slide_transition = False
        return theme

    def _words_theme(self, theme):
        theme = self._no_transitions(theme)
        theme.background_type = 'transparent'
        return theme

    def _static_theme(self, theme):
        return self._no_transitions(theme)

    def _grab(self):
        widget = self.window.webview
        pixmap = widget.grab()
        image = pixmap.toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32)
        return image

    def _grab_words(self, job_id, index):
        self.on_words(job_id, index, encode_png(self._grab()))

    def _grab_background(self, key):
        image = self._grab().convertToFormat(QtGui.QImage.Format.Format_RGB32)
        self.rendered_backgrounds.add(key)
        self.on_background(key, encode_png(image))


def app_processes_events():
    QtWidgets.QApplication.processEvents()
