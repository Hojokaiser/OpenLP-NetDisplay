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
The :mod:`screen` module provides management functionality for a machines'
displays.
"""
import logging
import copy
from functools import cmp_to_key

from PySide6 import QtCore, QtWidgets

from openlp.core.common import Singleton
from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry

log = logging.getLogger(__name__)


class Screen(object):
    """
    A Python representation of a screen
    """
    # Physical screens are connected to this computer. See NetworkScreen for displays on the network.
    is_network = False

    def __init__(self, number=None, geometry=None, custom_geometry=None, is_primary=False, is_display=False,
                 device_pixel_ratio=1.0, raw_screen=None):
        """
        Set up the screen object

        :param int number: The Qt number of this screen
        :param QRect geometry: The geometry of this screen as a QRect object
            In this geometry the top and left values are the coordinates of the extended desktop scheme
            for example, where the left value increases as a mouse moves right from one screen to the next
        :param QRect custom_geometry: The custom geometry of this screen as a QRect object
            The custom geometry left and top values are relative to that particular screen,
            so left = 0, top = 0 refers to the top left of that screen.
        :param bool is_primary: Whether or not this screen is the primary screen
        :param bool is_display: Whether or not this screen should be used to display lyrics
        :param float device_pixel_ratio: Device pixel ratio of screen
        :param raw_screen: Raw screen (Qt/QScreen) object
        """
        self.number = int(number)
        self.geometry = geometry
        self.custom_geometry = custom_geometry
        self.is_primary = is_primary
        self.is_display = is_display
        self.device_pixel_ratio = device_pixel_ratio
        self.raw_screen = raw_screen

    def __str__(self):
        """
        Return a string for displaying this screen

        :return str: A nicely formatted string
        """
        name = '{screen} {number:d}'.format(screen=translate('OpenLP.ScreenList', 'Screen'), number=self.number + 1)
        if self.is_primary:
            name = '{name} ({primary})'.format(name=name, primary=translate('OpenLP.ScreenList', 'primary'))
        return name

    def __repr__(self):
        """
        Return a string representation of the object
        """
        return '<{screen}>'.format(screen=self)

    @property
    def display_geometry(self):
        """
        Returns the geometry to use when displaying. This property decides between the native and custom geometries
        """
        # If custom geometry is used, convert to absolute position
        if self.custom_geometry:
            adjusted_custom_geometry = copy.deepcopy(self.custom_geometry)
            adjusted_custom_geometry.moveTo(self.geometry.x() + adjusted_custom_geometry.x(),
                                            self.geometry.y() + adjusted_custom_geometry.y())
            return adjusted_custom_geometry
        else:
            return self.geometry

    @classmethod
    def from_dict(cls, screen_dict):
        """
        Create a screen object from a dictionary

        :param dict screen_dict: The dictionary from which to make the Screen object
        :return: A Screen object with the values from screen_dict
        :rtype: openlp.core.display.screens.Screen
        """
        screen_dict['geometry'] = QtCore.QRect(screen_dict['geometry']['x'], screen_dict['geometry']['y'],
                                               screen_dict['geometry']['width'], screen_dict['geometry']['height'])
        if 'custom_geometry' in screen_dict:
            screen_dict['custom_geometry'] = QtCore.QRect(screen_dict['custom_geometry']['x'],
                                                          screen_dict['custom_geometry']['y'],
                                                          screen_dict['custom_geometry']['width'],
                                                          screen_dict['custom_geometry']['height'])
        return cls(**screen_dict)

    def to_dict(self):
        """
        Convert a screen object to a dictionary

        :return: A dictionary of this screen
        :rtype: dict
        """
        screen_dict = {
            'number': self.number,
            'geometry': {
                'x': self.geometry.x(),
                'y': self.geometry.y(),
                'width': self.geometry.width(),
                'height': self.geometry.height()
            },
            'is_primary': self.is_primary,
            'is_display': self.is_display
        }
        if self.custom_geometry is not None:
            screen_dict['custom_geometry'] = {
                'x': self.custom_geometry.x(),
                'y': self.custom_geometry.y(),
                'width': self.custom_geometry.width(),
                'height': self.custom_geometry.height()
            }
        return screen_dict

    def update(self, screen_dict):
        """
        Update this instance from a dictionary

        :param dict screen_dict: The dictionary which we want to apply to the screen
        """
        self.is_display = screen_dict.get('is_display', self.is_display)
        self.is_primary = screen_dict.get('is_primary', self.is_primary)
        if 'geometry' in screen_dict:
            try:
                self.geometry = QtCore.QRect(screen_dict['geometry']['x'], screen_dict['geometry']['y'],
                                             screen_dict['geometry']['width'], screen_dict['geometry']['height'])
            except KeyError:
                # Preserve the current values as this has come from the settings update which does not have
                # the geometry information
                pass
        if 'custom_geometry' in screen_dict:
            self.custom_geometry = QtCore.QRect(screen_dict['custom_geometry']['x'],
                                                screen_dict['custom_geometry']['y'],
                                                screen_dict['custom_geometry']['width'],
                                                screen_dict['custom_geometry']['height'])

    def on_geometry_changed(self, geometry, device_pixel_ratio):
        """
        Callback function for when the screens geometry changes
        """
        self.geometry = geometry
        # Device pixel ratio is implicity changed due to geometry change
        self.device_pixel_ratio = device_pixel_ratio
        ConfigScreenChangedEmitter().emit()

    def try_grab_screen_part(self, x, y, width, height):
        """
        Tries to grab a screenshot using the underlying display object
        """
        try:
            if self.raw_screen:
                # windowId = 0 means to grab entire screen. See: https://doc.qt.io/qt-6/qscreen.html#grabWindow
                return self.raw_screen.grabWindow(0, x, y, width, height)
            else:
                return None
        except BaseException as e:
            log.exception(e)
            return None


class NetworkScreen(Screen):
    """
    A display on the local network (a TV running the OpenLP receiver web page or app).

    A network screen has no position on the desktop. OpenLP renders its live display off-screen at the size of the
    network screen and streams it to the receivers, so nothing is ever drawn over this computer's own screens.
    """
    is_network = True

    def __init__(self, number=None, receiver_id='', name='', width=1920, height=1080, custom_geometry=None,
                 is_display=False, address='', is_online=False):
        """
        Set up the network screen

        :param int number: The number of this screen in the screen list (after the physical screens)
        :param str receiver_id: The id the receiver announced; stays the same across restarts of the receiver
        :param str name: The name the receiver announced (e.g. "Hall TV")
        :param int width: The width of the receiver's screen in pixels
        :param int height: The height of the receiver's screen in pixels
        :param QRect custom_geometry: Only width and height are used: a resolution chosen by the user
        :param bool is_display: Whether or not this screen should be used to display lyrics
        :param str address: The receiver's IP address, if known
        :param bool is_online: Whether the receiver has been seen on the network since OpenLP started
        """
        width = width if width and width > 0 else 1920
        height = height if height and height > 0 else 1080
        super().__init__(number or 0, QtCore.QRect(0, 0, width, height), custom_geometry=custom_geometry,
                         is_primary=False, is_display=is_display)
        self.receiver_id = receiver_id
        self.name = name
        self.address = address
        self.is_online = is_online

    def __str__(self):
        """
        Return a string for displaying this screen

        :return str: A nicely formatted string
        """
        name = self.name or translate('OpenLP.ScreenList', 'TV')
        return translate('OpenLP.ScreenList', '{name} (network)').format(name=name)

    @property
    def display_geometry(self):
        """
        A network screen is drawn off-screen at (0, 0), at its own size or at the size chosen by the user.
        """
        if self.custom_geometry:
            return QtCore.QRect(0, 0, self.custom_geometry.width(), self.custom_geometry.height())
        return QtCore.QRect(0, 0, self.geometry.width(), self.geometry.height())

    def to_dict(self):
        """
        Convert a network screen object to a dictionary

        :return: A dictionary of this screen
        :rtype: dict
        """
        screen_dict = super().to_dict()
        screen_dict['network'] = {'id': self.receiver_id, 'name': self.name}
        return screen_dict

    @classmethod
    def from_dict(cls, screen_dict):
        """
        Create a network screen object from a dictionary saved in the settings

        :param dict screen_dict: The dictionary from which to make the NetworkScreen object
        :rtype: openlp.core.display.screens.NetworkScreen
        """
        network = screen_dict.get('network') or {}
        geometry = screen_dict.get('geometry') or {}
        custom_geometry = None
        if screen_dict.get('custom_geometry'):
            custom = screen_dict['custom_geometry']
            custom_geometry = QtCore.QRect(0, 0, custom['width'], custom['height'])
        return cls(screen_dict.get('number', 0), receiver_id=network.get('id', ''), name=network.get('name', ''),
                   width=geometry.get('width', 1920), height=geometry.get('height', 1080),
                   custom_geometry=custom_geometry, is_display=screen_dict.get('is_display', False))

    def update(self, screen_dict):
        """
        Update this instance from a dictionary. The geometry of a network screen comes from the receiver, so only the
        display flag, the name and the chosen resolution are taken.

        :param dict screen_dict: The dictionary which we want to apply to the screen
        """
        self.is_display = screen_dict.get('is_display', self.is_display)
        if screen_dict.get('network', {}).get('name'):
            self.name = screen_dict['network']['name']
        if 'custom_geometry' in screen_dict:
            custom = screen_dict['custom_geometry']
            self.custom_geometry = QtCore.QRect(0, 0, custom['width'], custom['height']) if custom else None

    def try_grab_screen_part(self, x, y, width, height):
        """
        A network screen is not part of the desktop, so it can not be grabbed from the screen.
        """
        return None


class ScreenList(metaclass=Singleton):
    """
    Wrapper to handle the parameters of the display screen.

    To get access to the screen list call ``ScreenList()``.
    """
    log.info('Screen loaded')
    screens = []

    def __iter__(self):
        """
        Convert this object into an iterable, so that we can iterate over it instead of the inner list
        """
        for screen in self.screens:
            yield screen

    def __getitem__(self, key):
        """
        Make sure this object is indexable, e.g. screen_list[1] => Screen(number=1)
        """
        for screen in self:
            if screen.number == key:
                return screen
        else:
            raise IndexError('No screen with number {number} in list'.format(number=key))

    def __len__(self):
        """
        Make sure we can call "len" on this object
        """
        return len(self.screens)

    @property
    def physical_screens(self):
        """
        The screens connected to this computer
        """
        return [screen for screen in self.screens if not screen.is_network]

    @property
    def network_screens(self):
        """
        The displays on the network (see :class:`NetworkScreen`)
        """
        return [screen for screen in self.screens if screen.is_network]

    @property
    def physical_count(self):
        """
        The number of screens connected to this computer. Use this, not ``len()``, to decide whether there is a
        second monitor.
        """
        return len(self.physical_screens)

    @property
    def current(self) -> Screen:
        """
        Return the first "current" desktop

        NOTE: This is a HACK to ease the upgrade process
        """
        # Get the first display screen
        for screen in self.screens:
            if screen.is_display:
                return screen
        # If there's no display screen, get the first primary screen
        for screen in self.screens:
            if screen.is_primary:
                return screen
        # Otherwise just return the first screen
        if len(self.screens) > 0:
            return self.screens[0]
        else:
            return None

    @classmethod
    def create(cls, application):
        """
        Initialise the screen list.

        :param desktop:  A QApplication object.
        """
        screen_list = cls()
        screen_list.application = application
        screen_list.application.primaryScreenChanged.connect(screen_list.on_primary_screen_changed)
        screen_list.application.screenAdded.connect(screen_list.on_screen_added)
        screen_list.application.screenRemoved.connect(screen_list.on_screen_removed)
        screen_list.update_screens()
        cls.settings = Registry().get('settings')
        screen_list.load_screen_settings()
        return screen_list

    def find_new_display_screen(self):
        """
        If more than 1 physical screen, set first non-primary screen to display. Otherwise use a display on the network
        if there is one, and only then the available screen.
        """
        # Reset first, so we end up with just one display at most
        for screen in self:
            screen.is_display = False

        physical_screens = self.physical_screens
        if len(physical_screens) > 1:
            for screen in physical_screens:
                if not screen.is_primary:
                    screen.is_display = True
                    break
        elif self.network_screens:
            self.network_screens[0].is_display = True
        elif physical_screens:
            physical_screens[0].is_display = True

    def load_screen_settings(self):
        """
        Loads the screen size and the screen number from the settings.
        """
        screen_settings = self.settings.value('core/screens')
        if screen_settings:
            need_new_display_screen = False
            # Network displays that were saved are added first, also when they are switched off right now
            for screen_dict in screen_settings.values():
                network_id = (screen_dict.get('network') or {}).get('id')
                if network_id and self.get_network_screen(network_id) is None:
                    self._append_network_screen(NetworkScreen.from_dict(dict(screen_dict)))
            for screen_dict in screen_settings.values():
                # Compare geometry, primary of screen from settings with available screens
                screen_number = self.get_screen_number(screen_dict)
                if screen_number is not None:
                    # If match was found, we're all happy, update with custom geometry, display info, if available
                    self[screen_number].update(screen_dict)
                else:
                    # If no match, ignore this screen, also need to find new display screen if the discarded screen was
                    # marked as such.
                    if screen_dict['is_display']:
                        need_new_display_screen = True
            if need_new_display_screen:
                QtWidgets.QMessageBox.warning(None, translate('OpenLP.Screen',
                                                              'Screen settings and screen setup is not the same'),
                                              translate('OpenLP.Screen',
                                                        'There is a mismatch between screens and screen settings. '
                                                        'OpenLP will try to automatically select a display screen, but '
                                                        'you should consider updating the screen settings.'),
                                              QtWidgets.QMessageBox.StandardButton(
                                                  QtWidgets.QMessageBox.StandardButton.Ok))
                self.find_new_display_screen()
        else:
            # if no settings we need to set a display
            self.find_new_display_screen()

    def save_screen_settings(self):
        """
        Saves the screen size and screen settings
        """
        self.settings.setValue('core/screens', self.screen_settings_dict())

    def screen_settings_dict(self):
        """
        The screens as they are saved in the settings. Network displays are only saved when they are used as the
        display or have a chosen resolution, so that not every TV that was ever seen is remembered forever.

        :rtype: dict
        """
        return {screen.number: screen.to_dict() for screen in self.screens
                if not screen.is_network or screen.is_display or screen.custom_geometry is not None}

    def get_display_screen_list(self):
        """
        Returns a list with the screens. This should only be used to display available screens to the user::

            ['Screen 1 (primary)', 'Screen 2']
        """
        screen_list = []
        for screen in self.screens:
            if screen.is_network:
                screen_list.append(str(screen))
                continue
            screen_name = '{name} {number:d}'.format(name=translate('OpenLP.ScreenList', 'Screen'),
                                                     number=screen.number + 1)
            if screen.is_primary:
                screen_name = '{name} ({primary})'.format(name=screen_name,
                                                          primary=translate('OpenLP.ScreenList', 'primary'))
            screen_list.append(screen_name)
        return screen_list

    def get_number_for_window(self, window):
        """
        Return the screen number that the centre of the passed window is in.

        :param window: A QWidget we are finding the location of.
        """
        for screen in self.screens:
            if screen.geometry == window.geometry() or screen.display_geometry == window.geometry():
                return screen
        return None

    def set_display_screen(self, number, can_save=False):
        """
        Set screen number ``number`` to be the display screen.

        At the moment, this is forced to be only a single screen, but later when we support multiple monitors it
        will need to be updated.

        :param int number: The number of the screen
        :param bool can_save: If the screen settings should be saved, defaults to False.
        """
        for screen in self.screens:
            if screen.number == number:
                screen.is_display = True
            else:
                screen.is_display = False
        if can_save:
            self.save_screen_settings()

    def get_screen_number(self, screen_dict):
        """
        Tries to match a screen with the passed-in screen_dict attributes
        If a match is found then the number of the screen is returned.
        If not then None is returned.

        :param screen_dict: The dict describing the screen to match.
        """
        network_id = (screen_dict.get('network') or {}).get('id')
        if network_id:
            screen = self.get_network_screen(network_id)
            return screen.number if screen else None
        for screen in self.physical_screens:
            if screen.to_dict().get('geometry') == screen_dict.get('geometry') \
                    and screen.is_primary == screen_dict.get('is_primary'):
                return screen.number
        return None

    def get_network_screen(self, receiver_id):
        """
        Find the network screen of a receiver

        :param str receiver_id: The id the receiver announced
        :rtype: NetworkScreen | None
        """
        for screen in self.network_screens:
            if screen.receiver_id == receiver_id:
                return screen
        return None

    def _append_network_screen(self, screen):
        """
        Add a network screen after all other screens and give it the next number
        """
        screen.number = len(self.screens)
        self.screens.append(screen)
        return screen

    def _renumber(self):
        """
        Keep physical screens first, then network screens, numbered from 0
        """
        self.screens = self.physical_screens + self.network_screens
        for number, screen in enumerate(self.screens):
            screen.number = number

    def add_network_screen(self, receiver_id, name='', width=0, height=0, address=''):
        """
        Add a display found on the network, or update the one that is already known. This does not change which
        screen is the display, so the live display is never rebuilt because a TV was switched on.

        :param str receiver_id: The id the receiver announced
        :param str name: The receiver's name
        :param int width: The width of the receiver's screen in pixels, 0 if unknown
        :param int height: The height of the receiver's screen in pixels, 0 if unknown
        :param str address: The receiver's IP address
        :return: The network screen and whether anything a user can see changed
        :rtype: tuple[NetworkScreen, bool]
        """
        screen = self.get_network_screen(receiver_id)
        if screen is None and name:
            # A display that lost its id (a browser that cleared its storage, a reinstalled app) comes back with a new
            # one: when a saved display that is switched off has the same name and address, it is that display.
            for known in self.network_screens:
                if not known.is_online and known.name == name and (not known.address or known.address == address):
                    known.receiver_id = receiver_id
                    screen = known
                    if getattr(self, 'settings', None) is not None:
                        self.save_screen_settings()
                    break
        if screen is None:
            screen = self._append_network_screen(NetworkScreen(receiver_id=receiver_id, name=name, width=width,
                                                               height=height, address=address, is_online=True))
            return screen, True
        changed = not screen.is_online or (name and name != screen.name) or (address and address != screen.address)
        screen.is_online = True
        if name:
            screen.name = name
        if address:
            screen.address = address
        if width > 0 and height > 0 and not screen.is_display and \
                (screen.geometry.width(), screen.geometry.height()) != (width, height):
            # The size of the live display only follows the TV while the TV is not the display; a running display
            # keeps its size until the user changes it in the settings.
            screen.geometry = QtCore.QRect(0, 0, width, height)
            changed = True
        return screen, bool(changed)

    def set_network_screen_offline(self, receiver_id):
        """
        Mark a network screen as offline. Screens that are not the display and are not saved are removed.

        :param str receiver_id: The id the receiver announced
        :return: True if anything changed
        """
        screen = self.get_network_screen(receiver_id)
        if screen is None:
            return False
        if screen.is_display or screen.custom_geometry is not None:
            changed = screen.is_online
            screen.is_online = False
            return changed
        self.screens.remove(screen)
        self._renumber()
        return True

    def update_screens(self):
        """
        Update the list of screens
        """

        def _screen_compare(this, other):
            """
            Compare screens. Can't use a key here because of the nested property and method to be called
            """
            if this.geometry().x() < other.geometry().x():
                return -1
            elif this.geometry().x() > other.geometry().x():
                return 1
            else:
                if this.geometry().y() < other.geometry().y():
                    return -1
                elif this.geometry().y() > other.geometry().y():
                    return 1
                else:
                    return 0

        network_screens = self.network_screens
        self.screens = []
        os_screens = self.application.screens()
        os_screens.sort(key=cmp_to_key(_screen_compare))
        for number, screen in enumerate(os_screens):
            device_pixel_ratio = screen.devicePixelRatio()
            self.screens.append(
                Screen(number, screen.geometry(), is_primary=self.application.primaryScreen() == screen,
                       device_pixel_ratio=device_pixel_ratio, raw_screen=screen))
            screen.geometryChanged.connect(lambda geometry: self.screens[-1]
                                           .on_geometry_changed(geometry, screen.devicePixelRatio()))
        for network_screen in network_screens:
            self._append_network_screen(network_screen)

    def on_screen_added(self, changed_screen):
        """
        Called when a screen has been added

        :param changed_screen: The screen which has been plugged.
        """
        number = self.physical_count

        # Ensure we have only one primary screen in the list.
        is_primary = self.application.primaryScreen() == changed_screen
        if is_primary:
            for screen in self.screens:
                screen.is_primary = False
        device_pixel_ratio = changed_screen.devicePixelRatio()
        new_screen = Screen(number, changed_screen.geometry(),
                            is_primary=self.application.primaryScreen() == changed_screen,
                            device_pixel_ratio=device_pixel_ratio, raw_screen=changed_screen)
        self.screens.insert(number, new_screen)
        self._renumber()
        self.find_new_display_screen()
        changed_screen.geometryChanged.connect(lambda geometry: new_screen
                                               .on_geometry_changed(geometry, changed_screen.devicePixelRatio()))
        ConfigScreenChangedEmitter().emit()

    def on_screen_removed(self, removed_screen):
        """
        Called when a screen has been removed.

        :param changed_screen: The screen which has been unplugged.
        """
        removed_screen_number = None

        # Prefer matching by underlying QScreen identity. Geometry can be stale/mutated during hotplug.
        for screen in self.physical_screens:
            if screen.raw_screen == removed_screen:
                removed_screen_number = screen.number
                break

        # Fall back to geometry for old state or tests where object identity may not be available.
        if removed_screen_number is None:
            removed_geometry = removed_screen.geometry()
            for screen in self.physical_screens:
                if removed_geometry == screen.geometry:
                    removed_screen_number = screen.number
                    break

        if removed_screen_number is None:
            log.warning('Could not match removed screen, refreshing screen list from application state.')
            self.update_screens()
            self.find_new_display_screen()
            ConfigScreenChangedEmitter().emit()
            return

        removed_screen_is_display = self.screens[removed_screen_number].is_display
        self.screens.pop(removed_screen_number)
        for number, screen in enumerate(self.screens):
            screen.number = number
        if removed_screen_is_display:
            self.find_new_display_screen()
        ConfigScreenChangedEmitter().emit()

    def on_primary_screen_changed(self):
        """
        The primary screen has changed, let's sort it out and then notify everyone
        """
        for screen in self.physical_screens:
            screen.is_primary = self.application.primaryScreen().geometry() == screen.geometry
        self.find_new_display_screen()
        ConfigScreenChangedEmitter().emit()


SCREEN_CHANGED_DEBOUNCE_TIMEOUT = 350


class ConfigScreenChangedEmitter(metaclass=Singleton):
    def __init__(self):
        self.timer = QtCore.QTimer(None)
        self.timer.setInterval(SCREEN_CHANGED_DEBOUNCE_TIMEOUT)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.__do_emit_config_screen_changed)

    def emit(self):
        self.timer.start()

    def __do_emit_config_screen_changed(self):
        Registry().execute('config_screen_changed')
