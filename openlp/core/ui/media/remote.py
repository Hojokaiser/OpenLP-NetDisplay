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
The :mod:`~openlp.core.ui.media` module contains various API endpoints
"""
import logging
from flask import abort, Blueprint, jsonify, request

from openlp.core.api import app
from openlp.core.api.lib import login_required
from openlp.core.common.registry import Registry

log = logging.getLogger(__name__)

v2_media = Blueprint('v2-media-controller', __name__)


@v2_media.route('/play', methods=['POST'])
@login_required
def media_play():
    log.debug('media_play')
    live = Registry().get('live_controller')
    if live.service_item.name != 'media':
        abort(400)
    status = live.mediacontroller_live_play.emit()
    log.debug(f'media_play return {status}')
    if status:
        return '', 202
    abort(400)


@v2_media.route('/pause', methods=['POST'])
@login_required
def media_pause():
    log.debug('media_pause')
    live = Registry().get('live_controller')
    if live.service_item.name != 'media':
        abort(400)
    status = live.mediacontroller_live_pause.emit()
    log.debug(f'media_pause return {status}')
    if status:
        return '', 202
    abort(400)


@v2_media.route('/stop', methods=['POST'])
@login_required
def media_stop():
    log.debug('media_stop')
    live = Registry().get('live_controller')
    if live.service_item.name != 'media':
        abort(400)
    status = live.mediacontroller_live_stop.emit()
    log.debug(f'media_stop return {status}')
    if status:
        return '', 202
    abort(400)


@v2_media.route('/seek', methods=['POST'])
@login_required
def media_seek():
    """
    Move the live media to a position: ``{"position": milliseconds}``
    """
    log.debug('media_seek')
    live = Registry().get('live_controller')
    data = request.json or {}
    if live.service_item is None or live.service_item.name != 'media':
        abort(400)
    try:
        position = int(data.get('position'))
    except (TypeError, ValueError):
        abort(400)
    live.mediacontroller_live_seek.emit(max(0, position))
    return '', 202


@v2_media.route('/status')
def media_status():
    """
    The state of the live media: position and length in milliseconds, and whether it plays
    """
    live = Registry().get('live_controller')
    play_item = live.media_play_item
    player = getattr(getattr(live, 'media_player', None), 'media_player', None)
    is_media = live.service_item is not None and live.service_item.name == 'media'
    return jsonify({'is_media': is_media,
                    'position': int(player.position()) if is_media and player is not None else 0,
                    'length': int(play_item.length or 0) if is_media else 0,
                    'playing': bool(is_media and player is not None and player.isPlaying())})


def register_views():
    app.register_blueprint(v2_media, url_prefix='/api/v2/media/')
