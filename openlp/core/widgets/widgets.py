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
The :mod:`~openlp.core.widgets.widgets` module contains custom widgets used in OpenLP
"""
from PySide6 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.common.settings import ProxyMode
from openlp.core.display.network.displayswidget import blank_screens, forget_screens, identify_screens, \
    set_screens_power
from openlp.core.lib.ui import critical_error_message_box
from openlp.core.ui.icons import UiIcons


SCREENS_LAYOUT_STYLE = """
#screen_frame {
  background-color: palette(base);
}
#screen_frame QPushButton  {
  background-color: palette(window);
  border: 3px solid palette(text);
  border-radius: 3px;
  height: 100px;
  outline: 0;
  width: 150px;
}
#screen_frame QPushButton:checked  {
    border-color: palette(highlight);
}
"""


def network_display_manager():
    """
    The network display manager, or None when there is none (for example before the Registry exists)
    """
    registry = Registry()
    if hasattr(registry, 'service_list') and registry.has('network_display_manager'):
        return registry.get('network_display_manager')
    return None


class ProxyWidget(QtWidgets.QGroupBox):
    """
    A proxy settings widget that implements loading and saving its settings.
    """
    def __init__(self, parent=None):
        """
        Initialise the widget.

        :param QtWidgets.QWidget | None parent: The widgets parent
        """
        super().__init__(parent)
        self.settings = Registry().get('settings')
        self._setup()

    def _setup(self):
        """
        A setup method seperate from __init__ to allow easier testing
        """
        self.setup_ui()
        self.load()

    def setup_ui(self):
        """
        Create the widget layout and sub widgets
        """
        self.layout = QtWidgets.QFormLayout(self)
        self.radio_group = QtWidgets.QButtonGroup(self)
        self.no_proxy_radio = QtWidgets.QRadioButton('', self)
        self.radio_group.addButton(self.no_proxy_radio, ProxyMode.NO_PROXY)
        self.layout.setWidget(0, QtWidgets.QFormLayout.ItemRole.SpanningRole, self.no_proxy_radio)
        self.use_sysem_proxy_radio = QtWidgets.QRadioButton('', self)
        self.radio_group.addButton(self.use_sysem_proxy_radio, ProxyMode.SYSTEM_PROXY)
        self.layout.setWidget(1, QtWidgets.QFormLayout.ItemRole.SpanningRole, self.use_sysem_proxy_radio)
        self.manual_proxy_radio = QtWidgets.QRadioButton('', self)
        self.radio_group.addButton(self.manual_proxy_radio, ProxyMode.MANUAL_PROXY)
        self.layout.setWidget(2, QtWidgets.QFormLayout.ItemRole.SpanningRole, self.manual_proxy_radio)
        self.http_edit = QtWidgets.QLineEdit(self)
        self.layout.addRow('HTTP:', self.http_edit)
        self.https_edit = QtWidgets.QLineEdit(self)
        self.layout.addRow('HTTPS:', self.https_edit)
        self.username_edit = QtWidgets.QLineEdit(self)
        self.layout.addRow('Username:', self.username_edit)
        self.password_edit = QtWidgets.QLineEdit(self)
        self.password_edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.layout.addRow('Password:', self.password_edit)
        # Signal / Slots
        self.radio_group.buttonToggled.connect(self.on_radio_group_button_toggled)

    def on_radio_group_button_toggled(self, button, checked):
        """
        Handles the toggled signal on the radio buttons. The signal is emitted twice if a radio butting being toggled on
        causes another radio button in the group to be toggled off.

        En/Disables the `Manual Proxy` line edits depending on the currently selected radio button

        :param QtWidgets.QRadioButton button: The button that has toggled
        :param bool checked: The buttons new state
        """
        group_id = self.radio_group.id(button)  # The work around (see above comment)
        enable_manual_edits = group_id == ProxyMode.MANUAL_PROXY and checked
        self.http_edit.setEnabled(enable_manual_edits)
        self.https_edit.setEnabled(enable_manual_edits)
        self.username_edit.setEnabled(enable_manual_edits)
        self.password_edit.setEnabled(enable_manual_edits)

    def retranslate_ui(self):
        """
        Translate the Ui
        """
        self.setTitle(translate('OpenLP.ProxyWidget', 'Proxy Server Settings'))
        self.no_proxy_radio.setText(translate('OpenLP.ProxyWidget', 'No prox&y'))
        self.use_sysem_proxy_radio.setText(translate('OpenLP.ProxyWidget', '&Use system proxy'))
        self.manual_proxy_radio.setText(translate('OpenLP.ProxyWidget', '&Manual proxy configuration'))
        proxy_example = translate('OpenLP.ProxyWidget', 'e.g. proxy_server_address:port_no')
        self.layout.labelForField(self.http_edit).setText(translate('OpenLP.ProxyWidget', 'HTTP:'))
        self.http_edit.setPlaceholderText(proxy_example)
        self.layout.labelForField(self.https_edit).setText(translate('OpenLP.ProxyWidget', 'HTTPS:'))
        self.https_edit.setPlaceholderText(proxy_example)
        self.layout.labelForField(self.username_edit).setText(translate('OpenLP.ProxyWidget', 'Username:'))
        self.layout.labelForField(self.password_edit).setText(translate('OpenLP.ProxyWidget', 'Password:'))

    def load(self):
        """
        Load the data from the settings to the widget.
        """
        checked_radio = self.radio_group.button(self.settings.value('advanced/proxy mode'))
        checked_radio.setChecked(True)
        self.http_edit.setText(self.settings.value('advanced/proxy http'))
        self.https_edit.setText(self.settings.value('advanced/proxy https'))
        self.username_edit.setText(self.settings.value('advanced/proxy username'))
        self.password_edit.setText(self.settings.value('advanced/proxy password'))

    def save(self):
        """
        Save the widget data to the settings
        """
        self.settings.setValue('advanced/proxy mode', self.radio_group.checkedId())
        self.settings.setValue('advanced/proxy http', self.http_edit.text())
        self.settings.setValue('advanced/proxy https', self.https_edit.text())
        self.settings.setValue('advanced/proxy username', self.username_edit.text())
        self.settings.setValue('advanced/proxy password', self.password_edit.text())


class ProxyDialog(QtWidgets.QDialog):
    """
    A basic dialog to show proxy settingd
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.layout = QtWidgets.QVBoxLayout(self)
        self.proxy_widget = ProxyWidget(self)
        self.layout.addWidget(self.proxy_widget)
        self.button_box = \
            QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                       QtWidgets.QDialogButtonBox.StandardButton.Cancel, self)
        self.layout.addWidget(self.button_box)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        self.retranslate_ui()

    def accept(self):
        """
        Reimplement the accept slot so that the ProxyWidget settings can be saved.
        :rtype: None
        """
        self.proxy_widget.save()
        super().accept()

    def retranslate_ui(self):
        self.proxy_widget.retranslate_ui()
        self.setWindowTitle(translate('OpenLP.ProxyDialog', 'Proxy Server Settings'))


