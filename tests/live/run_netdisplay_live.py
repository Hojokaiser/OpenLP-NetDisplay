#!/usr/bin/env python3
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
Manual live check of network displays (not collected by pytest).

Runs the real OpenLP start-up with a portable data folder, steps the first time wizard to the Displays page, waits
until a network display (for example a browser tab on http://localhost:4318/) has connected, saves a picture of the
page, picks the network display and finishes the wizard. OpenLP then keeps running so the live output can be checked.

Usage: python tests/live/run_netdisplay_live.py <portable folder> <output folder> [--one-screen] [--media <folder>]

--one-screen  pretend this computer has only its primary screen (like a laptop)
--media       a folder with live-test.png, live-test.mp4 and live-test.pdf: after start-up a custom slide, the image,
              the video and the PDF go live one after the other (see steps.log for the times)
"""
import json
import sys
import time
from pathlib import Path

from PySide6 import QtCore, QtWidgets

import openlp.core.app as app_module
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList
from openlp.core.ui.firsttimeform import FirstTimeForm
from openlp.core.ui.firsttimelanguageform import FirstTimeLanguageForm
from openlp.core.ui.firsttimewizard import FirstTimePage

PORTABLE = Path(sys.argv[1]).resolve()
OUTPUT = Path(sys.argv[2]).resolve()
OUTPUT.mkdir(parents=True, exist_ok=True)
ONE_SCREEN = '--one-screen' in sys.argv
MEDIA = Path(sys.argv[sys.argv.index('--media') + 1]).resolve() if '--media' in sys.argv else None
WAIT_SECONDS = 120
STEP_SECONDS = 15
STARTED = time.monotonic()


def log_step(text):
    with open(OUTPUT / 'steps.log', 'a', encoding='utf-8') as handle:
        handle.write('{time:8.1f} {text}\n'.format(time=time.monotonic() - STARTED, text=text))


def report(name, data):
    (OUTPUT / name).write_text(json.dumps(data, indent=2, default=str), encoding='utf-8')


def automated_wizard(self):
    self.set_defaults()
    self.show()
    self.next()
    self.next()
    assert self.currentId() == FirstTimePage.ScreenConfig, self.currentId()
    started = time.monotonic()
    while time.monotonic() - started < WAIT_SECONDS:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 100)
        if any(screen.is_online for screen in ScreenList().network_screens):
            break
        time.sleep(0.05)
    for _ in range(40):
        QtWidgets.QApplication.processEvents()
        time.sleep(0.05)
    self.grab().save(str(OUTPUT / 'wizard-displays-page.png'))
    widget = self.screen_selection_widget
    report('wizard.json', {
        'screens': [{'number': s.number, 'name': str(s), 'is_network': s.is_network, 'is_display': s.is_display,
                     'online': getattr(s, 'is_online', None), 'size': [s.geometry.width(), s.geometry.height()]}
                    for s in ScreenList()],
        'physical_count': ScreenList().physical_count,
        'buttons': [button.text() for button in widget.screen_button_group.buttons()],
        'network_label': widget.network_label.text(),
        'current': str(widget.current_screen)})
    self.accept()
    return QtWidgets.QDialog.DialogCode.Accepted


def live_state(name):
    """Save the live display window as a picture and describe it"""
    live_controller = Registry().get('live_controller')
    display = live_controller.displays[0] if live_controller.displays else None
    data = {'current_screen': str(ScreenList().current)}
    if display is not None:
        display.webview.grab().save(str(OUTPUT / '{name}-live-display.png'.format(name=name)))
        data.update({'is_network': display.is_network, 'visible': display.isVisible(),
                     'dont_show_on_screen': display.testAttribute(QtCore.Qt.WidgetAttribute.WA_DontShowOnScreen),
                     'size': [display.width(), display.height()]})
    manager = Registry().get('network_display_manager')
    data['server_state'] = manager.server.get_state() if manager.server else None
    data['clients'] = manager.server.client_status() if manager.server else []
    data['streaming'] = manager.watcher is not None
    data['manifest'] = manager.server.get_manifest() if manager.server else None
    report('{name}.json'.format(name=name), data)


def add_file(plugin_name, path):
    media_item = Registry().get('plugin_manager').get_plugin_by_name(plugin_name).media_item
    media_item.validate_and_load([path])
    list_view = media_item.list_view
    if isinstance(list_view, QtWidgets.QTreeWidget):
        items = [list_view.topLevelItem(index) for index in range(list_view.topLevelItemCount())]
        list_view.clearSelection()
        list_view.setCurrentItem(items[-1])
        items[-1].setSelected(True)
    else:
        list_view.clearSelection()
        list_view.setCurrentRow(list_view.count() - 1)
    return media_item


def add_custom_slide():
    from openlp.plugins.custom.lib.customxmlhandler import CustomXML
    from openlp.plugins.custom.lib.db import CustomSlide
    plugin = Registry().get('plugin_manager').get_plugin_by_name('custom')
    custom_xml = CustomXML()
    custom_xml.add_verse_to_lyrics('custom', '1', 'Amazing network display\nNo second monitor needed')
    custom_xml.add_verse_to_lyrics('custom', '2', 'Second slide\nstreamed to every TV')
    plugin.db_manager.save_object(CustomSlide(title='Network test', text=str(custom_xml.extract_xml(), 'utf-8'),
                                              theme_name='', credits='OpenLP'))
    media_item = plugin.media_item
    media_item.on_search_text_button_clicked()
    media_item.list_view.setCurrentRow(media_item.list_view.count() - 1)
    return media_item


def save_presentation_tab():
    """Save a picture of Settings -> Presentations and which presentation controllers are available"""
    plugin = Registry().get('plugin_manager').get_plugin_by_name('presentations')
    tab = plugin.settings_tab
    tab.load()
    tab.tab_visible()
    tab.resize(900, 1000)
    tab.grab().save(str(OUTPUT / 'presentations-tab.png'))
    group = tab.portablelo_group_box
    report('presentations-tab.json', {
        'controllers': {name: controller.is_available() for name, controller in plugin.controllers.items()},
        'portable_path': group.path_edit.text() if group else None,
        'portable_status': group.status_label.text() if group else None})


def scenario():
    steps = [('startup', lambda: None)]
    if MEDIA is not None:
        steps += [
            # The service: a custom slide, an image and a video, so the displays can cache them
            ('custom-add', lambda: add_custom_slide().on_add_click()),
            ('image-add', lambda: add_file('images', MEDIA / 'live-test.png').on_add_click()),
            ('video-add', lambda: add_file('media', MEDIA / 'live-test.mp4').on_add_click()),
            ('custom-live', lambda: Registry().get('service_manager').set_item(0)),
            ('custom-next', lambda: Registry().get('live_controller').on_slide_selected_next()),
            ('image-live', lambda: Registry().get('service_manager').set_item(1)),
            ('video-live', lambda: Registry().get('service_manager').set_item(2)),
            ('video-play', lambda: Registry().get('media_controller').media_play(
                Registry().get('live_controller'))),
            ('video-seek', lambda: Registry().get('media_controller').media_seek(
                Registry().get('live_controller'), 3000)),
            ('pdf-live', lambda: add_file('presentations', MEDIA / 'live-test.pdf').on_live_click()),
            ('pdf-next', lambda: Registry().get('live_controller').on_slide_selected_next()),
            ('presentations-tab', save_presentation_tab),
            ('pptx-live', lambda: add_file('presentations', MEDIA / 'live-test.pptx').on_live_click()),
            ('pptx-next', lambda: Registry().get('live_controller').on_slide_selected_next()),
            ('pptx-next2', lambda: Registry().get('live_controller').on_slide_selected_next()),
            ('blank', lambda: Registry().get('live_controller').on_blank_display(True)),
        ]
    queue = list(steps)

    def accept_dialogs():
        """Dialogs a user would answer (e.g. which folder to add images to) are answered with their default"""
        dialog = QtWidgets.QApplication.activeModalWidget()
        if dialog is not None:
            log_step('dialog {title!r}: {text!r}'.format(title=dialog.windowTitle(),
                                                         text=getattr(dialog, 'text', lambda: '')()))
            dialog.grab().save(str(OUTPUT / 'dialog-{time:.0f}.png'.format(time=time.monotonic() - STARTED)))
            if isinstance(dialog, QtWidgets.QDialog):
                dialog.accept()
            else:
                dialog.close()
    dialog_timer = QtCore.QTimer(QtWidgets.QApplication.instance())
    dialog_timer.timeout.connect(accept_dialogs)
    dialog_timer.start(1000)

    def run_next():
        if not queue:
            log_step('done')
            return
        name, action = queue.pop(0)
        log_step('start ' + name)
        try:
            action()
        except Exception as error:
            log_step('error {name}: {error!r}'.format(name=name, error=error))
        QtCore.QTimer.singleShot(int(STEP_SECONDS * 1000 / 2), lambda: (live_state(name), log_step('state ' + name)))
        QtCore.QTimer.singleShot(STEP_SECONDS * 1000, run_next)
    QtCore.QTimer.singleShot(5000, run_next)


if ONE_SCREEN:
    original_update_screens = ScreenList.update_screens

    def update_screens_primary_only(self):
        original_update_screens(self)
        primary = [screen for screen in self.physical_screens if screen.is_primary]
        self.screens = primary + self.network_screens
        self._renumber()
    ScreenList.update_screens = update_screens_primary_only

original_run = app_module.OpenLP.run


def run_with_scenario(self, args, application):
    Registry().register_function('bootstrap_completion', scenario)
    return original_run(self, args, application)


app_module.OpenLP.run = run_with_scenario
FirstTimeForm.exec = automated_wizard
FirstTimeLanguageForm.exec = lambda self: 1
app_module.check_for_update = lambda *args: None
app_module.check_for_remote_update = lambda *args: None
sys.argv = [sys.argv[0], '--portable', '--portable-path', str(PORTABLE), '--no-error-form']
app_module.main()
