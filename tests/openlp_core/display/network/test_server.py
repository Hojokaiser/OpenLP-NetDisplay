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
Test the openlp.core.display.network.server module
"""
import json
import socket
import time
import urllib.request

import pytest
import websocket

from openlp.core.display.network.server import PROTOCOL_VERSION, NetworkDisplayServer, delivery_mode, \
    parse_announcement, parse_range


def wait_for(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


@pytest.fixture
def server():
    """A running server on a free port, without UDP"""
    server = NetworkDisplayServer(port=0, name='Test OpenLP', host='127.0.0.1', beacon=False)
    server.start()
    yield server
    server.stop()


def connect(server):
    """A WebSocket client; returns the connection and a function that reads the next JSON message"""
    connection = websocket.create_connection('ws://127.0.0.1:{port}/ws'.format(port=server.port), timeout=5)

    def receive(kind):
        while True:
            message = connection.recv()
            if isinstance(message, str):
                data = json.loads(message)
                if data.get('type') == kind:
                    return data
    return connection, receive


def test_parse_announcement_display():
    """
    Test that a receiver's announcement is understood, with its optional fields
    """
    # GIVEN: An announcement of a display
    data = json.dumps({'app': 'openlp-receiver', 'role': 'display', 'id': 'pi-1', 'name': 'Foyer',
                       'width': 1280, 'height': '720', 'device': 'kiosk'}).encode()

    # WHEN: It is parsed
    announcement = parse_announcement(data)

    # THEN: All fields are read
    assert announcement == {'id': 'pi-1', 'name': 'Foyer', 'width': 1280, 'height': 720, 'device': 'kiosk'}


@pytest.mark.parametrize('data', [
    b'{"app": "openlp-receiver", "name": "OpenLP", "port": 4318}',          # a beacon of OpenLP 3.1
    b'{"app": "openlp-receiver", "role": "server", "id": "x", "port": 4318}',  # a beacon of this OpenLP
    b'{"app": "openlp-receiver", "role": "display"}',                         # no id
    b'{"app": "something-else", "role": "display", "id": "x"}',
    b'not json', b'[1, 2]', b'\xff\xfe'])
def test_parse_announcement_ignored(data):
    """
    Test that beacons of OpenLP itself and anything else are not taken as displays
    """
    assert parse_announcement(data) is None


def test_parse_announcement_bad_size():
    """
    Test that a bad size is read as unknown
    """
    announcement = parse_announcement(b'{"app": "openlp-display", "id": "x", "width": "wide"}')
    assert announcement['width'] == 0 and announcement['height'] == 0


@pytest.mark.parametrize('mode, ready, capabilities, expected', [
    ('frame', True, {}, 'cached'),                                  # protocol 1 receiver with the item cached
    ('frame', False, {}, 'frame'),
    ('frame', True, {'modes': ['black', 'frame']}, 'frame'),        # a receiver that can not cache
    ('video', False, {}, 'video'),
    ('video', False, {'modes': ['black', 'frame']}, 'frame'),       # a receiver that can not play files
    ('video', False, {'modes': ['black']}, 'black'),
    ('black', True, {'modes': ['cached']}, 'black'),
    ('frame', True, 'nonsense', 'cached')])
def test_delivery_mode(mode, ready, capabilities, expected):
    """
    Test that every receiver gets the live output in a way it can show
    """
    assert delivery_mode(mode, ready, capabilities) == expected


def test_parse_range():
    """
    Test the HTTP range parser
    """
    assert parse_range('bytes=0-9', 100) == (0, 9)
    assert parse_range('bytes=-10', 100) == (90, 99)
    assert parse_range('bytes=200-', 100) is False
    assert parse_range(None, 100) is None


def test_protocol_1_hello(server):
    """
    Test that a receiver of the OpenLP 3.1 plugin (hello without id or capabilities) is served as before
    """
    # GIVEN: A protocol 1 receiver
    connection, receive = connect(server)
    hello = receive('hello')

    # WHEN: It says hello the old way
    connection.send(json.dumps({'type': 'hello', 'ua': 'Old TV', 'name': 'Lounge'}))

    # THEN: The server's hello has the fields of version 1, and the client is a display without capabilities
    assert hello['app'] == 'openlp-receiver' and hello['version'] == 1 and hello['protocol'] == PROTOCOL_VERSION
    assert wait_for(lambda: server.client_status() and server.client_status()[0]['name'] == 'Lounge')
    status = server.client_status()[0]
    assert status['protocol'] == 1
    assert status['role'] == 'display'
    assert status['capabilities'] == {}
    connection.close()


def test_protocol_2_hello_and_identify(server):
    """
    Test that a protocol 2 receiver's id, size and capabilities are kept, and that it can be identified
    """
    # GIVEN: A protocol 2 receiver
    changes = []
    server.on_client_change = changes.append
    connection, receive = connect(server)
    receive('hello')

    # WHEN: It says hello with its capabilities
    connection.send(json.dumps({'type': 'hello', 'protocol': 2, 'id': 'web-1', 'role': 'display', 'name': 'Hall',
                                'width': 3840, 'height': 2160,
                                'capabilities': {'device': 'browser', 'codecs': ['h264'], 'modes': ['frame']}}))
    assert wait_for(lambda: server.client_status() and server.client_status()[0]['id'] == 'web-1')

    # THEN: Everything is kept, the manager was told, and identify reaches it
    status = server.client_status()[0]
    assert (status['width'], status['height'], status['protocol']) == (3840, 2160, 2)
    assert status['capabilities']['codecs'] == ['h264']
    assert changes
    assert server.identify('Hall (network)', 'web-1') == 1
    assert receive('identify')['text'] == 'Hall (network)'
    assert server.identify('nobody', 'other') == 0
    connection.close()


def test_state_follows_capabilities(server):
    """
    Test that the state message is chosen per receiver
    """
    # GIVEN: A receiver that can only show pictures, and a video is live
    connection, receive = connect(server)
    receive('hello')
    connection.send(json.dumps({'type': 'hello', 'protocol': 2, 'id': 'p-1',
                                'capabilities': {'modes': ['black', 'frame']}}))
    assert wait_for(lambda: server.client_status() and server.client_status()[0]['id'] == 'p-1')

    # WHEN: The server plays a video
    server.set_state('video', video={'url': '/media/x/a.mp4', 'playing': True, 'position': 0, 'rate': 1.0})

    # THEN: This receiver is told to show pictures instead
    while True:
        state = receive('state')
        if state['video']:
            break
    assert state['mode'] == 'frame'
    connection.close()


def test_status_and_static_files(server):
    """
    Test that the receiver page and the status are served, and that other paths are not
    """
    base = 'http://127.0.0.1:{port}'.format(port=server.port)
    status = json.loads(urllib.request.urlopen(base + '/status.json').read())
    page = urllib.request.urlopen(base + '/').read().decode('utf-8')
    assert status['app'] == 'openlp-receiver' and status['name'] == 'Test OpenLP'
    assert 'receiver.js' in page
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(base + '/../server.py')


def test_beacon_payload_compatible():
    """
    Test that the beacon keeps the fields receivers of the OpenLP 3.1 plugin look for
    """
    server = NetworkDisplayServer(port=4318, name='Church')
    server.server_id = 'abc'
    payload = json.loads(server.beacon_payload())
    assert payload['app'] == 'openlp-receiver'
    assert payload['name'] == 'Church'
    assert payload['port'] == 4318
    assert payload['role'] == 'server'
    assert parse_announcement(server.beacon_payload()) is None


def test_udp_announcement_reaches_callback():
    """
    Test that an announcement sent over UDP reaches the callback
    """
    # GIVEN: A server with UDP on a free port (Windows reserves some port ranges for itself: then try another)
    received = []
    for _ in range(10):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
        probe.close()
        server = NetworkDisplayServer(port=port, name='Test', host='127.0.0.1', beacon=True)
        server.on_announcement = lambda address, announcement: received.append((address, announcement))
        try:
            server.start()
            break
        except PermissionError:
            continue
    try:
        # WHEN: A receiver announces itself
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for _ in range(30):
            sender.sendto(b'{"app": "openlp-receiver", "role": "display", "id": "tv-9", "name": "TV"}',
                          ('127.0.0.1', port))
            if wait_for(lambda: received, 0.3):
                break
        sender.close()
        # THEN: The callback got it
        assert received and received[0][1]['id'] == 'tv-9'
    finally:
        server.stop()


def test_blank_one_receiver(server):
    """
    Test that one receiver (the entrance) can be blanked while another (the church) keeps the live output
    """
    # GIVEN: Two receivers and live pictures
    church, church_receive = connect(server)
    entrance, entrance_receive = connect(server)
    church_receive('hello')
    entrance_receive('hello')
    church.send(json.dumps({'type': 'hello', 'protocol': 2, 'id': 'church'}))
    entrance.send(json.dumps({'type': 'hello', 'protocol': 2, 'id': 'entrance'}))
    assert wait_for(lambda: sorted(status['id'] for status in server.client_status()) == ['church', 'entrance'])
    server.set_state('frame')

    # WHEN: The entrance is blanked
    server.set_receiver_blank('entrance', True)

    # THEN: The entrance gets black, the church still gets pictures, and the status says so
    while True:
        state = entrance_receive('state')
        if state['mode'] == 'black':
            break
    assert server.is_receiver_blank('entrance') and not server.is_receiver_blank('church')
    blanks = {status['id']: status['blank'] for status in server.client_status()}
    assert blanks == {'church': False, 'entrance': True}
    server.set_state('frame', cached={'id': 'x', 'slide': 1})
    while True:
        state = church_receive('state')
        if state.get('cached'):
            break
    assert state['mode'] == 'frame'

    # WHEN: It is shown again
    server.set_receiver_blank('entrance', False)

    # THEN: It gets the live output again
    while True:
        state = entrance_receive('state')
        if state['mode'] != 'black':
            break
    assert state['mode'] == 'frame'
    church.close()
    entrance.close()


def test_pause_and_standby_one_receiver(server):
    """
    Test that a receiver can be paused or put in standby (mode black plus a power field) and brought back
    """
    # GIVEN: A receiver and live pictures
    connection, receive = connect(server)
    receive('hello')
    connection.send(json.dumps({'type': 'hello', 'protocol': 2, 'id': 'entrance'}))
    assert wait_for(lambda: server.client_status() and server.client_status()[0]['id'] == 'entrance')
    server.set_state('frame')

    for power in ('paused', 'standby'):
        # WHEN: It is paused or put in standby
        server.set_receiver_power('entrance', power)
        # THEN: It gets black with the power field, and no pictures
        while True:
            state = receive('state')
            if state.get('power') == power:
                break
        assert state['mode'] == 'black'
        assert server.receiver_power('entrance') == power
        assert server.client_status()[0]['power'] == power

    # WHEN: It is switched on again
    server.set_receiver_power('entrance', 'on')

    # THEN: It gets the live output again, without the power field
    while True:
        state = receive('state')
        if 'power' not in state:
            break
    assert state['mode'] == 'frame'
    assert server.receiver_power('entrance') == 'on'
    connection.close()
