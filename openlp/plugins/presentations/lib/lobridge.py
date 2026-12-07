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
The LibreOffice bridge for the Impress (Portable) presentation controller.

Runs under LibreOffice's OWN Python (``program\\python.exe`` on Windows, or a system python3 that can
``import uno`` on Linux). OpenLP never imports this module; it starts it as a child process.

It starts ``soffice`` with a private profile, connects over a named pipe, switches the presenter
console off, then serves JSON lines on 127.0.0.1:<random port>. The first line on stdout is
``LOBRIDGE PORT <n>`` or ``LOBRIDGE ERROR <message>``.

Request:  {"id": 1, "cmd": "load", "path": "C:\\\\x.pptx", "display": 1}
Response: {"id": 1, "ok": true, "result": ...}   or   {"id": 1, "ok": false, "error": "..."}

Slide numbers are 1-based, like OpenLP's. The bridge exits (and closes LibreOffice) on ``quit``,
when the OpenLP connection closes, or when its stdin closes (OpenLP died).
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid

import uno  # noqa: E402  (only available inside LibreOffice's Python)
import unohelper  # noqa: E402
from com.sun.star.beans import PropertyValue  # noqa: E402
from com.sun.star.connection import NoConnectException  # noqa: E402
from com.sun.star.frame import TerminationVetoException, XTerminateListener  # noqa: E402

LOG = None


class TerminateVeto(unohelper.Base, XTerminateListener):
    """
    Keeps LibreOffice running while OpenLP needs it. Without this, an --invisible soffice may shut
    itself down when its last document closes, and the next call fails with "bridge already disposed".
    """

    def __init__(self):
        self.allow = False

    def queryTermination(self, event):  # noqa: N802 (UNO name)
        if not self.allow:
            log('LibreOffice wanted to terminate; vetoed')
            raise TerminationVetoException()

    def notifyTermination(self, event):  # noqa: N802
        pass

    def disposing(self, event):
        pass


def log(message):
    if LOG:
        try:
            LOG.write('{} {}\n'.format(time.strftime('%H:%M:%S'), message))
            LOG.flush()
        except Exception:
            pass


def prop(name, value):
    item = PropertyValue()
    item.Name = name
    item.Value = value
    return item


def file_url(path):
    return uno.systemPathToFileUrl(os.path.abspath(path))


class BridgeError(Exception):
    pass


class Document(object):
    def __init__(self, component):
        self.component = component
        self.presentation = component.getPresentation()
        self.control = None


