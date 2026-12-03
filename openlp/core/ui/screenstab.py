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
The screen settings tab in the configuration dialog
"""
from PySide6 import QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.display.screens import ScreenList
from openlp.core.lib.settingstab import SettingsTab
from openlp.core.common.registry import Registry
from openlp.core.ui.icons import UiIcons
from openlp.core.widgets.widgets import ScreenSelectionWidget


class ScreensTab(SettingsTab):
    """
    ScreensTab is the screen settings tab in the configuration dialog
    """
    def __init__(self, parent):
        """
        Initialise the screen settings tab
        """
        self.icon_path = UiIcons().desktop
        screens_translated = translate('OpenLP.ScreensTab', 'Screens')
        super(ScreensTab, self).__init__(parent, 'Screens', screens_translated)
        self.settings_section = 'core'

    def setup_ui(self):
        """
        Set up the user interface elements
        """
        self.setObjectName('self')
        self.tab_layout = QtWidgets.QVBoxLayout(self)
        self.tab_layout.setObjectName('tab_layout')
        self.screen_selection_widget = ScreenSelectionWidget(self, ScreenList())
        self.tab_layout.addWidget(self.screen_selection_widget)
        self.generic_group_box = QtWidgets.QGroupBox(self)
        self.generic_group_box.setObjectName('generic_group_box')
        self.generic_group_layout = QtWidgets.QVBoxLayout(self.generic_group_box)
        self.display_on_monitor_check = QtWidgets.QCheckBox(self.generic_group_box)
        self.display_on_monitor_check.setObjectName('monitor_combo_box')
        self.generic_group_layout.addWidget(self.display_on_monitor_check)
        self.tab_layout.addWidget(self.generic_group_box)
        self.network_group_box = QtWidgets.QGroupBox(self)
        self.network_group_box.setObjectName('network_group_box')
        self.network_group_layout = QtWidgets.QFormLayout(self.network_group_box)
        self.network_enabled_check = QtWidgets.QCheckBox(self.network_group_box)
        self.network_enabled_check.setObjectName('network_enabled_check')
        self.network_group_layout.addRow(self.network_enabled_check)
        self.network_name_label = QtWidgets.QLabel(self.network_group_box)
        self.network_name_edit = QtWidgets.QLineEdit(self.network_group_box)
        self.network_name_edit.setObjectName('network_name_edit')
        self.network_group_layout.addRow(self.network_name_label, self.network_name_edit)
        self.network_mirror_check = QtWidgets.QCheckBox(self.network_group_box)
        self.network_mirror_check.setObjectName('network_mirror_check')
        self.network_group_layout.addRow(self.network_mirror_check)
        self.network_caching_check = QtWidgets.QCheckBox(self.network_group_box)
        self.network_caching_check.setObjectName('network_caching_check')
        self.network_group_layout.addRow(self.network_caching_check)
        self.network_audio_check = QtWidgets.QCheckBox(self.network_group_box)
        self.network_audio_check.setObjectName('network_audio_check')
        self.network_group_layout.addRow(self.network_audio_check)
        self.tab_layout.addWidget(self.network_group_box)
        Registry().register_function('config_screen_changed', self.screen_selection_widget.load)
        Registry().register_function('network_screens_changed', self.screen_selection_widget.load)

        self.retranslate_ui()

    def retranslate_ui(self):
        self.generic_group_box.setTitle(translate('OpenLP.ScreensTab', 'Generic screen settings'))
        self.display_on_monitor_check.setText(translate('OpenLP.ScreensTab', 'Display if a single screen'))
        self.network_group_box.setTitle(translate('OpenLP.ScreensTab', 'Displays on the network'))
        self.network_enabled_check.setText(translate('OpenLP.ScreensTab',
                                                     'Find displays on the network (TVs, projectors, receiver apps)'))
        self.network_name_label.setText(translate('OpenLP.ScreensTab', 'Name shown on the displays:'))
        self.network_mirror_check.setText(translate('OpenLP.ScreensTab',
                                                    'Also send the live display to every display on the network'))
        self.network_caching_check.setText(translate('OpenLP.ScreensTab',
                                                     'Let displays download the service ahead of time'))
        self.network_audio_check.setText(translate('OpenLP.ScreensTab',
                                                   'Play the sound of videos on this computer too'))

    def resizeEvent(self, event=None):
        """
        Override resizeEvent() to adjust the position of the identify_button.

        NB: Don't call SettingsTab's resizeEvent() because we're not using its widgets.
        """
        QtWidgets.QWidget.resizeEvent(self, event)

    def load(self):
        """
        Load the settings to populate the tab
        """
        self.screen_selection_widget.load()
        # Load generic settings
        self.display_on_monitor_check.setChecked(self.settings.value('core/display on monitor'))
        self.network_enabled_check.setChecked(self.settings.value('core/network displays enabled'))
        self.network_name_edit.setText(self.settings.value('core/network display name'))
        self.network_mirror_check.setChecked(self.settings.value('core/network display mirror'))
        self.network_caching_check.setChecked(self.settings.value('core/network display caching'))
        self.network_audio_check.setChecked(self.settings.value('core/network display local audio'))

    def save(self):
        self.screen_selection_widget.save()
        self.settings.setValue('core/display on monitor', self.display_on_monitor_check.isChecked())
        network_keys = {'core/network displays enabled': self.network_enabled_check.isChecked(),
                        'core/network display name': self.network_name_edit.text(),
                        'core/network display mirror': self.network_mirror_check.isChecked(),
                        'core/network display caching': self.network_caching_check.isChecked()}
        network_changed = any(self.settings.value(key) != value for key, value in network_keys.items())
        self.settings.setValue('core/network displays enabled', self.network_enabled_check.isChecked())
        self.settings.setValue('core/network display name', self.network_name_edit.text())
        self.settings.setValue('core/network display mirror', self.network_mirror_check.isChecked())
        self.settings.setValue('core/network display caching', self.network_caching_check.isChecked())
        self.settings.setValue('core/network display local audio', self.network_audio_check.isChecked())
        if network_changed and Registry().has('network_display_manager'):
            Registry().get('network_display_manager').restart()
        # On save update the screens as well
        if self.tab_visited:
            self.settings_form.register_post_process('config_screen_changed')
        self.tab_visited = False