class ScreenButton(QtWidgets.QPushButton):
    """
    A special button class that holds the screen information about it
    """
    def __init__(self, parent, screen):
        """
        Initialise this button
        """
        super().__init__(parent)
        self.setObjectName('screen_{number}_button'.format(number=screen.number))
        self.setCheckable(True)
        if isinstance(screen.geometry, QtCore.QRect):
            screen_size_text = translate('OpenLP.ScreenButton',
                                         f'({screen.geometry.width()} x {screen.geometry.height()} pixels)')
            self.setText(str(screen) + '\n' + screen_size_text)
        else:
            self.setText(str(screen))
        if screen.is_network and not screen.is_online:
            self.setText(self.text() + '\n' + translate('OpenLP.ScreenButton', 'not connected'))
        self.screen = screen


class ScreenSelectionWidget(QtWidgets.QWidget):
    def __init__(self, parent=None, screens=None):
        super().__init__(parent)
        self.current_screen = None
        # In the first time wizard a display found on the network becomes the display when this computer has only one
        # screen, until the user chooses a screen.
        self.prefer_network_display = False
        self.user_has_chosen = False
        self.identify_labels = []
        self.screens = screens or []
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self._on_identify_timer_shot)
        self.setup_ui()

    def setup_ui(self):
        self.setStyleSheet(SCREENS_LAYOUT_STYLE)
        self.layout = QtWidgets.QVBoxLayout(self)
        self.screen_frame = QtWidgets.QFrame(self)
        self.screen_frame.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.screen_frame.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
        self.screen_frame.setObjectName('screen_frame')
        self.screen_frame_layout = QtWidgets.QHBoxLayout(self.screen_frame)
        self.screen_frame_layout.setContentsMargins(16, 16, 16, 16)
        self.screen_frame_layout.setSpacing(8)
        self.screen_frame_layout.setObjectName('screen_frame_layout')
        self.layout.addWidget(self.screen_frame)
        self.identify_layout = QtWidgets.QHBoxLayout()
        self.screen_details_layout = QtWidgets.QVBoxLayout()
        self.screen_details_layout.setObjectName('screen_details_layout')
        self.screen_number_label = QtWidgets.QLabel(self)
        self.screen_number_label.setObjectName('screen_number_label')
        self.screen_details_layout.addWidget(self.screen_number_label)
        self.use_screen_check_box = QtWidgets.QCheckBox(self)
        self.use_screen_check_box.setVisible(False)
        self.screen_details_layout.addWidget(self.use_screen_check_box)
        self.display_group_box = QtWidgets.QGroupBox(self)
        self.display_group_box.setObjectName('display_group_box')
        self.display_group_box.setCheckable(True)
        self.display_group_box_layout = QtWidgets.QGridLayout(self.display_group_box)
        self.display_group_box_layout.setSpacing(8)
        self.display_group_box_layout.setObjectName('display_group_box_layout')
        self.full_screen_radio_button = QtWidgets.QRadioButton(self.display_group_box)
        self.full_screen_radio_button.setObjectName('full_screen_radio_button')
        self.display_group_box_layout.addWidget(self.full_screen_radio_button, 0, 0, 1, 4)
        self.custom_geometry_button = QtWidgets.QRadioButton(self.display_group_box)
        self.custom_geometry_button.setObjectName('custom_geometry_button')
        self.display_group_box_layout.addWidget(self.custom_geometry_button, 1, 0, 1, 4)
        self.left_label = QtWidgets.QLabel(self.display_group_box)
        self.left_label.setObjectName('left_label')
        self.display_group_box_layout.addWidget(self.left_label, 2, 1, 1, 1)
        self.top_label = QtWidgets.QLabel(self.display_group_box)
        self.top_label.setObjectName('top_label')
        self.display_group_box_layout.addWidget(self.top_label, 2, 2, 1, 1)
        self.width_label = QtWidgets.QLabel(self.display_group_box)
        self.width_label.setObjectName('width_label')
        self.display_group_box_layout.addWidget(self.width_label, 2, 3, 1, 1)
        self.height_label = QtWidgets.QLabel(self.display_group_box)
        self.height_label.setObjectName('height_label')
        self.display_group_box_layout.addWidget(self.height_label, 2, 4, 1, 1)
        self.left_spin_box = QtWidgets.QSpinBox(self.display_group_box)
        self.left_spin_box.setObjectName('left_spin_box')
        self.left_spin_box.setEnabled(False)
        self.display_group_box_layout.addWidget(self.left_spin_box, 3, 1, 1, 1)
        self.top_spin_box = QtWidgets.QSpinBox(self.display_group_box)
        self.top_spin_box.setObjectName('top_spin_box')
        self.top_spin_box.setEnabled(False)
        self.display_group_box_layout.addWidget(self.top_spin_box, 3, 2, 1, 1)
        self.width_spin_box = QtWidgets.QSpinBox(self.display_group_box)
        self.width_spin_box.setObjectName('width_spin_box')
        self.width_spin_box.setEnabled(False)
        self.display_group_box_layout.addWidget(self.width_spin_box, 3, 3, 1, 1)
        self.height_spin_box = QtWidgets.QSpinBox(self.display_group_box)
        self.height_spin_box.setObjectName('height_spin_box')
        self.height_spin_box.setEnabled(False)
        self.display_group_box_layout.addWidget(self.height_spin_box, 3, 4, 1, 1)
        self.display_group_box_layout.setColumnStretch(3, 1)
        self.display_group_box.setLayout(self.display_group_box_layout)
        self.screen_details_layout.addWidget(self.display_group_box)
        self.identify_layout.addLayout(self.screen_details_layout)
        self.identify_button = QtWidgets.QPushButton(self)
        self.identify_button.setObjectName('identify_button')
        self.identify_layout.addWidget(
            self.identify_button, stretch=1,
            alignment=QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignTop)
        self.screen_button_group = QtWidgets.QButtonGroup(self.screen_frame)
        self.screen_button_group.setExclusive(True)
        self.screen_button_group.setObjectName('screen_button_group')
        self.layout.addLayout(self.identify_layout)
        # The displays on the network, with the same buttons as the Projector/Smart TV Controller panel
        self.network_toolbar = QtWidgets.QToolBar(self)
        self.network_toolbar.setObjectName('network_toolbar')
        self.network_toolbar.setIconSize(QtCore.QSize(16, 16))
        self.network_actions = {}
        for name, icon, handler in (
                ('forget', UiIcons().delete, lambda: self._network_action(forget_screens)),
                ('identify', UiIcons().info, lambda: self._network_action(identify_screens)),
                (None, None, None),
                ('connect', UiIcons().projector_select_connect,
                 lambda: self._network_action(set_screens_power, 'on')),
                ('disconnect', UiIcons().projector_select_disconnect,
                 lambda: self._network_action(set_screens_power, 'paused')),
                (None, None, None),
                ('power_on', UiIcons().projector_power_on, lambda: self._network_action(set_screens_power, 'on')),
                ('standby', UiIcons().projector_power_off,
                 lambda: self._network_action(set_screens_power, 'standby')),
                (None, None, None),
                ('blank', UiIcons().blank, lambda: self._network_action(blank_screens, True)),
                ('show', UiIcons().desktop, lambda: self._network_action(blank_screens, False)),
                (None, None, None),
                ('use', UiIcons().live, self.on_use_network_display)):
            if name is None:
                self.network_toolbar.addSeparator()
                continue
            action = self.network_toolbar.addAction(icon, '')
            action.setObjectName('network_{name}_action'.format(name=name))
            action.triggered.connect(handler)
            self.network_actions[name] = action
        self.layout.addWidget(self.network_toolbar)
        self.network_list = QtWidgets.QTreeWidget(self)
        self.network_list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.network_list.itemSelectionChanged.connect(self._update_network_actions)
        self.network_list.setObjectName('network_list')
        self.network_list.setRootIsDecorated(False)
        self.network_list.setAlternatingRowColors(True)
        self.network_list.setColumnCount(5)
        self.network_list.setMaximumHeight(160)
        self.network_list.itemClicked.connect(self.on_network_row_clicked)
        self.layout.addWidget(self.network_list)
        self.network_label = QtWidgets.QLabel(self)
        self.network_label.setObjectName('network_label')
        self.network_label.setWordWrap(True)
        self.network_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextBrowserInteraction)
        self.network_label.setOpenExternalLinks(True)
        self.layout.addWidget(self.network_label)
        self.layout.addStretch()

        # Signals and slots
        self.display_group_box.clicked.connect(self.on_display_clicked)
        self.use_screen_check_box.clicked.connect(self.on_display_clicked)
        self.use_screen_check_box.toggled.connect(self.display_group_box.setChecked)
        self.custom_geometry_button.toggled.connect(self.height_spin_box.setEnabled)
        self.custom_geometry_button.toggled.connect(self.left_spin_box.setEnabled)
        self.custom_geometry_button.toggled.connect(self.top_spin_box.setEnabled)
        self.custom_geometry_button.toggled.connect(self.width_spin_box.setEnabled)
        self.identify_button.clicked.connect(self.on_identify_button_clicked)

        self._setup_spin_box(self.left_spin_box, -99999, 99999, 0)
        self._setup_spin_box(self.top_spin_box, -99999, 99999, 0)
        self._setup_spin_box(self.width_spin_box, -99999, 99999, 0)
        self._setup_spin_box(self.height_spin_box, -99999, 99999, 0)

        self.retranslate_ui()

    def retranslate_ui(self):
        self.full_screen_radio_button.setText(translate('OpenLP.ScreensTab', 'F&ull screen'))
        self.width_label.setText(translate('OpenLP.ScreensTab', 'Width:'))
        use_screen_str = translate('OpenLP.ScreensTab', 'Use this screen as a display')
        self.use_screen_check_box.setText(use_screen_str)
        self.display_group_box.setTitle(use_screen_str)
        self.left_label.setText(translate('OpenLP.ScreensTab', 'Left:'))
        self.custom_geometry_button.setText(translate('OpenLP.ScreensTab', 'Custom &geometry'))
        self.top_label.setText(translate('OpenLP.ScreensTab', 'Top:'))
        self.height_label.setText(translate('OpenLP.ScreensTab', 'Height:'))
        self.identify_button.setText(translate('OpenLP.ScreensTab', 'Identify Screens'))
        self.retranslate_network_actions()

    def on_display_clicked(self, is_checked):
        if not is_checked:
            critical_error_message_box(translate('OpenLP.ScreensTab', 'Select a Display'),
                                       translate('OpenLP.ScreensTab', 'You need to select at least one screen to be '
                                                 'used as a display. Select the screen you wish to use as a display, '
                                                 'and check the checkbox for that screen.'),
                                       parent=self, question=False)
            self.use_screen_check_box.setChecked(True)
            self.display_group_box.setChecked(True)
        else:
            self.user_has_chosen = True
            for screen in self.screens:
                screen.is_display = False
            self.current_screen.is_display = True

    def _save_screen(self, screen):
        """
        Save the details in the UI to the screen

        :param openlp.core.display.screens.Screen screen:
        :return: None
        """
        if not screen:
            return
        screen.is_display = self.display_group_box.isChecked()
        if self.custom_geometry_button.isChecked():
            # A network display has no position, only a size
            left, top = (0, 0) if screen.is_network else (self.left_spin_box.value(), self.top_spin_box.value())
            screen.custom_geometry = QtCore.QRect(left, top, self.width_spin_box.value(), self.height_spin_box.value())
        else:
            screen.custom_geometry = None

    def _setup_spin_box(self, spin_box, mininum, maximum, value):
        """
        Set up the spin box

        :param QtWidgets.QSpinBox spin_box:
        :param int minimun:
        :param int maximum:
        :param int value:
        :return: None
        """
        spin_box.setMinimum(mininum)
        spin_box.setMaximum(maximum)
        spin_box.setValue(value)

    def load(self):
        previous_screen = self.current_screen
        if previous_screen is not None:
            self._save_screen(previous_screen)
        self._prefer_network_display()
        # Remove all the existing items in the layout
        while self.screen_frame_layout.count() > 0:
            item = self.screen_frame_layout.takeAt(0)
            if item.widget() is not None:
                widget = item.widget()
                if widget in self.screen_button_group.buttons():
                    self.screen_button_group.removeButton(widget)
                widget.setParent(None)
                widget.deleteLater()
            del item
        # Add the existing screens into the frame
        self.screen_frame_layout.addStretch()
        self.current_screen = None
        buttons = []
        for screen in self.screens:
            screen_button = ScreenButton(self.screen_frame, screen)
            screen_button.clicked.connect(self.on_screen_button_clicked)
            self.screen_frame_layout.addWidget(screen_button)
            self.screen_button_group.addButton(screen_button)
            buttons.append(screen_button)
        self.screen_frame_layout.addStretch()
        # Keep the screen the user was looking at selected when the list is refreshed (network displays come and go)
        selected = [button for button in buttons if button.screen is previous_screen] or \
            [button for button in buttons if self.prefer_network_display and button.screen.is_display] or \
            [button for button in buttons if button.screen.number == 0]
        if selected:
            selected[0].click()
        self._update_network_list()
        self._update_network_label()

    def _prefer_network_display(self):
        """
        In the first time wizard, on a computer with one screen, use the first display found on the network
        """
        if not self.prefer_network_display or self.user_has_chosen or not hasattr(self.screens, 'network_screens'):
            return
        network_screens = [screen for screen in self.screens.network_screens if screen.is_online]
        if self.screens.physical_count == 1 and network_screens and \
                not any(screen.is_display for screen in self.screens.network_screens):
            for screen in self.screens:
                screen.is_display = False
            network_screens[0].is_display = True

    def _update_network_list(self):
        """
        One row per display on the network: name, type, status, address and size
        """
        from openlp.core.display.network.displayswidget import display_rows, status_text
        self.network_list.setHeaderLabels([translate('OpenLP.ScreensTab', 'Network display'),
                                           translate('OpenLP.ScreensTab', 'Type'),
                                           translate('OpenLP.ScreensTab', 'Status'),
                                           translate('OpenLP.ScreensTab', 'Address'),
                                           translate('OpenLP.ScreensTab', 'Size')])
        self.network_list.clear()
        rows = display_rows() if hasattr(self.screens, 'network_screens') else []
        for row in rows:
            item = QtWidgets.QTreeWidgetItem([row['name'], row['type'], status_text(row), row['address'] or '',
                                              row['size']])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, row['number'])
            self.network_list.addTopLevelItem(item)
            if self.current_screen is not None and self.current_screen.number == row['number']:
                item.setSelected(True)
        for column in range(5):
            self.network_list.resizeColumnToContents(column)
        self.network_list.setVisible(bool(rows))
        self.network_toolbar.setVisible(bool(rows))
        self._update_network_actions()

    def selected_network_screens(self):
        """
        The network displays selected in the list
        """
        numbers = [item.data(0, QtCore.Qt.ItemDataRole.UserRole) for item in self.network_list.selectedItems()]
        return [screen for screen in self.screens if screen.is_network and screen.number in numbers]

    def _network_action(self, action, *args):
        """
        Carry out a button of the network display list on the selected displays, then show the new state
        """
        screens = self.selected_network_screens()
        if screens:
            action(screens, *args)
        QtCore.QTimer.singleShot(300, self._update_network_list)

    def on_use_network_display(self):
        """
        Make the selected network display the display (saved with the other settings, like the check box)
        """
        screens = self.selected_network_screens()
        if len(screens) != 1:
            return
        for button in self.screen_button_group.buttons():
            if button.screen is screens[0]:
                button.click()
        self.use_screen_check_box.setChecked(True)
        self.display_group_box.setChecked(True)
        self.on_display_clicked(True)

    def _update_network_actions(self):
        screens = self.selected_network_screens()
        has_manager = network_display_manager() is not None
        for name, action in self.network_actions.items():
            enabled = bool(screens) and (has_manager or name == 'forget')
            if name == 'forget':
                enabled = enabled and not any(screen.is_display for screen in screens)
            elif name == 'use':
                enabled = len(screens) == 1 and not screens[0].is_display
            action.setEnabled(enabled)

    def retranslate_network_actions(self):
        texts = {
            'forget': translate('OpenLP.ScreensTab', 'Forget the selected displays'),
            'identify': translate('OpenLP.ScreensTab', 'Show the name on the selected displays'),
            'connect': translate('OpenLP.ScreensTab', 'Connect the selected displays'),
            'disconnect': translate('OpenLP.ScreensTab', 'Disconnect (pause) the selected displays'),
            'power_on': translate('OpenLP.ScreensTab', 'Switch on the selected displays'),
            'standby': translate('OpenLP.ScreensTab', 'Put the selected displays in standby'),
            'blank': translate('OpenLP.ScreensTab', 'Blank the selected displays'),
            'show': translate('OpenLP.ScreensTab', 'Show the selected displays again'),
            'use': translate('OpenLP.ScreensTab', 'Use the selected display as the display'),
        }
        for name, text in texts.items():
            self.network_actions[name].setText(text)
            self.network_actions[name].setToolTip(text)

    def on_network_row_clicked(self, item, column=0):
        """
        Select the screen button of the network display that was clicked in the list
        """
        number = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        for button in self.screen_button_group.buttons():
            if button.screen.number == number:
                button.click()
                break

    def _update_network_label(self):
        """
        Tell the user how to add a display on the network
        """
        manager = network_display_manager()
        if manager is None:
            self.network_label.setVisible(False)
            return
        if not manager.is_running():
            text = manager.error or translate('OpenLP.ScreensTab', 'Displays on the network are switched off.')
        else:
            links = ', '.join('<a href="{url}">{url}</a>'.format(url=url) for url in manager.urls())
            text = translate('OpenLP.ScreensTab',
                             'Displays on the network (TVs, projectors, computers running the OpenLP receiver) appear '
                             'here when they are switched on. To use a TV or any device with a web browser, open '
                             '{links} on it.').format(links=links)
        self.network_label.setText(text)
        self.network_label.setVisible(True)

    def save(self):
        """
        Save the screen settings
        """
        self._save_screen(self.current_screen)
        if hasattr(self.screens, 'screen_settings_dict'):
            screen_settings = self.screens.screen_settings_dict()
        else:
            screen_settings = {screen.number: screen.to_dict() for screen in self.screens}
        Registry().get('settings').setValue('core/screens', screen_settings)
        # On save update the screens as well

    def use_simple_view(self):
        """
        Hide advanced options. Added for use in the FTW

        :rtype: None
        """
        self.use_screen_check_box.setVisible(True)
        self.display_group_box.setVisible(False)

    @QtCore.Slot()
    def _on_identify_timer_shot(self):
        for label in self.identify_labels:
            label.hide()
            label.setParent(None)
            label.deleteLater()
        self.identify_labels = []

    def on_identify_button_clicked(self):
        """
        Display a widget on every screen for 5 seconds
        """
        for screen in self.screens:
            if screen.is_network:
                if network_display_manager() is not None:
                    network_display_manager().identify(screen)
                continue
            label = QtWidgets.QLabel(None)
            label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            label.setText(str(screen))
            label.setStyleSheet('font-size: 24pt; font-weight: bold; '
                                'background-color: #0C0; color: #000; border: 5px solid #000;')
            label.setGeometry(QtCore.QRect(screen.geometry.x(), screen.geometry.y(), screen.geometry.width(), 100))
            label.setWindowFlags(QtCore.Qt.WindowType.FramelessWindowHint |
                                 QtCore.Qt.WindowType.Tool |
                                 QtCore.Qt.WindowType.WindowStaysOnTopHint |
                                 QtCore.Qt.WindowType.WindowDoesNotAcceptFocus)
            label.show()
            self.identify_labels.append(label)
        self.timer.start()

    def on_screen_button_clicked(self):
        """
        Respond to a screen button being clicked
        """
        screen = self.sender().screen
        if self.current_screen is not screen:
            self._save_screen(self.current_screen)
        self.screen_number_label.setText(str(screen))
        self.use_screen_check_box.setChecked(screen.is_display)
        self.display_group_box.setChecked(screen.is_display)
        self.full_screen_radio_button.setChecked(screen.custom_geometry is None)
        self.custom_geometry_button.setChecked(screen.custom_geometry is not None)
        if isinstance(screen.custom_geometry, QtCore.QRect):
            self.left_spin_box.setValue(screen.custom_geometry.x())
            self.top_spin_box.setValue(screen.custom_geometry.y())
            self.width_spin_box.setValue(screen.custom_geometry.width())
            self.height_spin_box.setValue(screen.custom_geometry.height())
        else:
            self.left_spin_box.setValue(0)
            self.top_spin_box.setValue(0)
            self.width_spin_box.setValue(screen.geometry.width())
            self.height_spin_box.setValue(screen.geometry.height())

        self.left_spin_box.setVisible(not screen.is_network)
        self.top_spin_box.setVisible(not screen.is_network)
        self.left_label.setVisible(not screen.is_network)
        self.top_label.setVisible(not screen.is_network)
        self.current_screen = screen
        for index in range(self.network_list.topLevelItemCount()):
            item = self.network_list.topLevelItem(index)
            item.setSelected(item.data(0, QtCore.Qt.ItemDataRole.UserRole) == screen.number)
