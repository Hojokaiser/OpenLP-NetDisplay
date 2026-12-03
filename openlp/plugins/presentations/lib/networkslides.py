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
The :mod:`~openlp.plugins.presentations.lib.networkslides` module shows presentations on network displays.

A presentation application (PowerPoint, Impress) shows its slide show on a physical screen. When the display is a TV
on the network there is no such screen (and the slide show would cover the operator's own screen), so the slides are
exported as pictures at the size of the network display and the TVs step through those pictures.
"""
import logging
from pathlib import Path

from openlp.core.display.screens import ScreenList

log = logging.getLogger(__name__)

NETWORK_SLIDES_FOLDER = 'network'

# Exported slide pictures by the presentation's SHA-256 (see ServiceItem.sha256_file_hash)
_exported = {}


def is_network_display():
    """
    Is the display a TV on the network?

    :rtype: bool
    """
    current = ScreenList().current
    return bool(current is not None and current.is_network)


def network_display_size():
    """
    The size the slides are exported at: the size of the network display

    :return: (width, height)
    """
    current = ScreenList().current
    if current is not None and current.display_geometry.width() > 0:
        return current.display_geometry.width(), current.display_geometry.height()
    return 1920, 1080


def _existing_images(folder, count):
    """
    The slide pictures already exported to ``folder``, if there is one for every slide
    """
    paths = [folder / 'slide{number:d}.png'.format(number=number) for number in range(1, count + 1)]
    if count > 0 and all(path.is_file() for path in paths):
        return paths
    return None


def export_slides(document, file_hash=None):
    """
    Export the slides of a loaded presentation document as pictures for the network display.

    The document's own exporter is used when its controller has one (:meth:`PresentationDocument.export_slide_images`).
    Otherwise the slide thumbnails are used, which are smaller but still readable.

    :param document: A loaded :class:`~openlp.plugins.presentations.lib.presentationcontroller.PresentationDocument`
    :param str file_hash: The presentation's SHA-256, to find the pictures from the service manager
    :return: The pictures, one per slide, or an empty list
    :rtype: list[Path]
    """
    count = document.get_slide_count()
    width, height = network_display_size()
    folder = document.get_temp_folder() / NETWORK_SLIDES_FOLDER / '{width}x{height}'.format(width=width, height=height)
    paths = _existing_images(folder, count)
    if paths is None:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            paths = document.export_slide_images(folder, width, height)
        except Exception:
            log.exception('Could not export the slides of %s', document.file_path)
            paths = None
        paths = paths or _existing_images(folder, count)
    if not paths:
        paths = [document.get_thumbnail_path(number, True) for number in range(1, count + 1)]
        paths = paths if paths and all(paths) else []
    if file_hash:
        _exported[file_hash] = list(paths)
    return list(paths)


def exported_slide_images(service_item):
    """
    The pictures exported for a presentation service item, if it has been shown on a network display

    :param service_item: A presentation service item
    :rtype: list[Path]
    """
    paths = _exported.get(getattr(service_item, 'sha256_file_hash', None)) or []
    return [path for path in paths if Path(path).is_file()]
