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
The :mod:`~openlp.core.display.network.manager` module finds displays on the network and streams the live output
to them.

The manager starts before the first time wizard, so the wizard can offer the TVs it finds. It runs the
:class:`~openlp.core.display.network.server.NetworkDisplayServer`, turns receivers it hears about (UDP announcements)
or that connect (WebSocket hello) into :class:`~openlp.core.display.screens.NetworkScreen` objects in the
:class:`~openlp.core.display.screens.ScreenList`, and, once the main window is up, starts the live watcher and the
service cache when a network screen is the display (or when the live display is mirrored to the TVs).
"""
import logging
import socket
import time
import uuid

from PySide6 import QtCore

from openlp.core.common import get_network_interfaces
from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList

log = logging.getLogger(__name__)

# A receiver that only announces itself over UDP (and is not connected) is forgotten after this many seconds
ANNOUNCEMENT_TIMEOUT = 10.0
EXPIRY_INTERVAL_MS = 2000


def send_wake_on_lan(mac):
    """
    Send a Wake-on-LAN "magic packet" to switch on a device that supports it

    :param str mac: The device's network (MAC) address, e.g. 'a4:5e:60:12:34:56'
    :return: True if the packet was sent
    """
    digits = ''.join(character for character in str(mac) if character in '0123456789abcdefABCDEF')
    if len(digits) != 12:
        return False
    packet = bytes.fromhex('ff' * 6 + digits * 16)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, ('255.255.255.255', 9))
        return True
    except OSError:
        log.exception('Could not send Wake-on-LAN to %s', mac)
        return False
    finally:
        sock.close()


def receiver_key(receiver_id, address):
    """
    The id of a receiver. Receivers without an id of their own (old versions of the receiver page) get one from their
    address.

    :param str receiver_id: The id the receiver sent, may be empty
    :param str address: The receiver's IP address
    :rtype: str
    """
    return receiver_id or 'ip-{address}'.format(address=address)


class NetworkDisplayManager(QtCore.QObject):
    """
    Finds network displays and streams the live output to them. There is one instance, registered in the Registry as
    ``network_display_manager``.
    """
    receivers_changed = QtCore.Signal()
    _announced = QtCore.Signal(str, dict)
    _clients_changed = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = None
        self.watcher = None
        self.service_sync = None
        self.error = None
        self._announcements = {}            # receiver id -> {'name', 'width', 'height', 'address', 'seen'}
        self._known_online = set()
        self._announced.connect(self._on_announcement, QtCore.Qt.ConnectionType.QueuedConnection)
        self._clients_changed.connect(self.refresh, QtCore.Qt.ConnectionType.QueuedConnection)
        self._expiry_timer = QtCore.QTimer(self)
        self._expiry_timer.setInterval(EXPIRY_INTERVAL_MS)
        self._expiry_timer.timeout.connect(self.refresh)
        Registry().register('network_display_manager', self)
        Registry().register_function('bootstrap_post_set_up', self.bootstrap_post_set_up)
        Registry().register_function('config_screen_changed', self.update_streaming)

    @staticmethod
    def get_instance():
        """
        The manager, created on first use

        :rtype: NetworkDisplayManager
        """
        if Registry().has('network_display_manager'):
            return Registry().get('network_display_manager')
        return NetworkDisplayManager()

    @property
    def settings(self):
        return Registry().get('settings')

    # ------------------------------------------------------------------ server
    def display_name(self):
        """
        The name OpenLP shows on the TVs and in its beacons
        """
        return self.settings.value('core/network display name') or socket.gethostname() or 'OpenLP'

    def server_id(self):
        """
        A stable id for this OpenLP installation, sent in the beacons
        """
        server_id = self.settings.value('core/network display server id')
        if not server_id:
            server_id = uuid.uuid4().hex[:16]
            self.settings.setValue('core/network display server id', server_id)
        return server_id

    def is_running(self):
        return self.server is not None

    def start(self):
        """
        Start the server, the beacon and the discovery, if network displays are enabled. Safe to call again.

        :return: True if the server runs
        """
        if self.server is not None:
            return True
        if not self.settings.value('core/network displays enabled'):
            return False
        from openlp.core.display.network.server import NetworkDisplayServer
        server = NetworkDisplayServer(port=self.settings.value('core/network display port'), name=self.display_name())
        server.server_id = self.server_id()
        server.on_announcement = lambda address, announcement: self._announced.emit(address, announcement)
        server.on_client_change = lambda count: self._clients_changed.emit()
        try:
            server.start()
        except OSError as error:
            self.error = translate('OpenLP.NetworkDisplays',
                                   'Network displays are not available: port {port} is in use ({error}).'
                                   ).format(port=server.port, error=error)
            log.error(self.error)
            return False
        self.error = None
        self.server = server
        self._expiry_timer.start()
        return True

    def stop(self):
        """
        Stop streaming and the server
        """
        self.stop_streaming()
        self._expiry_timer.stop()
        if self.server is not None:
            self.server.stop()
            self.server = None

    def restart(self):
        """
        Apply changed settings: start or stop the server and streaming
        """
        self.stop()
        self.start()
        self.update_streaming()
        self.receivers_changed.emit()
        Registry().execute('network_screens_changed')

    def urls(self):
        """
        The addresses a TV can open to show the live output

        :rtype: list[str]
        """
        if self.server is None:
            return []
        urls = []
        try:
            interfaces = get_network_interfaces()
        except Exception:
            interfaces = {}
        for interface in interfaces.values():
            address = interface.get('ip')
            if address:
                urls.append('http://{address}:{port}/'.format(address=address, port=self.server.port))
        if not urls:
            urls.append('http://localhost:{port}/'.format(port=self.server.port))
        return urls

    # ------------------------------------------------------------------ discovery
    def _on_announcement(self, address, announcement):
        key = receiver_key(announcement.get('id'), address)
        is_new = key not in self._announcements
        self._announcements[key] = dict(announcement, address=address, seen=time.monotonic())
        if is_new:
            self.refresh()

    def receivers(self):
        """
        Every receiver that is connected or announced itself recently.

        :return: a list of dicts with id, name, address, width, height and connected
        :rtype: list[dict]
        """
        receivers = {}
        now = time.monotonic()
        for key, announcement in list(self._announcements.items()):
            if now - announcement['seen'] > ANNOUNCEMENT_TIMEOUT:
                del self._announcements[key]
                continue
            receivers[key] = {'id': key, 'name': announcement.get('name', ''), 'address': announcement['address'],
                              'device': announcement.get('device', ''),
                              'width': announcement.get('width', 0), 'height': announcement.get('height', 0),
                              'connected': False}
        if self.server is not None:
            for client in self.server.clients():
                if client.role != 'display':
                    continue
                address = client.address[0] if client.address else ''
                key = receiver_key(client.receiver_id, address)
                previous = receivers.get(key, {})
                receivers[key] = {'id': key, 'name': client.name or previous.get('name', ''), 'address': address,
                                  'device': str(client.capabilities.get('device', '')),
                                  'width': client.width or previous.get('width', 0),
                                  'height': client.height or previous.get('height', 0), 'connected': True}
        return sorted(receivers.values(), key=lambda receiver: (receiver['name'].lower(), receiver['id']))

    def refresh(self):
        """
        Bring the network screens in the screen list up to date with the receivers on the network
        """
        screen_list = ScreenList()
        if not hasattr(screen_list, 'application'):
            return
        changed = False
        online = set()
        for receiver in self.receivers():
            online.add(receiver['id'])
            screen, screen_changed = screen_list.add_network_screen(receiver['id'], receiver['name'],
                                                                    receiver['width'], receiver['height'],
                                                                    receiver['address'])
            changed = changed or screen_changed
        for receiver_id in self._known_online - online:
            changed = screen_list.set_network_screen_offline(receiver_id) or changed
        self._known_online = online
        if changed:
            self.receivers_changed.emit()
            Registry().execute('network_screens_changed')

    def identify(self, screen):
        """
        Show the name of a network screen on its TV for a few seconds

        :param openlp.core.display.screens.NetworkScreen screen: The screen
        """
        if self.server is not None:
            self.server.identify(str(screen), screen.receiver_id if not screen.receiver_id.startswith('ip-') else None)

    def set_blank(self, screen, is_blank):
        """
        Black out one network display, or show the live output on it again

        :param openlp.core.display.screens.NetworkScreen screen: The screen
        :param bool is_blank: True for black
        """
        if self.server is not None:
            self.server.set_receiver_blank(screen.receiver_id, is_blank)
            self.receivers_changed.emit()

    def is_blank(self, screen):
        return self.server is not None and self.server.is_receiver_blank(screen.receiver_id)

    def set_power(self, screen, power):
        """
        Pause ('paused'), put in standby ('standby') or bring back ('on') one network display. Bringing one back also
        sends a Wake-on-LAN packet when its receiver told us its network (MAC) address.

        :param openlp.core.display.screens.NetworkScreen screen: The screen
        :param str power: 'on', 'paused' or 'standby'
        """
        if self.server is None:
            return
        self.server.set_receiver_power(screen.receiver_id, power)
        if power == 'on':
            for status in self.server.client_status():
                if (status.get('id') or 'ip-' + status.get('address', '')) == screen.receiver_id and status.get('mac'):
                    send_wake_on_lan(status['mac'])
        self.receivers_changed.emit()

    def power(self, screen):
        return self.server.receiver_power(screen.receiver_id) if self.server is not None else 'on'

    # ------------------------------------------------------------------ streaming
    def is_streaming_wanted(self):
        """
        Stream when the display is a network screen, or when the live display is to be mirrored to the TVs.
        """
        current = ScreenList().current
        return self.server is not None and current is not None and \
            (current.is_network or bool(self.settings.value('core/network display mirror')))

    def bootstrap_post_set_up(self):
        """
        The main window, the live controller and the plugins exist: start streaming if it is wanted
        """
        self.start()
        self.update_streaming()

    def update_streaming(self):
        """
        Start or stop the live watcher and the service cache to match the screen settings
        """
        if not Registry().has('live_controller'):
            return
        if self.is_streaming_wanted():
            self.start_streaming()
        else:
            self.stop_streaming()

    def start_streaming(self):
        if self.watcher is not None:
            return
        from openlp.core.display.network.watcher import LiveWatcher
        from openlp.core.display.network.servicesync import ServiceSync
        if self.settings.value('core/network display caching'):
            self.service_sync = ServiceSync(self.server, self)
            self.service_sync.start()
        self.watcher = LiveWatcher(self.server, self.settings.value('core/network display jpeg quality'), self,
                                   sync=self.service_sync)
        self.watcher.start()
        log.info('Streaming the live display to network displays')

    def stop_streaming(self):
        if self.watcher is not None:
            self.watcher.stop()
            self.watcher = None
        if self.service_sync is not None:
            self.service_sync.stop()
            self.service_sync = None
        if self.server is not None:
            self.server.set_state('black')