class Bridge(object):
    def __init__(self, soffice, profile):
        self.soffice = soffice
        self.profile = profile
        self.pipe = 'openlp_lobridge_{}'.format(uuid.uuid4().hex[:12])
        self.process = None
        self.context = None
        self.desktop = None
        self.docs = {}
        self.parked = {}            # path -> [component]: closed by OpenLP but kept loaded (see close())
        self.next_id = 1
        self.restarts = 0
        self.lock = threading.RLock()
        self.veto = TerminateVeto()

    # ------------------------------------------------------------------ LibreOffice process
    def start(self, timeout=90, attempts=3):
        """
        Start soffice and connect to it, up to ``attempts`` times. When soffice quits at once, the private profile is
        damaged (LibreOffice crashes while starting, and its crash handler exits with code 0): the profile only
        belongs to OpenLP, so it is removed and LibreOffice makes a new one.
        """
        for attempt in range(1, attempts + 1):
            try:
                return self._start_once(timeout)
            except BridgeError as error:
                if attempt == attempts or self.process is None or self.process.returncode != 0:
                    raise
                log('soffice exited at once ({}); starting it again with a new profile'.format(error))
                shutil.rmtree(self.profile, ignore_errors=True)
                time.sleep(2)

    def prepare_profile(self):
        """
        Switch off LibreOffice's online updater in the private profile. Otherwise LibreOffice downloads an update into
        the profile's "updates" folder, and every later start tries to install it and quits at once (exit code 0).
        """
        shutil.rmtree(os.path.join(self.profile, 'updates'), ignore_errors=True)
        user = os.path.join(self.profile, 'user')
        os.makedirs(user, exist_ok=True)
        path = os.path.join(user, 'registrymodifications.xcu')
        item = ('<item oor:path="/org.openoffice.Office.Update/Update"><prop oor:name="Enabled" oor:op="fuse">'
                '<value>false</value></prop></item>')
        try:
            with open(path, encoding='utf-8') as handle:
                content = handle.read()
        except OSError:
            content = ('<?xml version="1.0" encoding="UTF-8"?>\n<oor:items xmlns:oor="http://openoffice.org/2001/'
                       'registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" '
                       'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n</oor:items>\n')
        enabled = '"/org.openoffice.Office.Update/Update"><prop oor:name="Enabled" oor:op="fuse"><value>{}</value>'
        if enabled.format('false') in content:
            return
        if enabled.format('true') in content:
            content = content.replace(enabled.format('true'), enabled.format('false'))
        elif '</oor:items>' in content:
            content = content.replace('</oor:items>', item + '\n</oor:items>', 1)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(content)

    def _start_once(self, timeout):
        os.makedirs(self.profile, exist_ok=True)
        self.prepare_profile()
        command = [self.soffice, '-env:UserInstallation=' + file_url(self.profile),
                   '--invisible', '--nologo', '--norestore', '--nodefault', '--nolockcheck',
                   '--nofirststartwizard',
                   '--accept=pipe,name={};urp;StarOffice.ComponentContext'.format(self.pipe)]
        log('starting ' + ' '.join(command))
        flags = 0x08000000 if os.name == 'nt' else 0  # CREATE_NO_WINDOW
        # Started in the profile folder, so that crash dumps do not end up in LibreOffice's own folder
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, creationflags=flags, cwd=self.profile)
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext('com.sun.star.bridge.UnoUrlResolver', local)
        url = 'uno:pipe,name={};urp;StarOffice.ComponentContext'.format(self.pipe)
        deadline = time.time() + timeout
        while True:
            try:
                self.context = resolver.resolve(url)
                break
            except NoConnectException:
                if self.process.poll() is not None and time.time() > deadline - timeout + 20:
                    raise BridgeError('soffice exited with code {}'.format(self.process.returncode))
                if time.time() > deadline:
                    raise BridgeError('timed out connecting to LibreOffice')
                time.sleep(0.25)
        self.desktop = self.context.ServiceManager.createInstanceWithContext('com.sun.star.frame.Desktop',
                                                                             self.context)
        self.desktop.addTerminateListener(self.veto)
        self.disable_presenter_console()
        log('connected')

    def config_update(self, node_path):
        provider = self.context.ServiceManager.createInstanceWithContext(
            'com.sun.star.configuration.ConfigurationProvider', self.context)
        return provider.createInstanceWithArguments('com.sun.star.configuration.ConfigurationUpdateAccess',
                                                    (prop('nodepath', node_path),))

    def config_read(self, node_path):
        provider = self.context.ServiceManager.createInstanceWithContext(
            'com.sun.star.configuration.ConfigurationProvider', self.context)
        return provider.createInstanceWithArguments('com.sun.star.configuration.ConfigurationAccess',
                                                    (prop('nodepath', node_path),))

    def disable_presenter_console(self):
        try:
            access = self.config_update('/org.openoffice.Office.Impress/Misc/Start')
            access.setPropertyValue('EnablePresenterScreen', False)
            access.commitChanges()
        except Exception:
            log('could not disable presenter console: ' + traceback.format_exc())

    def alive(self):
        return self.process is not None and self.process.poll() is None and self.desktop is not None

    def restart(self):
        """LibreOffice crashed: start a fresh one. Open documents are lost; OpenLP reloads them."""
        self.restarts += 1
        log('LibreOffice is gone (exit code {}); restarting'.format(self.process.poll() if self.process else None))
        if self.process is not None and self.process.poll() is None:
            kill_tree(self.process)
        self.docs.clear()
        self.parked.clear()
        self.desktop = None
        self.context = None
        self.pipe = 'openlp_lobridge_{}'.format(uuid.uuid4().hex[:12])
        self.start()

    def quit(self):
        with self.lock:
            # End running shows, but do not close documents one by one: LibreOffice 26.2 can crash
            # when a hidden document is closed. terminate() releases everything.
            for doc in list(self.docs.values()):
                try:
                    if doc.presentation.isRunning():
                        doc.presentation.end()
                except Exception:
                    pass
            self.docs.clear()
            self.parked.clear()
            try:
                if self.desktop is not None:
                    self.veto.allow = True
                    self.desktop.terminate()
            except Exception:
                pass
            self.desktop = None
        if self.process is not None:
            try:
                self.process.wait(15)
            except subprocess.TimeoutExpired:
                log('soffice did not exit, killing it')
                kill_tree(self.process)

    # ------------------------------------------------------------------ helpers
    def doc(self, args):
        try:
            return self.docs[int(args['doc'])]
        except (KeyError, ValueError, TypeError):
            raise BridgeError('unknown document {}'.format(args.get('doc')))

    def control(self, args):
        doc = self.doc(args)
        if doc.control is None:
            raise BridgeError('presentation is not running')
        return doc.control

    # ------------------------------------------------------------------ commands
    def cmd_version(self, args):
        product = self.config_read('/org.openoffice.Setup/Product')
        name = product.getPropertyValue('ooName')
        version = product.getPropertyValue('ooSetupVersionAboutBox')
        return {'name': name, 'version': version, 'python': sys.version.split()[0], 'soffice': self.soffice}

    def cmd_load(self, args):
        path = args['path']
        if not os.path.isfile(path):
            raise BridgeError('file not found: {}'.format(path))
        key = os.path.normcase(os.path.abspath(path))
        component = None
        mtime = os.path.getmtime(path)
        while self.parked.get(key):
            candidate, parked_mtime = self.parked[key].pop()
            try:
                candidate.getDrawPages().getCount()          # still usable?
            except Exception:
                continue
            if parked_mtime == mtime:
                component = candidate                        # reuse: no reload, no close
                break
        if component is None:
            # ReadOnly: OpenLP never saves the file, and LibreOffice then neither checks nor creates a
            # .~lock file. A stale lock (crash, USB stick pulled) would otherwise make a hidden load fail.
            component = self.desktop.loadComponentFromURL(file_url(path), '_blank', 0,
                                                          (prop('Hidden', True), prop('ReadOnly', True)))
        if component is None or not hasattr(component, 'getPresentation'):
            raise BridgeError('LibreOffice could not open {} as a presentation'.format(path))
        doc = Document(component)
        doc.key = key
        doc.mtime = mtime
        presentation = doc.presentation
        display = int(args.get('display') or 0)
        if display > 0:
            presentation.Display = display
        presentation.IsFullScreen = True
        presentation.IsAlwaysOnTop = True
        presentation.IsEndless = False
        presentation.IsAutomatic = False
        presentation.StartWithNavigator = False
        presentation.UsePen = False
        doc_id = self.next_id
        self.next_id += 1
        self.docs[doc_id] = doc
        return doc_id

    def cmd_close(self, args):
        return self.close(args.get('doc'))

    def close(self, doc_id):
        """
        End the show and park the document instead of closing it: LibreOffice 26.2 (seen with 26.2.4 on
        Windows) intermittently crashes in KERNELBASE when a hidden document is closed. A parked document
        is reused when OpenLP opens the same file again; everything is released by terminate() at quit.
        """
        try:
            doc = self.docs.pop(int(doc_id), None)
        except (TypeError, ValueError):
            doc = None
        if doc is None:
            return False
        try:
            if doc.control is not None or doc.presentation.isRunning():
                doc.presentation.end()
        except Exception:
            pass
        doc.control = None
        parked = self.parked.setdefault(getattr(doc, 'key', ''), [])
        parked.append((doc.component, getattr(doc, 'mtime', None)))
        # Keep a bounded number of parked documents; dispose the oldest (rarely needed).
        total = sum(len(v) for v in self.parked.values())
        if total > 12:
            for items in self.parked.values():
                if items:
                    old, _ = items.pop(0)
                    try:
                        old.dispose()
                    except Exception:
                        pass
                    break
        return True

    def cmd_has_doc(self, args):
        try:
            return int(args.get('doc')) in self.docs
        except (TypeError, ValueError):
            return False

    def cmd_slide_count(self, args):
        return self.doc(args).component.getDrawPages().getCount()

    def cmd_start(self, args):
        doc = self.doc(args)
        if doc.control is not None and doc.control.isRunning():
            doc.control.activate()
            doc.control.gotoSlideIndex(0)
            return True
        window = doc.component.getCurrentController().getFrame().getContainerWindow()
        window.setVisible(True)
        doc.presentation.start()
        doc.control = doc.presentation.getController()
        deadline = time.time() + 15
        while doc.control is None and time.time() < deadline:
            time.sleep(0.1)
            doc.control = doc.presentation.getController()
        window.setVisible(False)
        if doc.control is None:
            raise BridgeError('the slide show did not start within 15 s')
        # Wait for the show to be running before moving to slide 1.
        while not doc.control.isRunning() and time.time() < deadline:
            time.sleep(0.05)
        doc.control.gotoSlideIndex(0)
        # The show silently drops navigation that arrives in its first moments (seen when slides were
        # exported just before): the first gotoNextEffect() did nothing. Let it settle.
        time.sleep(START_SETTLE)
        return True

    def cmd_stop(self, args):
        doc = self.doc(args)
        try:
            doc.presentation.end()
        finally:
            doc.control = None
        return True

    def cmd_is_active(self, args):
        doc = self.docs.get(int(args.get('doc', 0) or 0))
        if doc is None or doc.control is None:
            return False
        try:
            return bool(doc.control.isRunning())
        except Exception:
            doc.control = None
            return False

    def cmd_current(self, args):
        return self.control(args).getCurrentSlideIndex() + 1

    def cmd_goto(self, args):
        self.doc(args).after_end = False
        self.control(args).gotoSlideIndex(int(args["slide"]) - 1)
        return True

    def cmd_next(self, args):
        """Next effect/slide. Returns True when this would go past the end of the show."""
        doc = self.doc(args)
        control = self.control(args)
        doc.after_end = False
        at_last_slide = control.getNextSlideIndex() == -1
        was_paused = control.isPaused()
        control.gotoNextEffect()
        if not at_last_slide:
            return False
        for _ in range(8):
            time.sleep(0.05)
            if not was_paused and control.isPaused():
                # LibreOffice went to its black "click to exit" end page: step back, report the end.
                control.gotoPreviousEffect()
                doc.after_end = True
                return True
        return False

    def cmd_previous(self, args):
        doc = self.doc(args)
        control = self.control(args)
        before = control.getCurrentSlideIndex()
        control.gotoPreviousEffect()
        if getattr(doc, 'after_end', False):
            # The step back from the end page leaves one phantom step: the first "previous" after it
            # does nothing visible (LibreOffice 26.2). Only then, take one more step.
            doc.after_end = False
            time.sleep(0.05)
            if control.getCurrentSlideIndex() == before:
                control.gotoPreviousEffect()
        return False

    def cmd_blank(self, args):
        self.control(args).blankScreen(0)
        return True

    def cmd_unblank(self, args):
        self.control(args).resume()
        return True

    def cmd_is_blank(self, args):
        doc = self.doc(args)
        if doc.control is None:
            return False
        return bool(doc.control.isRunning() and doc.control.isPaused())

    def cmd_texts(self, args):
        pages = self.doc(args).component.getDrawPages()
        result = []
        for index in range(pages.getCount()):
            page = pages.getByIndex(index)
            title, texts = '', []
            for shape_index in range(page.getCount()):
                shape = page.getByIndex(shape_index)
                if not shape.supportsService('com.sun.star.drawing.Text'):
                    continue
                text = shape.getString()
                if shape.getShapeType() == 'com.sun.star.presentation.TitleTextShape':
                    title = text.replace('\r', ' ').replace('\n', ' ').strip()
                elif text.strip():
                    texts.append(text)
            notes = []
            notes_page = page.getNotesPage()
            for shape_index in range(notes_page.getCount()):
                shape = notes_page.getByIndex(shape_index)
                if shape.getShapeType() == 'com.sun.star.presentation.NotesShape':
                    notes.append(shape.getString())
            result.append({'title': title, 'text': '\n'.join(texts), 'notes': '\n'.join(notes)})
        return result

    def cmd_thumbnails(self, args):
        """
        Export every slide as <folder>/<prefix><n>.png (n from 1).

        Uses GraphicExportFilter per page instead of storeToURL('impress_png_Export') with
        setCurrentPage(): switching the document's current page left the slide show ignoring
        gotoNextEffect() afterwards (LibreOffice 26.2.4), so "next" never advanced.
        """
        component = self.doc(args).component
        folder = args['folder']
        prefix = args.get('prefix', 'slide')
        width = int(args.get('width', 640))
        height = int(args.get('height', 360))
        os.makedirs(folder, exist_ok=True)
        filter_data = uno.Any('[]com.sun.star.beans.PropertyValue',
                              (prop('PixelWidth', width), prop('PixelHeight', height)))
        pages = component.getDrawPages()
        files = []
        for index in range(pages.getCount()):
            target = os.path.join(folder, '{}{}.png'.format(prefix, index + 1))
            exporter = self.context.ServiceManager.createInstanceWithContext(
                'com.sun.star.drawing.GraphicExportFilter', self.context)
            exporter.setSourceDocument(pages.getByIndex(index))
            exporter.filter((prop('URL', file_url(target)), prop('MediaType', 'image/png'),
                             prop('FilterData', filter_data)))
            files.append(target)
        return files

    def cmd_quit(self, args):
        return True

    def dispatch(self, request):
        command = request.get('cmd')
        handler = getattr(self, 'cmd_' + str(command), None)
        if handler is None:
            raise BridgeError('unknown command {}'.format(command))
        with self.lock:
            if command not in ('quit', 'has_doc') and not self.alive():
                self.restart()
            try:
                return handler(request)
            except Exception as error:
                if command == 'quit' or not is_dead_connection(error, self):
                    raise
            # LibreOffice died during the call: restart it, retry commands that do not depend on a
            # document that was open in the old instance.
            self.restart()
            if command in RETRY_AFTER_RESTART:
                return handler(request)
            raise BridgeError('LibreOffice crashed and was restarted; the presentation must be loaded again')


