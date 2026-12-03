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

from openlp.core.api.main import get_mime_type


def test_get_mime_type():
    assert get_mime_type('index.html') == 'text/html'
    assert get_mime_type('stage.js') == 'application/javascript'
    assert get_mime_type('stage.css') == 'text/css'


def test_tablet_is_served():
    """
    Test that the tablet controller and its files are served, and other paths are not
    """
    # GIVEN: The API's flask application
    from openlp.core.api import app as flask_app
    client = flask_app.test_client()

    # WHEN: The tablet controller is requested
    redirect = client.get('/tablet')
    page = client.get('/tablet/')
    script = client.get('/tablet/tablet.js')
    style = client.get('/tablet/tablet.css')
    missing = client.get('/tablet/secret.py')

    # THEN: It is served with the right types
    assert redirect.status_code in (301, 302, 308) and redirect.headers['Location'].endswith('/tablet/')
    assert page.status_code == 200 and b'tablet.js' in page.data and page.mimetype == 'text/html'
    assert script.status_code == 200 and script.mimetype == 'application/javascript'
    assert style.status_code == 200 and style.mimetype == 'text/css'
    assert missing.status_code == 404
    for response in (page, script, style, missing):
        response.close()
