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
The :mod:`~openlp.core.display.network.server` module contains a small, dependency free HTTP/1.1 and
WebSocket server that streams OpenLP's live output to network displays (TVs running the receiver web page
or the receiver app) and finds those displays on the local network.

This module deliberately does not import Qt, ``http.server``, ``socketserver`` or
``mimetypes`` (frozen OpenLP builds do not always ship them). It only uses
modules that every frozen OpenLP build contains: socket, threading, json,
hashlib, base64, struct, os, time, logging, collections, urllib.parse.

Design:

* One accept thread, one thread per TCP connection (HTTP keep-alive or WebSocket).
* Every WebSocket client has its own writer thread and its own outgoing queue, so a
  slow TV never blocks the caller (OpenLP's Qt thread). Pending ``frame`` and
  ``sync`` messages are coalesced: a newer frame replaces an unsent older one.
* A sync thread broadcasts the media clock every 500 ms.
* A UDP thread sends a discovery beacon to 255.255.255.255:<port> every 2 s and listens on the same port
  for announcements from receivers (``{"app": "openlp-receiver", "role": "display", ...}``).
"""
import base64
import hashlib
import json
import logging
import os
import socket
import struct
import threading
import time
from collections import deque
from urllib.parse import unquote, urlsplit, quote

log = logging.getLogger(__name__)

WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
# Version 1 is the protocol of the OpenLP 3.1 receiver plugin. Version 2 adds optional fields only (receiver id, role,
# capabilities, the 'identify' message), so receivers and servers of both versions work together.
PROTOCOL_VERSION = 2
DEFAULT_PORT = 4318
SYNC_INTERVAL = 0.5
BEACON_INTERVAL = 2.0
CHUNK = 64 * 1024
MAX_HEADER = 16 * 1024
MAX_QUEUE_BYTES = 64 * 1024 * 1024
# Downloads a TV makes to fill its cache ('?prefetch=1') are paced so live control and live video always
# have headroom on a slow network. Bytes per second; 0 = unlimited.
PREFETCH_RATE = 4 * 1024 * 1024

CONTENT_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.htm': 'text/html; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.json': 'application/json',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.gif': 'image/gif',
    '.bmp': 'image/bmp',
    '.webp': 'image/webp',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.mp4': 'video/mp4',
    '.m4v': 'video/mp4',
    '.mov': 'video/quicktime',
    '.webm': 'video/webm',
    '.mkv': 'video/x-matroska',
    '.ogv': 'video/ogg',
    '.ogg': 'audio/ogg',
    '.oga': 'audio/ogg',
    '.mp3': 'audio/mpeg',
    '.m4a': 'audio/mp4',
    '.aac': 'audio/aac',
    '.wav': 'audio/wav',
    '.flac': 'audio/flac',
    '.avi': 'video/x-msvideo',
    '.wmv': 'video/x-ms-wmv',
    '.mpg': 'video/mpeg',
    '.mpeg': 'video/mpeg',
    '.ts': 'video/mp2t',
}

# The only static files that are ever served. Anything else is a 404, which makes
# path traversal impossible by construction.
STATIC_ROUTES = {
    '/': 'receiver.html',
    '/index.html': 'receiver.html',
    '/receiver.html': 'receiver.html',
    '/receiver.css': 'receiver.css',
    '/receiver.js': 'receiver.js',
}

REASONS = {200: 'OK', 101: 'Switching Protocols', 204: 'No Content', 206: 'Partial Content', 304: 'Not Modified',
           400: 'Bad Request', 403: 'Forbidden', 404: 'Not Found', 405: 'Method Not Allowed',
           416: 'Range Not Satisfiable', 426: 'Upgrade Required', 500: 'Internal Server Error'}


def default_static_dir():
    """
    The folder with the receiver page: in OpenLP's application folder, like the display's HTML files (for a frozen
    build the folder of OpenLP.exe), or next to this module when used on its own
    """
    try:
        from openlp.core.common.applocation import AppLocation
        folder = os.path.join(str(AppLocation.get_directory(AppLocation.AppDir)), 'core', 'display', 'network', 'html')
        if os.path.isdir(folder):
            return folder
    except ImportError:
        pass
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'html')


def content_type_for(name):
    return CONTENT_TYPES.get(os.path.splitext(name)[1].lower(), 'application/octet-stream')


def server_clock():
    """
    The clock behind every media position and ``server_time`` (seconds). time.perf_counter() is
    monotonic and high resolution; time.monotonic() ticks in 15.6 ms steps on Windows.
    """
    return time.perf_counter()


def now_ms():
    """The server clock used for every ``server_time`` value (monotonic, milliseconds)."""
    return server_clock() * 1000.0


def parse_range(header, size):
    """
    Parse a single ``Range: bytes=...`` header.

    :return: ``None`` for "no/ignored range", ``(start, end)`` inclusive, or ``False`` if unsatisfiable.
    """
    if not header:
        return None
    header = header.strip()
    if not header.lower().startswith('bytes='):
        return None
    spec = header[6:].split(',')[0].strip()
    if '-' not in spec:
        return None
    first, last = spec.split('-', 1)
    first, last = first.strip(), last.strip()
    try:
        if first == '':
            if last == '':
                return None
            length = int(last)
            if length <= 0:
                return False
            start = max(0, size - length)
            end = size - 1
        else:
            start = int(first)
            end = int(last) if last else size - 1
            end = min(end, size - 1)
    except ValueError:
        return None
    if size == 0 or start >= size or start > end or start < 0:
        return False
    return start, end


def ws_accept_key(key):
    return base64.b64encode(hashlib.sha1((key.strip() + WS_GUID).encode('ascii')).digest()).decode('ascii')


def ws_frame(payload, opcode=0x1):
    """Encode one unmasked (server to client) WebSocket frame."""
    if isinstance(payload, str):
        payload = payload.encode('utf-8')
    length = len(payload)
    head = bytes([0x80 | opcode])
    if length < 126:
        head += bytes([length])
    elif length < 65536:
        head += bytes([126]) + struct.pack('!H', length)
    else:
        head += bytes([127]) + struct.pack('!Q', length)
    return head + payload


def _recv_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError('connection closed')
        data += chunk
    return bytes(data)


def read_ws_frame(sock):
    """Read one WebSocket frame. Returns ``(fin, opcode, payload)``."""
    b1, b2 = _recv_exact(sock, 2)
    fin = bool(b1 & 0x80)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack('!H', _recv_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack('!Q', _recv_exact(sock, 8))[0]
    if length > 16 * 1024 * 1024:
        raise ConnectionError('frame too large')
    mask = _recv_exact(sock, 4) if masked else None
    payload = _recv_exact(sock, length) if length else b''
    if mask:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return fin, opcode, payload


def delivery_mode(mode, cached_ready, capabilities):
    """
    Choose how one receiver gets the live output.

    :param str mode: The server's mode: 'black', 'frame' (live pictures) or 'video' (the receiver plays the file)
    :param bool cached_ready: The live item is in the receiver's cache
    :param dict capabilities: What the receiver said it can do (empty for protocol 1 receivers, which can do all)
    :return: 'cached', 'frame', 'video' or 'black'. ('stream' is reserved for receivers that can only play a video
        stream; it is not produced yet.)
    :rtype: str
    """
    modes = capabilities.get('modes') if isinstance(capabilities, dict) else None
    can = (lambda name: True) if not isinstance(modes, list) else (lambda name: name in modes)
    if mode == 'frame' and cached_ready and can('cached'):
        return 'cached'
    if mode in ('frame', 'video') and not can(mode):
        return 'frame' if mode == 'video' and can('frame') else 'black'
    return mode


def parse_announcement(data):
    """
    Parse a UDP datagram from a receiver that offers itself as a display.

    Accepted: ``{"app": "openlp-receiver", "role": "display", "id": ..., "name": ..., "width": ..., "height": ...}``
    (``"app": "openlp-display"`` is accepted as well). Beacons of OpenLP itself (role "server" or no role) and
    anything else return None.

    :param bytes data: The datagram
    :return: dict with id, name, width, height and port, or None
    """
    try:
        message = json.loads(data.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(message, dict):
        return None
    app = message.get('app')
    if not (app == 'openlp-display' or (app == 'openlp-receiver' and message.get('role') == 'display')):
        return None
    receiver_id = str(message.get('id') or '')[:64]
    if not receiver_id:
        return None
    try:
        width = max(0, min(int(message.get('width') or 0), 16384))
        height = max(0, min(int(message.get('height') or 0), 16384))
    except (TypeError, ValueError):
        width = height = 0
    return {'id': receiver_id, 'name': str(message.get('name') or '')[:60], 'width': width, 'height': height,
            'device': str(message.get('device') or '')[:30]}


class WSClient(object):
    """One connected receiver. Writes happen on a private thread from a private queue."""

    def __init__(self, server, sock, address, user_agent=''):
        self.server = server
        self.sock = sock
        self.address = address
        self.user_agent = user_agent
        self.connected_at = time.time()
        self.alive = True
        self.name = ''
        self.receiver_id = ''       # stable id the receiver sends in its hello (kept in its local storage)
        self.role = 'display'
        self.protocol = 1
        self.capabilities = {}
        self.width = 0              # the receiver's screen size in device pixels, if it told us
        self.height = 0
        self.ready = set()          # service item ids this TV has fully cached
        self.progress = {}          # what the TV last reported about its cache
        self.cached_mode = False    # True while this TV shows the live item from its own cache
        self._queue = deque()
        self._queued_bytes = 0
        self._cond = threading.Condition()
        self._writer = threading.Thread(target=self._write_loop, name='receiver-ws-writer', daemon=True)

    @property
    def key(self):
        """
        The receiver's id, or one made from its address for receivers that send none (protocol 1)
        """
        return self.receiver_id or 'ip-{address}'.format(address=self.address[0] if self.address else '')

    def start(self):
        self._writer.start()

    def enqueue(self, chunks, key=None):
        """
        Queue one logical message (a list of already encoded frames).

        :param key: messages with a key ('frame', 'sync', 'state') replace an unsent message with the same key.
        """
        if not self.alive:
            return
        size = sum(len(c) for c in chunks)
        with self._cond:
            if key is not None:
                for index, (old_key, old_chunks, old_size) in enumerate(self._queue):
                    if old_key == key:
                        del self._queue[index]
                        self._queued_bytes -= old_size
                        break
            self._queue.append((key, chunks, size))
            self._queued_bytes += size
            overflow = self._queued_bytes > MAX_QUEUE_BYTES
            self._cond.notify()
        if overflow:
            log.warning('Receiver client %s is too slow, disconnecting', self.address)
            self.close()

    def send_json(self, message, key=None):
        self.enqueue([ws_frame(json.dumps(message, separators=(',', ':')))], key)

    def _write_loop(self):
        while True:
            with self._cond:
                while self.alive and not self._queue:
                    self._cond.wait(1.0)
                if not self.alive:
                    return
                key, chunks, size = self._queue.popleft()
                self._queued_bytes -= size
            try:
                for chunk in chunks:
                    self.sock.sendall(chunk)
            except OSError:
                self.close()
                return

    def close(self):
        with self._cond:
            if not self.alive:
                return
            self.alive = False
            self._cond.notify_all()
        try:
            self.sock.sendall(ws_frame(b'\x03\xe8', 0x8))
        except OSError:
            pass
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        self.server._remove_client(self)


class NetworkDisplayServer(object):
    """
    HTTP + WebSocket server. Thread safe; every public method may be called from the Qt thread.
    """

    def __init__(self, port=DEFAULT_PORT, static_dir=None, name='OpenLP', host='0.0.0.0', beacon=True):
        self.port = port
        self.host = host
        self.name = name
        self.static_dir = static_dir or default_static_dir()
        self.beacon_enabled = beacon
        self._sock = None
        self._running = False
        self._threads = []
        self._lock = threading.RLock()
        self._clients = []
        self._media = {}            # token -> absolute path
        self._assets = {}           # asset id -> (bytes, content type); content addressed, never change
        self._manifest = None       # the service, as sent to TVs for caching (see set_manifest)
        self.prefetch_rate = PREFETCH_RATE
        self._frame_id = 0
        self._last_frame = None     # (message dict, bytes)
        self._state = {'mode': 'black', 'video': None, 'background': None, 'cached': None}
        # Media clock: position (s) at monotonic time ``at`` (s), playing, rate
        self._clock = None
        self._blanked = set()         # receiver ids that show black whatever is live (blanked one by one)
        self._paused = set()          # receiver ids that were "disconnected" in the Projector/Smart TV Controller
        self._standby = set()         # receiver ids that were put in standby
        self.on_client_change = None  # optional callback(count)
        self.on_announcement = None   # optional callback(address, dict) for UDP announcements from receivers
        self.server_id = ''           # this OpenLP's id in beacons, so receivers can tell two OpenLPs apart

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        if self._running:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) if os.name != 'nt' else None
        if os.name == 'nt' and hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((self.host, self.port))
        sock.listen(32)
        sock.settimeout(0.5)
        self._sock = sock
        self.port = sock.getsockname()[1]
        self._running = True
        self._spawn(self._accept_loop, 'receiver-accept')
        self._spawn(self._sync_loop, 'receiver-sync')
        if self.beacon_enabled:
            self._spawn(self._udp_loop, 'receiver-udp')
        log.info('Receiver server listening on port %s', self.port)

    def stop(self):
        self._running = False
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        for client in self.clients():
            client.close()
        for thread in self._threads:
            thread.join(2)
        self._threads = []

    def _spawn(self, target, name):
        thread = threading.Thread(target=target, name=name, daemon=True)
        thread.start()
        self._threads.append(thread)

    # ------------------------------------------------------------------ public API
    def clients(self):
        with self._lock:
            return list(self._clients)

    @property
    def client_count(self):
        return len(self.clients())

    def register_media(self, path):
        """
        Make a local file available over HTTP. Returns the relative URL to it.

        The URL is stable for the same file content (path, size and modification time), also across
        OpenLP restarts, so a TV that cached the file earlier never downloads it again.
        """
        path = os.path.abspath(str(path))
        try:
            stat = os.stat(path)
            identity = '{}|{}|{}'.format(os.path.normcase(path), stat.st_size, int(stat.st_mtime))
        except OSError:
            identity = os.path.normcase(path)
        token = hashlib.sha1(identity.encode('utf-8')).hexdigest()[:16]
        with self._lock:
            self._media[token] = path
            # Keep the table bounded; a service rarely has more than a few dozen files.
            if len(self._media) > 512:
                del self._media[next(iter(self._media))]
        return '/media/{}/{}'.format(token, quote(os.path.basename(path)))

    def media_path(self, token):
        with self._lock:
            return self._media.get(token)

    def add_asset(self, data, content_type='image/png'):
        """
        Store generated bytes (a pre-rendered words or background layer). Returns its URL. The id is the
        SHA-1 of the content, so identical pictures are stored and downloaded once.
        """
        asset_id = hashlib.sha1(data).hexdigest()[:24]
        extension = {'image/png': '.png', 'image/jpeg': '.jpg'}.get(content_type, '')
        with self._lock:
            self._assets[asset_id] = (data, content_type)
        return '/asset/{}{}'.format(asset_id, extension)

    def drop_assets(self, keep_urls):
        """Forget generated assets that are no longer referenced (e.g. after the service changed)."""
        keep = set(url.rsplit('/', 1)[-1].split('.')[0] for url in keep_urls if url)
        with self._lock:
            for asset_id in [a for a in self._assets if a not in keep]:
                del self._assets[asset_id]

    def asset(self, asset_id):
        with self._lock:
            return self._assets.get(asset_id)

    def set_manifest(self, manifest):
        """
        Publish the service for caching: {'version', 'items': [{'id', 'kind', 'title', ...}], 'live'}.
        TVs download what it lists (in service order) and report back which items they have.
        """
        with self._lock:
            if manifest == self._manifest:
                return
            self._manifest = manifest
        self._broadcast_json({'type': 'manifest', 'manifest': manifest}, key='manifest')

    def get_manifest(self):
        with self._lock:
            return self._manifest

    def client_status(self):
        """One dict per TV, for the settings tab."""
        status = []
        for client in self.clients():
            progress = dict(client.progress)
            status.append({'address': client.address[0] if client.address else '', 'name': client.name,
                           'id': client.receiver_id, 'role': client.role, 'protocol': client.protocol,
                           'capabilities': dict(client.capabilities), 'width': client.width,
                           'height': client.height, 'ready_items': len(client.ready), 'progress': progress,
                           'cached_mode': client.cached_mode,
                           'blank': self.is_receiver_blank(client.key), 'power': self.receiver_power(client.key),
                           'mac': client.capabilities.get('mac', '')})
        return status

    def set_state(self, mode, video=None, background=None, cached=None):
        """
        Set the presentation mode and broadcast it.

        :param mode: 'frame', 'video' or 'black'
        :param video: dict(url, playing, position, rate, loop) or None
        :param background: dict(url) or None
        :param cached: dict(id, slide) when the live item is a pre-rendered service item. TVs that have
            that item cached get mode 'cached' and show it from their cache; the others get ``mode``
            (normally 'frame') and live pictures.
        """
        state = {'mode': mode, 'video': video, 'background': background, 'cached': cached}
        with self._lock:
            if state == self._state:
                return
            self._state = state
            if video:
                self._clock = {'position': float(video.get('position', 0.0)), 'at': server_clock(),
                               'playing': bool(video.get('playing')), 'rate': float(video.get('rate', 1.0))}
            elif mode != 'video':
                self._clock = None
        for client in self.clients():
            self._send_state(client)

    def _send_state(self, client):
        was_cached = client.cached_mode
        client.send_json(self._state_message(client), key='state')
        if was_cached and not client.cached_mode:
            # Back to live pictures: give it the latest one at once.
            with self._lock:
                last_frame = self._last_frame
            if last_frame:
                message, data = last_frame
                client.enqueue([ws_frame(json.dumps(message)), ws_frame(data, 0x2)], key='frame')

    def get_state(self):
        with self._lock:
            return dict(self._state)

    def set_clock(self, position, playing, rate=1.0, at=None):
        """
        Update the media clock. Broadcasts at once when play state, rate or position jumps.

        :param position: media position in seconds at time ``at``
        :param at: ``server_clock()`` value the position refers to (default: now)
        """
        now = server_clock() if at is None else at
        with self._lock:
            previous = self._clock
            self._clock = {'position': float(position), 'at': now, 'playing': bool(playing), 'rate': float(rate)}
            if self._state.get('video'):
                self._state['video'] = dict(self._state['video'], position=float(position), playing=bool(playing),
                                            rate=float(rate))
        jumped = previous is None or previous['playing'] != bool(playing) or previous['rate'] != float(rate)
        if previous is not None and not jumped:
            expected = previous['position'] + ((now - previous['at']) * previous['rate'] if previous['playing'] else 0)
            jumped = abs(expected - float(position)) > 0.3
        if jumped:
            self._send_sync()

    def clock_position(self):
        """Current extrapolated media position, or None."""
        with self._lock:
            clock = self._clock
        if not clock:
            return None
        if clock['playing']:
            return clock['position'] + (server_clock() - clock['at']) * clock['rate']
        return clock['position']

    def set_receiver_blank(self, receiver_id, is_blank):
        """
        Black out one receiver (for example the TV in the entrance) while the others keep showing the live output

        :param str receiver_id: The receiver's id
        :param bool is_blank: True to show black, False to show the live output again
        """
        with self._lock:
            if is_blank:
                self._blanked.add(receiver_id)
            else:
                self._blanked.discard(receiver_id)
        for client in self.clients():
            if client.key == receiver_id:
                self._send_state(client)

    def is_receiver_blank(self, receiver_id):
        with self._lock:
            return receiver_id in self._blanked

    def set_receiver_power(self, receiver_id, power):
        """
        Pause a receiver, put it in standby, or bring it back.

        A paused receiver shows "Paused by OpenLP" and gets nothing until it is resumed. A receiver in standby shows
        black and lets its device sleep (it stops keeping the screen on; an app may also switch the screen off). Both
        are sent as mode "black" with an extra ``power`` field, so receivers of protocol 1 just show black.

        :param str receiver_id: The receiver's id
        :param str power: 'on', 'paused' or 'standby'
        """
        with self._lock:
            self._paused.discard(receiver_id)
            self._standby.discard(receiver_id)
            if power == 'paused':
                self._paused.add(receiver_id)
            elif power == 'standby':
                self._standby.add(receiver_id)
        for client in self.clients():
            if client.key == receiver_id:
                self._send_state(client)

    def receiver_power(self, receiver_id):
        """
        'on', 'paused' or 'standby'
        """
        with self._lock:
            if receiver_id in self._standby:
                return 'standby'
            if receiver_id in self._paused:
                return 'paused'
            return 'on'

    def identify(self, text, receiver_id=None):
        """
        Show ``text`` large on one receiver (or on all of them) for a few seconds, like "Identify Screens".

        :param str text: The text to show
        :param str receiver_id: The receiver's id, or None for every receiver
        :return: the number of receivers the message was sent to
        """
        count = 0
        for client in self.clients():
            if receiver_id is None or client.receiver_id == receiver_id:
                client.send_json({'type': 'identify', 'text': str(text)[:120]})
                count += 1
        return count

    def send_frame(self, data, mime='image/jpeg'):
        """Broadcast one image (JPEG or PNG bytes)."""
        with self._lock:
            self._frame_id += 1
            message = {'type': 'frame', 'frame_id': self._frame_id, 'mime': mime, 'size': len(data)}
            self._last_frame = (message, data)
            clients = list(self._clients)
        chunks = [ws_frame(json.dumps(message)), ws_frame(data, 0x2)]
        for client in clients:
            if client.cached_mode or self.receiver_power(client.key) != 'on':
                continue        # it shows this item from its own cache, or it is paused; save the bandwidth
            client.enqueue(chunks, key='frame')
        return message['frame_id']

    # ------------------------------------------------------------------ internals
    def _state_message(self, client=None):
        with self._lock:
            message = {'type': 'state', 'server_time': now_ms()}
            message.update(self._state)
            if message.get('video') and self._clock:
                message['video'] = dict(message['video'], position=self.clock_position(),
                                        playing=self._clock['playing'], rate=self._clock['rate'])
            cached = message.get('cached')
        if client is not None:
            message['mode'] = delivery_mode(message['mode'], bool(cached and cached.get('id') in client.ready),
                                            client.capabilities)
            power = self.receiver_power(client.key)
            if power != 'on':
                message.update(mode='black', video=None, background=None, cached=None, power=power)
            elif self.is_receiver_blank(client.key):
                message['mode'] = 'black'
            client.cached_mode = message['mode'] == 'cached'
        return message

    def _sync_message(self):
        with self._lock:
            clock = self._clock
        if not clock:
            return None
        return {'type': 'sync', 'position': self.clock_position(), 'playing': clock['playing'],
                'rate': clock['rate'], 'server_time': now_ms()}

    def _send_sync(self):
        message = self._sync_message()
        if message:
            self._broadcast_json(message, key='sync')

    def _broadcast_json(self, message, key=None):
        chunks = [ws_frame(json.dumps(message, separators=(',', ':')))]
        for client in self.clients():
            client.enqueue(chunks, key)

    def _remove_client(self, client):
        with self._lock:
            if client not in self._clients:
                return
            self._clients.remove(client)
            count = len(self._clients)
        log.info('Receiver client %s disconnected (%d connected)', client.address, count)
        self._notify_clients(count)

    def _notify_clients(self, count):
        callback = self.on_client_change
        if callback:
            try:
                callback(count)
            except Exception:
                log.exception('client change callback failed')

    def _accept_loop(self):
        while self._running:
            try:
                conn, address = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.settimeout(None)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            threading.Thread(target=self._handle_connection, args=(conn, address), name='receiver-conn',
                             daemon=True).start()

    def _sync_loop(self):
        while self._running:
            time.sleep(SYNC_INTERVAL)
            try:
                self._send_sync()
            except Exception:
                log.exception('sync failed')

    def beacon_payload(self):
        """The UDP datagram that tells receivers where this OpenLP is."""
        return json.dumps({'app': 'openlp-receiver', 'role': 'server', 'name': self.name, 'port': self.port,
                           'id': self.server_id}).encode('utf-8')

    def _open_udp_socket(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, 'SIO_UDP_CONNRESET'):
            # Windows: do not report "port unreachable" of an earlier datagram as an error on the next receive
            sock.ioctl(socket.SIO_UDP_CONNRESET, False)
        try:
            sock.bind(('', self.port))
        except OSError:
            # Another program owns the port: still send beacons, but announcements cannot be heard.
            log.warning('UDP port %s is in use; network displays are only found when they connect', self.port)
        sock.settimeout(0.2)
        return sock

    def _udp_loop(self):
        sock = self._open_udp_socket()
        next_beacon = 0.0
        try:
            while self._running:
                now = time.monotonic()
                if now >= next_beacon:
                    next_beacon = now + BEACON_INTERVAL
                    try:
                        sock.sendto(self.beacon_payload(), ('255.255.255.255', self.port))
                    except OSError:
                        pass
                try:
                    data, address = sock.recvfrom(4096)
                except (socket.timeout, BlockingIOError):
                    continue
                except OSError:
                    # Windows reports ICMP "port unreachable" from an earlier send as an error here
                    time.sleep(0.2)
                    continue
                announcement = parse_announcement(data)
                callback = self.on_announcement
                if announcement and callback:
                    try:
                        callback(address[0], announcement)
                    except Exception:
                        log.exception('announcement callback failed')
        finally:
            sock.close()

    # ------------------------------------------------------------------ HTTP
    def _handle_connection(self, conn, address):
        buffer = b''
        try:
            conn.settimeout(30)
            while self._running:
                while b'\r\n\r\n' not in buffer:
                    if len(buffer) > MAX_HEADER:
                        self._send_simple(conn, 400, keep_alive=False)
                        return
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buffer += chunk
                head, buffer = buffer.split(b'\r\n\r\n', 1)
                lines = head.decode('iso-8859-1').split('\r\n')
                try:
                    method, target, version = lines[0].split(' ', 2)
                except ValueError:
                    self._send_simple(conn, 400, keep_alive=False)
                    return
                headers = {}
                for line in lines[1:]:
                    if ':' in line:
                        name, value = line.split(':', 1)
                        headers[name.strip().lower()] = value.strip()
                # Discard any request body.
                length = int(headers.get('content-length', '0') or 0)
                while len(buffer) < length:
                    chunk = conn.recv(min(65536, length - len(buffer)))
                    if not chunk:
                        return
                    buffer += chunk
                buffer = buffer[length:]
                keep_alive = version.upper() == 'HTTP/1.1' and headers.get('connection', '').lower() != 'close'
                if 'upgrade' in headers.get('connection', '').lower() and \
                        headers.get('upgrade', '').lower() == 'websocket':
                    self._handle_websocket(conn, address, headers)
                    return
                if not self._handle_http(conn, method.upper(), target, headers, keep_alive):
                    return
        except (OSError, ConnectionError):
            pass
        except Exception:
            log.exception('receiver connection error')
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _send_head(self, conn, status, headers, keep_alive):
        lines = ['HTTP/1.1 {} {}'.format(status, REASONS.get(status, 'OK'))]
        headers = dict(headers)
        headers.setdefault('Connection', 'keep-alive' if keep_alive else 'close')
        headers.setdefault('Cache-Control', 'no-cache')
        headers.setdefault('Access-Control-Allow-Origin', '*')
        for name, value in headers.items():
            lines.append('{}: {}'.format(name, value))
        conn.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode('iso-8859-1'))

    def _send_simple(self, conn, status, body=None, content_type='text/plain; charset=utf-8', keep_alive=True,
                     head_only=False, extra=None):
        if body is None:
            body = '{} {}\n'.format(status, REASONS.get(status, '')).encode('utf-8')
        elif isinstance(body, str):
            body = body.encode('utf-8')
        headers = {'Content-Type': content_type, 'Content-Length': str(len(body))}
        if extra:
            headers.update(extra)
        self._send_head(conn, status, headers, keep_alive)
        if not head_only:
            conn.sendall(body)
        return keep_alive

    def _handle_http(self, conn, method, target, headers, keep_alive):
        """Serve one request. Returns False when the connection must be closed."""
        if method not in ('GET', 'HEAD'):
            return self._send_simple(conn, 405, keep_alive=keep_alive, extra={'Allow': 'GET, HEAD'})
        head_only = method == 'HEAD'
        parts_url = urlsplit(target)
        path = parts_url.path
        rate = self.prefetch_rate if 'prefetch=1' in (parts_url.query or '') else 0
        if path in STATIC_ROUTES:
            return self._serve_static(conn, STATIC_ROUTES[path], keep_alive, head_only)
        if path == '/status.json':
            body = json.dumps({'app': 'openlp-receiver', 'name': self.name, 'port': self.port,
                               'clients': self.client_count, 'state': self.get_state()})
            return self._send_simple(conn, 200, body, 'application/json', keep_alive, head_only)
        if path.startswith('/media/'):
            parts = path.split('/')
            # ['', 'media', token, name...]
            token = unquote(parts[2]) if len(parts) > 2 else ''
            file_path = self.media_path(token)
            if file_path and os.path.isfile(file_path):
                return self._serve_file(conn, file_path, headers, keep_alive, head_only, rate)
        if path.startswith('/asset/'):
            asset_id = path[len('/asset/'):].split('.')[0]
            asset = self.asset(asset_id)
            if asset:
                return self._serve_bytes(conn, asset[0], asset[1], headers, keep_alive, head_only, rate)
        return self._send_simple(conn, 404, keep_alive=keep_alive, head_only=head_only)

    def _serve_static(self, conn, name, keep_alive, head_only):
        file_path = os.path.join(self.static_dir, name)
        try:
            with open(file_path, 'rb') as handle:
                body = handle.read()
        except OSError:
            return self._send_simple(conn, 404, keep_alive=keep_alive, head_only=head_only)
        return self._send_simple(conn, 200, body, content_type_for(name), keep_alive, head_only)

    @staticmethod
    def _send_paced(conn, read, length, rate):
        """Send ``length`` bytes produced by ``read(n)``; at most ``rate`` bytes/s when rate > 0."""
        started = time.monotonic()
        sent = 0
        while sent < length:
            data = read(min(CHUNK, length - sent))
            if not data:
                break
            conn.sendall(data)
            sent += len(data)
            if rate:
                ahead = sent / float(rate) - (time.monotonic() - started)
                if ahead > 0:
                    time.sleep(ahead)

    def _serve_bytes(self, conn, data, content_type, headers, keep_alive, head_only, rate=0):
        """Serve an in-memory asset (immutable: its URL changes when the content changes)."""
        size = len(data)
        rng = parse_range(headers.get('range'), size)
        base = {'Content-Type': content_type, 'Accept-Ranges': 'bytes',
                'Cache-Control': 'public, max-age=31536000, immutable'}
        if rng is False:
            base.update({'Content-Range': 'bytes */{}'.format(size), 'Content-Length': '0'})
            self._send_head(conn, 416, base, keep_alive)
            return keep_alive
        start, end, status = (0, size - 1, 200) if rng is None else (rng[0], rng[1], 206)
        if status == 206:
            base['Content-Range'] = 'bytes {}-{}/{}'.format(start, end, size)
        base['Content-Length'] = str(end - start + 1)
        self._send_head(conn, status, base, keep_alive)
        if not head_only:
            view = memoryview(data)[start:end + 1]
            position = [0]

            def read(count):
                chunk = view[position[0]:position[0] + count]
                position[0] += len(chunk)
                return bytes(chunk)
            self._send_paced(conn, read, end - start + 1, rate)
        return keep_alive

    def _serve_file(self, conn, file_path, headers, keep_alive, head_only, rate=0):
        size = os.path.getsize(file_path)
        rng = parse_range(headers.get('range'), size)
        base = {'Content-Type': content_type_for(file_path), 'Accept-Ranges': 'bytes'}
        if rng is False:
            base.update({'Content-Range': 'bytes */{}'.format(size), 'Content-Length': '0'})
            self._send_head(conn, 416, base, keep_alive)
            return keep_alive
        if rng is None:
            start, end, status = 0, size - 1, 200
        else:
            start, end = rng
            status = 206
            base['Content-Range'] = 'bytes {}-{}/{}'.format(start, end, size)
        length = max(0, end - start + 1)
        base['Content-Length'] = str(length)
        self._send_head(conn, status, base, keep_alive)
        if head_only or length == 0:
            return keep_alive
        with open(file_path, 'rb') as handle:
            handle.seek(start)
            self._send_paced(conn, handle.read, length, rate)
        return keep_alive

    # ------------------------------------------------------------------ WebSocket
    def _handle_websocket(self, conn, address, headers):
        key = headers.get('sec-websocket-key')
        if not key:
            self._send_simple(conn, 400, keep_alive=False)
            return
        self._send_head(conn, 101, {'Upgrade': 'websocket', 'Connection': 'Upgrade',
                                    'Sec-WebSocket-Accept': ws_accept_key(key)}, keep_alive=True)
        conn.settimeout(None)
        client = WSClient(self, conn, address, headers.get('user-agent', ''))
        with self._lock:
            self._clients.append(client)
            count = len(self._clients)
            last_frame = self._last_frame
        log.info('Receiver client %s connected (%d connected) %s', address, count, client.user_agent)
        client.start()
        client.send_json({'type': 'hello', 'app': 'openlp-receiver', 'name': self.name, 'version': 1,
                          'protocol': PROTOCOL_VERSION,
                          'server_time': now_ms()})
        manifest = self.get_manifest()
        if manifest:
            client.send_json({'type': 'manifest', 'manifest': manifest}, key='manifest')
        client.send_json(self._state_message(client), key='state')
        if last_frame and not client.cached_mode:
            message, data = last_frame
            client.enqueue([ws_frame(json.dumps(message)), ws_frame(data, 0x2)], key='frame')
        sync = self._sync_message()
        if sync:
            client.send_json(sync, key='sync')
        self._notify_clients(count)
        fragments = []
        try:
            while client.alive:
                fin, opcode, payload = read_ws_frame(conn)
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    client.enqueue([ws_frame(payload, 0xA)])
                    continue
                if opcode == 0xA:
                    continue
                if opcode in (0x1, 0x2):
                    fragments = [payload]
                    first_opcode = opcode
                elif opcode == 0x0:
                    fragments.append(payload)
                else:
                    continue
                if not fin:
                    continue
                data = b''.join(fragments)
                fragments = []
                if first_opcode == 0x1:
                    self._on_message(client, data)
        except (OSError, ConnectionError):
            pass
        finally:
            client.close()

    def _on_message(self, client, data):
        received = now_ms()
        try:
            message = json.loads(data.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return
        if not isinstance(message, dict):
            return
        kind = message.get('type')
        if kind == 'ping':
            client.send_json({'type': 'pong', 'client_time': message.get('t'), 'server_time': received,
                              'server_send': now_ms()})
        elif kind == 'hello':
            client.user_agent = str(message.get('ua', client.user_agent))[:200]
            client.name = str(message.get('name', ''))[:60]
            client.receiver_id = str(message.get('id') or '')[:64]
            client.role = str(message.get('role') or 'display')[:20]
            try:
                client.protocol = int(message.get('protocol') or 1)
            except (TypeError, ValueError):
                client.protocol = 1
            capabilities = message.get('capabilities')
            client.capabilities = capabilities if isinstance(capabilities, dict) else {}
            try:
                client.width = max(0, min(int(message.get('width') or 0), 16384))
                client.height = max(0, min(int(message.get('height') or 0), 16384))
            except (TypeError, ValueError):
                client.width = client.height = 0
            self._notify_clients(self.client_count)
        elif kind == 'cache':
            # The TV reports which service items it has completely cached.
            ready = message.get('ready')
            client.ready = set(str(i) for i in ready) if isinstance(ready, list) else set()
            progress = message.get('progress')
            client.progress = progress if isinstance(progress, dict) else {}
            with self._lock:
                cached = self._state.get('cached')
            now_ready = bool(cached and cached.get('id') in client.ready)
            if now_ready != client.cached_mode:
                self._send_state(client)      # switch this TV to (or away from) its cache right away
            self._notify_clients(self.client_count)
