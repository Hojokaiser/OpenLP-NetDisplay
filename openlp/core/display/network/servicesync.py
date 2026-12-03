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
The :mod:`~openlp.core.display.network.servicesync` module keeps the network displays supplied with the whole
service ahead of time.

Every couple of seconds it looks at OpenLP's service list and publishes a "manifest" to the TVs:

  text items (songs, Bibles, custom)  one pre-drawn words layer per slide + the theme's background
                                       (a pre-drawn picture, or the theme's video file to loop)
  image items                          the image files themselves
  media items                          the video/audio file (so the TV can preload it)
  presentation items on a network      the slide pictures exported for the network display
  display
  anything else                        'live': shown with live pictures

Each manifest entry has an id made of the service item's id plus a fingerprint of its content and
theme, so an edited song or a changed theme is automatically "not cached yet" on the TVs. TVs download
in service order and report which ids they have; the live watcher then only sends "show item X slide
Y" to those TVs.
"""
import hashlib
import json
import logging
import os

from PySide6 import QtCore

from openlp.core.common.enum import ImageThemeMode
from openlp.core.common.registry import Registry
from openlp.core.display.network.prerender import Prerenderer, slides_key, theme_key
from openlp.core.display.screens import ScreenList

log = logging.getLogger(__name__)

SCAN_MS = 1500


def _get(obj, *names, default=None):
    """
    Follow a chain of attributes, ``_get(a, 'b', 'c')`` is ``a.b.c`` or ``default``
    """
    for name in names:
        if obj is None:
            return default
        obj = getattr(obj, name, None)
    return default if obj is None else obj


def display_size():
    """
    The size of the live display (what the words layers are drawn for)
    """
    current = ScreenList().current
    if current is not None and current.display_geometry.width() > 0:
        return QtCore.QSize(current.display_geometry.width(), current.display_geometry.height())
    return QtCore.QSize(1920, 1080)


class ServiceSync(QtCore.QObject):
    """Builds the manifest and drives the pre-renderer. Lives on the Qt thread."""

    def __init__(self, server, parent=None):
        super().__init__(parent)
        self.server = server
        self._rendered = {}      # entry id -> {'slides': [url|None,...], 'done': bool}
        self._backgrounds = {}   # theme key -> url of the pre-drawn background picture
        self._jobs = set()       # entry ids queued or rendering
        self._cacheable = {}     # service item id -> entry id, for items TVs can show from cache
        self._last_signature = None
        self.renderer = Prerenderer(display_size, self._on_words, self._on_background, self._on_done, self)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(SCAN_MS)
        self._timer.timeout.connect(self.scan)

    def start(self):
        self._timer.start()
        QtCore.QTimer.singleShot(500, self.scan)

    def stop(self):
        self._timer.stop()
        self.renderer.close()

    # ------------------------------------------------------------------ lookups for the live watcher
    def entry_for(self, service_item):
        """
        The manifest entry id for a (live) service item if TVs can show it from their cache (a fully
        pre-drawn text item, or an image item), else None.
        """
        uid = str(_get(service_item, 'unique_identifier', default=''))
        return self._cacheable.get(uid)

    # ------------------------------------------------------------------ scanning
    @staticmethod
    def _service_items():
        if not Registry().has('service_manager'):
            return []
        return [entry['service_item'] for entry in Registry().get('service_manager').service_items]

    def scan(self):
        try:
            self._scan()
        except Exception:
            log.exception('Network display service sync failed')

    def _scan(self):
        size = display_size()
        items = []
        cacheable = {}
        for item in self._service_items():
            entry = self._describe(item, size)
            if entry is None:
                continue
            if entry['kind'] == 'images' or (entry['kind'] == 'text' and entry.get('slides')):
                cacheable[entry['uid']] = entry['id']
            items.append(entry)
        self._cacheable = cacheable
        manifest = {'size': [size.width(), size.height()], 'items': items}
        signature = hashlib.sha1(json.dumps(manifest, sort_keys=True).encode('utf-8')).hexdigest()
        if signature == self._last_signature:
            return
        self._last_signature = signature
        manifest['version'] = signature[:12]
        self.server.set_manifest(manifest)
        self._forget_unused(items)

    def _describe(self, item, size):
        uid = str(_get(item, 'unique_identifier', default=''))
        if not uid:
            return None
        title = str(_get(item, 'title', default=''))
        try:
            if item.is_text():
                return self._describe_text(item, uid, title, size)
            if item.is_image():
                return self._describe_images(item, uid, title)
            if item.is_media():
                return self._describe_media(item, uid, title)
            if item.is_command():
                return self._describe_presentation(item, uid, title)
        except Exception:
            log.exception('Could not describe service item %s for the network displays', title)
        return {'uid': uid, 'id': uid, 'kind': 'live', 'title': title}

    def _describe_text(self, item, uid, title, size):
        theme = item.get_theme_data()
        slides = item.rendered_slides
        t_key = theme_key(theme, size)
        entry_id = '{}:{}'.format(uid, hashlib.sha1((slides_key(slides) + t_key).encode()).hexdigest()[:12])
        rendered = self._rendered.get(entry_id)
        if rendered is None and entry_id not in self._jobs:
            self._rendered[entry_id] = rendered = {'slides': [None] * len(slides), 'done': False,
                                                   'theme': t_key}
            self._jobs.add(entry_id)
            self.renderer.add_job(entry_id, slides, theme)
        entry = {'uid': uid, 'id': entry_id, 'kind': 'text', 'title': title,
                 'background': self._background_for(theme, t_key)}
        if rendered and rendered['done'] and entry['background'] is not None:
            entry['slides'] = list(rendered['slides'])
        else:
            entry['pending'] = True
        return entry

    def _background_for(self, theme, t_key):
        """{'kind': 'image'|'video'|'none', 'url'?, 'color'?} or None while it is being drawn."""
        background_type = _get(theme, 'background_type', default='solid')
        color = _get(theme, 'background_border_color', default='#000000')
        if background_type in ('video', 'stream'):
            path = _get(theme, 'background_filename')
            if background_type == 'video' and path and os.path.isfile(str(path)):
                return {'kind': 'video', 'url': self.server.register_media(path), 'color': color}
            return {'kind': 'none', 'color': color}
        if background_type == 'transparent':
            return {'kind': 'none', 'color': '#000000'}
        url = self._backgrounds.get(t_key)
        return {'kind': 'image', 'url': url} if url else None

    def _describe_images(self, item, uid, title):
        """
        Image items are cached as the image files, shown on black. Images shown with a theme (the "custom theme" image
        setting, or a presentation item with its own theme) are sent as live pictures instead.
        """
        if Registry().get('settings').value('images/background mode') == ImageThemeMode.CustomTheme:
            return {'uid': uid, 'id': uid, 'kind': 'live', 'title': title}
        urls = []
        for slide in _get(item, 'slides', default=[]) or []:
            path = slide.get('path') if isinstance(slide, dict) else None
            if not path or not os.path.isfile(str(path)):
                return {'uid': uid, 'id': uid, 'kind': 'live', 'title': title}
            urls.append(self.server.register_media(path))
        color = '#000000'
        entry_id = '{}:{}'.format(uid, hashlib.sha1('|'.join(urls + [color]).encode()).hexdigest()[:12])
        return {'uid': uid, 'id': entry_id, 'kind': 'images', 'title': title, 'images': urls, 'color': color}

    def _describe_presentation(self, item, uid, title):
        """
        Presentations that were exported as slide pictures for the network display are cached like image items
        """
        from openlp.plugins.presentations.lib.networkslides import exported_slide_images
        paths = exported_slide_images(item)
        if not paths:
            return {'uid': uid, 'id': uid, 'kind': 'live', 'title': title}
        urls = [self.server.register_media(path) for path in paths]
        entry_id = '{}:{}'.format(uid, hashlib.sha1('|'.join(urls).encode()).hexdigest()[:12])
        return {'uid': uid, 'id': entry_id, 'kind': 'images', 'title': title, 'images': urls, 'color': '#000000'}

    def _describe_media(self, item, uid, title):
        path = None
        try:
            path = item.get_frame_path()
        except Exception:
            pass
        if not path or not os.path.isfile(str(path)):
            return {'uid': uid, 'id': uid, 'kind': 'live', 'title': title}
        url = self.server.register_media(path)
        return {'uid': uid, 'id': '{}:{}'.format(uid, url.split('/')[2]), 'kind': 'media', 'title': title,
                'url': url}

    def _forget_unused(self, items):
        keep = set(entry['id'] for entry in items)
        for entry_id in [e for e in self._rendered if e not in keep]:
            del self._rendered[entry_id]
            self.renderer.cancel(entry_id)
            self._jobs.discard(entry_id)
        urls = []
        for entry in items:
            urls.extend(entry.get('slides') or [])
            background = entry.get('background') or {}
            urls.append(background.get('url'))
        urls.extend(self._backgrounds.values())
        self.server.drop_assets([u for u in urls if u and u.startswith('/asset/')])

    # ------------------------------------------------------------------ renderer callbacks
    def _on_words(self, entry_id, index, png):
        rendered = self._rendered.get(entry_id)
        if rendered is not None and index < len(rendered['slides']):
            rendered['slides'][index] = self.server.add_asset(png, 'image/png')

    def _on_background(self, key, png):
        self._backgrounds[key] = self.server.add_asset(png, 'image/png')

    def _on_done(self, entry_id):
        self._jobs.discard(entry_id)
        rendered = self._rendered.get(entry_id)
        if rendered is not None:
            rendered['done'] = all(rendered['slides'])
            if not rendered['done']:
                log.warning('Some slides of %s could not be drawn for the network displays', entry_id)
        self._last_signature = None     # publish the update at once
        self.scan()