START_SETTLE = 0.6     # seconds
RETRY_AFTER_RESTART = ('version', 'load')


def is_dead_connection(error, bridge):
    """A UNO error that means soffice is gone (crash), not a normal command failure."""
    name = type(error).__name__
    if name == 'DisposedException' or 'URP bridge' in str(error) or 'disposed' in str(error).lower():
        return True
    return name.endswith('RuntimeException') and not bridge.alive()


def kill_tree(process):
    try:
        if os.name == 'nt':
            subprocess.call(['taskkill', '/F', '/T', '/PID', str(process.pid)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=0x08000000)
        else:
            process.kill()
    except Exception:
        pass


def serve(bridge, server_sock):
    """Serve exactly one OpenLP connection; return when it closes or sends quit."""
    server_sock.settimeout(120)
    try:
        conn, _ = server_sock.accept()
    except socket.timeout:
        log('nobody connected')
        return
    conn.settimeout(None)
    reader = conn.makefile('r', encoding='utf-8', newline='\n')
    writer = conn.makefile('w', encoding='utf-8', newline='\n')
    for line in reader:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        response = {'id': request.get('id')}
        try:
            response['result'] = bridge.dispatch(request)
            response['ok'] = True
        except Exception as error:
            log('command {} failed: {}'.format(request.get('cmd'), traceback.format_exc()))
            response['ok'] = False
            response['error'] = '{}: {}'.format(type(error).__name__, error)
        writer.write(json.dumps(response) + '\n')
        writer.flush()
        if request.get('cmd') == 'quit':
            break
    try:
        conn.close()
    except OSError:
        pass


def watch_stdin(bridge):
    """Quit when OpenLP goes away (our stdin pipe closes)."""
    try:
        while sys.stdin.read(1):
            pass
    except Exception:
        pass
    log('stdin closed; quitting')
    bridge.quit()
    os._exit(0)


def main():
    global LOG
    parser = argparse.ArgumentParser()
    parser.add_argument('--soffice', required=True)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--log')
    parser.add_argument('--no-stdin-watch', action='store_true')
    options = parser.parse_args()
    if options.log:
        try:
            os.makedirs(os.path.dirname(options.log), exist_ok=True)
            LOG = open(options.log, 'a', encoding='utf-8')
        except OSError:
            LOG = None
    bridge = Bridge(options.soffice, options.profile)
    try:
        bridge.start()
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.bind(('127.0.0.1', 0))
        server_sock.listen(1)
    except Exception as error:
        log(traceback.format_exc())
        sys.stdout.write('LOBRIDGE ERROR {}\n'.format(str(error).replace('\n', ' ')))
        sys.stdout.flush()
        bridge.quit()
        return 1
    if not options.no_stdin_watch:
        threading.Thread(target=watch_stdin, args=(bridge,), daemon=True).start()
    sys.stdout.write('LOBRIDGE PORT {}\n'.format(server_sock.getsockname()[1]))
    sys.stdout.flush()
    try:
        serve(bridge, server_sock)
    finally:
        bridge.quit()
        server_sock.close()
        log('bridge finished')
    return 0


if __name__ == '__main__':
    sys.exit(main())
