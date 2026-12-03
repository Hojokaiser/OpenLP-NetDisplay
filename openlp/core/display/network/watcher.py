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
The :mod:`~openlp.core.display.network.watcher` module follows the live slide controller and feeds the
:class:`~openlp.core.display.network.server.NetworkDisplayServer`.

Every 40 ms a timer looks at the live controller. When the live picture changes, the live display is grabbed at
40/200/650/1300 ms (so the transition is caught) and sent as JPEG, or as PNG with alpha when a video background plays
behind the words. TVs that have the live item in their cache show it themselves and get only the slide number.
Media items are handed to the TVs as a URL and the TVs follow the clock of OpenLP's own (QtMultimedia) live player.
Items that provide their own display (PowerPoint, Impress) are grabbed from the projector screen every 250 ms when the
display is a physical screen; on a network display they are shown as slide pictures in OpenLP's own display.
"""
import hashlib
import logging
from pathlib import Path

from PySide6 import QtCore, QtGui
from PySide6.QtMultimedia import QMediaPlayer

from openlp.core.common.registry import Registry
from openlp.core.display.network.server import server_clock
from openlp.core.display.screens import ScreenList
from openlp.core.lib import ItemCapabilities
from openlp.core.ui import HideMode
from openlp.core.ui.media import MediaType, saved_looping_playback

log = logging.getLogger(__name__)

POLL_MS = 40
REGRAB_DELAYS_MS = (40, 200, 650, 1300)
SCREEN_GRAB_MS = 250
REFRESH_MS = 3000          # slow safety re-grab in frame mode (alerts, late renders); deduplicated by hash
MAX_WIDTH = 1920


def encode_image(image, image_format='JPG', quality=85):
    """
    Encode a QImage to bytes

    :param QtGui.QImage image: The image
    :param str image_format: 'JPG' or 'PNG'
    :param int quality: JPEG quality
    :rtype: bytes
    """
    data = QtCore.QByteArray()
    buffer = QtCore.QBuffer(data)
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, image_format, quality if image_format == 'JPG' else -1)
    buffer.close()
    return bytes(data)


def media_of(controller):
    """
    What media the live controller plays.

    :return: ``(kind, path)``: kind is 'video' (a media item, the TVs play it), 'background' (a video behind the words
        of a song or theme, the TVs loop it) or None
    """
    item = getattr(controller, 'service_item', None)
    play_item = getattr(controller, 'media_play_item', None)
    if item is None or play_item is None or play_item.media_type in (MediaType.Unused, MediaType.DeviceStream,
                                                                     MediaType.NetworkStream):
        return None, None
    path = play_item.media_file
    if not path or not Path(str(path)).is_file():
        return None, None
    if play_item.is_theme_background or item.is_capable(ItemCapabilities.HasBackgroundVideo):
        return 'background', str(path)
    if play_item.is_background:
        # Song background audio plays on this computer's sound system, not on the TVs
        return None, None
    if item.is_media():
        return 'video', str(path)
    return None, None


def player_state(controller):
    """
    The state of the live QtMultimedia player

    :return: ``(position in seconds, playing, rate)`` or None
    """
    media_player = getattr(getattr(controller, 'media_player', None), 'media_player', None)
    if media_player is None:
        return None
    position = max(0, media_player.position()) / 1000.0
    playing = media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
    rate = float(media_player.playbackRate() or 1.0)
    return position, playing, rate


class LiveWatcher(QtCore.QObject):
    """
    Follows the live controller and publishes what it shows to the server
    """

    def __init__(self, server, jpeg_quality=85, parent=None, sync=None):
        super().__init__(parent)
        self.server = server
        self.sync = sync              # ServiceSync: knows which service items TVs can show from cache
        self._cached = None
        self.jpeg_quality = jpeg_quality
        self._signature = None
        self._mode = None
        self._last_hash = None
        self._background_path = None
        self._anchor = None           # (position s, clock s, playing, rate) of the clock we published
        self._raw_time = None         # last player time seen (s)
        self._was_playing = False
        self._time_moving = False
        self._pending_grabs = []
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        self._screen_timer = QtCore.QTimer(self)
        self._screen_timer.setInterval(SCREEN_GRAB_MS)
        self._screen_timer.timeout.connect(self._grab_screen)
        self._refresh_timer = QtCore.QTimer(self)
        self._refresh_timer.setInterval(REFRESH_MS)
        self._refresh_timer.timeout.connect(self._grab_display)

    def start(self):
        self._timer.start()
        self._refresh_timer.start()

    def stop(self):
        self._timer.stop()
        self._screen_timer.stop()
        self._refresh_timer.stop()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def live_controller():
        if Registry().has('live_controller'):
            return Registry().get('live_controller')
        return None

    @staticmethod
    def _display(controller):
        displays = getattr(controller, 'displays', None) or []
        return displays[0] if displays else None

    def _is_black(self, controller):
        """
        Blank shows black on the TVs, and so does "show desktop" (on a physical display the desktop is not sent)
        """
        return controller.current_hide_mode in (HideMode.Blank, HideMode.Screen)

    # ------------------------------------------------------------------ polling
    def _poll(self):
        try:
            self._poll_inner()
        except Exception:
            log.exception('Network display watcher poll failed')

    def _mode_for(self, controller, item, media_kind):
        if self._is_black(controller):
            return 'black'
        if media_kind == 'video':
            return 'video'
        current = ScreenList().current
        if item is not None and item.is_capable(ItemCapabilities.ProvidesOwnDisplay) and \
                not (current is not None and current.is_network):
            return 'screen'
        return 'frame'

    def _poll_inner(self):
        controller = self.live_controller()
        if controller is None:
            return
        item = controller.service_item
        media_kind, media_path = media_of(controller)
        mode = self._mode_for(controller, item, media_kind)
        cached = None
        if mode == 'frame' and self.sync is not None and media_kind is None and \
                controller.current_hide_mode != HideMode.Theme:
            entry_id = self.sync.entry_for(item)
            if entry_id:
                cached = {'id': entry_id, 'slide': int(controller.selected_row or 0)}
        signature = (mode, getattr(item, 'unique_identifier', None), id(item), controller.selected_row, media_path,
                     controller.current_hide_mode, cached)
        if signature != self._signature:
            self._signature = signature
            self._cached = cached
            self._apply_mode(controller, mode, media_kind, media_path)
        if mode == 'video':
            self._update_clock(controller)
        self._run_pending_grabs()

    def _apply_mode(self, controller, mode, media_kind, media_path):
        log.debug('Network display mode %s %s', mode, media_path)
        self._screen_timer.stop()
        self._mode = mode
        if mode == 'black':
            self._pending_grabs = []
            self.server.set_state('black')
            return
        if mode == 'video':
            self._pending_grabs = []
            state = player_state(controller) or (0.0, False, 1.0)
            url = self.server.register_media(media_path)
            # Start "paused" until the player's time is seen moving (see _update_clock).
            self._raw_time = None
            self._was_playing = False
            self._time_moving = False
            self._anchor = (state[0], server_clock(), False, state[2])
            self.server.set_state('video', video={'url': url, 'playing': False, 'position': state[0],
                                                  'rate': state[2], 'loop': bool(saved_looping_playback(controller))})
            self.server.set_clock(state[0], False, state[2])
            return
        background = None
        if media_kind == 'background':
            background = {'url': self.server.register_media(media_path)}
        self._background_path = media_path if background else None
        # TVs that have this item cached show it themselves ('cached'); the others get live pictures.
        self.server.set_state('frame', background=background, cached=self._cached)
        self._last_hash = None
        if mode == 'screen':
            self._grab_screen()
            self._screen_timer.start()
        else:
            start = server_clock()
            self._pending_grabs = [start + delay / 1000.0 for delay in REGRAB_DELAYS_MS]

    def _run_pending_grabs(self):
        if not self._pending_grabs:
            return
        now = server_clock()
        due = [due_time for due_time in self._pending_grabs if due_time <= now]
        if due:
            self._pending_grabs = [due_time for due_time in self._pending_grabs if due_time > now]
            self._grab_display()

    def _update_clock(self, controller):
        """
        Forward the player's clock. Move the published anchor forward when the player is ahead of our prediction,
        ignore small lags, and re-anchor on real jumps (seek), pause/play or rate changes.
        """
        state = player_state(controller)
        if state is None:
            return
        position, playing, rate = state
        now = server_clock()
        # Players report "playing" while they still buffer and the time stands still. Only publish "playing" once the
        # time really moves, otherwise the TVs would run ahead.
        if playing:
            if self._raw_time is not None and position != self._raw_time:
                self._time_moving = True
            elif self._raw_time is None or not self._was_playing:
                self._time_moving = False
        else:
            self._time_moving = False
        self._raw_time = position
        self._was_playing = playing
        playing = playing and self._time_moving
        if self._anchor is None:
            self._anchor = (position, now, playing, rate)
            self.server.set_clock(position, playing, rate, at=now)
            return
        anchor_position, anchor_at, anchor_playing, anchor_rate = self._anchor
        predicted = anchor_position + ((now - anchor_at) * anchor_rate if anchor_playing else 0.0)
        error = position - predicted
        if playing != anchor_playing or rate != anchor_rate or abs(error) > 0.3 or error > 0.005:
            self._anchor = (position, now, playing, rate)
            self.server.set_clock(position, playing, rate, at=now)

    # ------------------------------------------------------------------ capture
    def _grab_display(self):
        if self._mode != 'frame':
            return
        display = self._display(self.live_controller())
        if display is None:
            return
        try:
            pixmap = display.webview.grab()
        except Exception:
            log.exception('Could not grab the live display')
            return
        if pixmap is None or pixmap.isNull() or pixmap.width() < 2:
            return
        self._publish(pixmap.toImage(), alpha=bool(self._background_path))

    def _grab_screen(self):
        if self._mode != 'screen':
            return
        current = ScreenList().current
        pixmap = current.try_grab_screen_part(0, 0, current.geometry.width(), current.geometry.height()) \
            if current is not None else None
        if pixmap is not None and not pixmap.isNull():
            self._publish(pixmap.toImage(), alpha=False)

    def _publish(self, image, alpha):
        if image.width() > MAX_WIDTH:
            image = image.scaledToWidth(MAX_WIDTH, QtCore.Qt.TransformationMode.SmoothTransformation)
        if alpha:
            data = encode_image(image.convertToFormat(QtGui.QImage.Format.Format_ARGB32), 'PNG')
            mime = 'image/png'
        else:
            if image.hasAlphaChannel():
                # Flatten transparent areas onto black (the TVs show black behind pictures).
                flat = QtGui.QImage(image.size(), QtGui.QImage.Format.Format_RGB32)
                flat.fill(QtCore.Qt.GlobalColor.black)
                painter = QtGui.QPainter(flat)
                painter.drawImage(0, 0, image)
                painter.end()
                image = flat
            data = encode_image(image, 'JPG', self.jpeg_quality)
            mime = 'image/jpeg'
        digest = hashlib.sha1(data).digest()
        if digest == self._last_hash:
            return
        self._last_hash = digest
        self.server.send_frame(data, mime)
