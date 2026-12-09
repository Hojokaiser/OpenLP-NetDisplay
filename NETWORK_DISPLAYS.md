# Network displays

OpenLP can use displays on the local network as its live display: a TV with a web browser, a TV or mini PC running a
receiver app, a kiosk computer, or a projector with a network connection. A laptop with only its own screen can
project without a second monitor or a video cable.

This document describes the design, the settings, the limits, and the **receiver protocol**, so that other
programs can be written as receivers (a Microsoft Store / WebView2 app, a Raspberry Pi kiosk, a projector's firmware).

## For users

* **First time wizard:** the *Displays* page lists the physical screens and every network display it finds while it
  is open. If this computer has only one screen, the first network display found is chosen as the display. The page
  also shows the address to open on a TV (for example `http://192.168.1.20:4318/`).
* **Settings → Screens:** network displays appear next to the physical screens, named `<name> (network)`, and can be
  chosen as the display. *Identify Screens* shows the name on the TV itself. *Custom geometry* sets the resolution the
  live display is drawn at; a network display has no position. The group **Displays on the network** has:
  * *Find displays on the network* (on by default): runs the receiver server (TCP and UDP port 4318).
  * *Name shown on the displays*: defaults to the computer's name.
  * *Also send the live display to every display on the network*: mirror a physical projector to the TVs.
  * *Let displays download the service ahead of time*: the service cache, see below.
  * *Play the sound of videos on this computer too*: off by default, because the TVs play the sound.
* **On a TV:** open `http://<OpenLP computer>:4318/` in the TV's browser, full screen. URL options: `?name=Hall`
  (name shown in OpenLP), `?muted=1`, `?nocache=1`, `?offset=120` (play video 120 ms later),
  `?host=ip:port` (another server than the page came from).
* **Tablet controller:** open `http://<OpenLP computer>:4316/tablet/` on a tablet or phone. It shows the service,
  the live item's slides with big *Previous*/*Next* buttons, Show/Blank/Theme/Desktop, video play/pause/stop/seek,
  and search with *Add* and *Live* for songs, Bibles and custom slides. The colours follow the system (light or
  dark) and can be switched to *High contrast*; `?theme=light|dark|contrast` picks one.

Windows asks once whether OpenLP may use the network. Allow it on private networks.

## Design

```
                 OpenLP (Qt 6)                                         network
 ┌───────────────────────────────────────────────┐
 │ ScreenList: physical screens + NetworkScreens  │◄── UDP 4318 announcements ── receivers
 │                                                │◄── WebSocket hello ───────── receivers
 │ live DisplayWindow ──(network display)──┐     │
 │   drawn off-screen (WA_DontShowOnScreen) │     │
 │                                          ▼     │
 │ LiveWatcher ── grabs the display ──► NetworkDisplayServer ──► JPEG/PNG frames
 │   follows the QtMultimedia player ─────────►   (HTTP + WebSocket ──► "video" state + clock
 │ ServiceSync + Prerenderer ── manifest ─────►    on port 4318)     ──► manifest, "cached" state
 └───────────────────────────────────────────────┘                 ──► files (Range, paced)
```

* `openlp/core/display/screens.py`: `NetworkScreen` is a `Screen` with `is_network = True`, a receiver id, a name
  and a size, and `display_geometry` at (0, 0). `ScreenList` keeps physical screens first and network screens after
  them. `physical_count` replaces `len(ScreenList())` wherever OpenLP asks "is there a second monitor?" (display
  window, alerts, PowerPoint/Impress/macOS LibreOffice). Network screens are saved in `core/screens` only when they
  are the display or have a chosen size, and a saved network display is restored at start-up even while it is
  switched off. A TV that comes or goes never rebuilds the live display: that raises `network_screens_changed`,
  not `config_screen_changed`.
* `openlp/core/display/window.py`: when the display screen is a network screen, the live `DisplayWindow` is
  shown with `WA_DontShowOnScreen`: the web engine draws it at the network display's size and nothing appears on
  this computer's screens. Physical screens behave exactly as before.
* `openlp/core/display/network/manager.py`: `NetworkDisplayManager` (Registry: `network_display_manager`) starts
  before the first time wizard. It runs the server, turns announcements and connected receivers into network
  screens, and starts streaming when the display is a network screen or mirroring is on.
* `openlp/core/display/network/server.py`: a dependency-free HTTP/1.1 + WebSocket server. Each receiver has its own
  writer thread and queue, so a slow TV never blocks OpenLP. Frames are coalesced. Media files are served with
  `Range` support, and cache downloads (`?prefetch=1`) are paced to 4 MB/s.
* `openlp/core/display/network/watcher.py`: every 40 ms it looks at the live controller. On a change it grabs the
  live display (at 40/200/650/1300 ms, to catch transitions) and sends JPEG, or PNG with alpha over a video
  background. For media items it sends the file URL and forwards the clock of OpenLP's QtMultimedia live player.
  "Playing" is only published once the player's time moves.
* `openlp/core/display/network/servicesync.py` and `prerender.py`: every 1.5 s the service is turned into a
  manifest. Text items are drawn ahead with OpenLP's own display code in a hidden window: one words layer per slide
  on a transparent background, plus one background picture per theme (or the theme's video file). Image items and
  media files are listed as files. Receivers download in service order and report what they have; a receiver that
  has the live item gets only "item X, slide Y".
* Presentations (`openlp/plugins/presentations/lib/networkslides.py`): on a network display PowerPoint/Impress do
  not start a slide show. The slides are exported as pictures at the display's size
  (`PresentationDocument.export_slide_images`: PowerPoint `Slide.Export`, Impress `GraphicExportFilter`; other
  controllers fall back to the thumbnails). The pictures are shown in OpenLP's own live display, and the next and
  previous buttons step through them. PDF and XPS already become image items and need nothing special.
* Media on a network display: the video widget is never shown on this computer and its sound is muted unless
  *Play the sound of videos on this computer too* is on.
* Tablet controller: `openlp/core/api/tablet/` (static files served at `/tablet/`). It uses API v2 and the state
  websocket. Two endpoints were added: `POST /api/v2/media/seek {"position": ms}` and
  `GET /api/v2/media/status`.

## Receiver protocol (shared)

The protocol is shared by this OpenLP and the OpenLP 3.1 *receiver* plugin, so one receiver (the web page in
`openlp/core/display/network/html/`, the Android TV app, future apps) works with both unchanged. **Version 1** is
the plugin's protocol. **Version 2** only adds optional fields and new message types: receivers and servers ignore
what they do not know.

### Discovery (UDP port 4318)

OpenLP broadcasts to `255.255.255.255:4318` every 2 s:

```json
{"app": "openlp-receiver", "name": "Church laptop", "port": 4318, "role": "server", "id": "3f9c..."}
```

`app`, `name` and `port` are version 1. `role` and `id` (a stable id of this OpenLP) are optional additions.
**Receivers must ignore datagrams whose `role` is not `server` (or missing)**, including the announcements of other
receivers.

A receiver may announce itself to the same port, so OpenLP lists it before it connects (version 2):

```json
{"app": "openlp-receiver", "role": "display", "id": "pi-foyer-01", "name": "Foyer",
 "width": 1920, "height": 1080, "device": "kiosk"}
```

`id` is required and must stay the same across restarts (OpenLP remembers the display by it). Everything else is
optional. `"app": "openlp-display"` is accepted as well. A receiver that is not connected is forgotten 10 s after
its last announcement.

### Connection

The receiver connects to `ws://<server>:<port>/ws`. Plain HTTP on the same port serves the receiver page (`/`),
`/status.json`, `/media/<token>/<name>` (files, `Range` supported, `?prefetch=1` = paced download) and
`/asset/<id>.png` (pre-drawn layers, immutable).

| Message | Direction | Version | Content |
| --- | --- | --- | --- |
| `hello` | server → receiver | 1 (+2) | `app`, `name`, `version: 1`, `server_time` (ms); v2 adds `protocol: 2` |
| `hello` | receiver → server | 1 (+2) | `ua`, `name`; v2 adds `protocol`, `id`, `role: "display"`, `width`, `height`, `capabilities` |
| `state` | server → receiver | 1 | `mode` (`black`, `frame`, `video`, `cached`), `video` (`url`, `playing`, `position` s, `rate`, `loop`), `background` (`url` of a video to loop behind pictures), `cached` (`id`, `slide`), `server_time` |
| `frame` | server → receiver | 1 | `frame_id`, `mime`, `size`, followed by one binary message with the JPEG/PNG |
| `sync` | server → receiver | 1 | media clock: `position` (s), `playing`, `rate`, `server_time` (ms); every 500 ms and on every jump |
| `ping` / `pong` | both | 1 | `{"type": "ping", "t": <receiver ms>}` → `client_time`, `server_time`, `server_send`; used to map clocks |
| `manifest` | server → receiver | 1 | the service for caching: `size`, `version`, `items` (`id`, `kind`: `text`/`images`/`media`/`live`, `slides`, `background`, `images`, `url`, `pending`) |
| `cache` | receiver → server | 1 | `ready` (item ids fully cached), `progress` |
| `identify` | server → receiver | 2 | `text`: show it large for a few seconds |
| `state.power` | server → receiver | 2 | optional, with mode `black`: `paused` (show "Paused by OpenLP", OpenLP sends nothing until resumed) or `standby` (black, let the device sleep; an app may switch the screen off). Absent = on |

Capabilities (version 2, all optional):

```json
{"device": "browser|androidtv|windows|kiosk|projector", "mac": "a4:5e:60:12:34:56", "width": 3840, "height": 2160,
 "codecs": ["h264", "hevc", "vp9", "av1"], "audio": true, "cache": true,
 "modes": ["black", "frame", "video", "cached"]}
```

`mac` lets OpenLP send a Wake-on-LAN packet when the display is switched on from the Projector/Smart TV Controller.

**Receiver apps:** the Android TV app (1.1.0 and later) opens the page with `?device=androidtv&name=<TV name>&id=<stable
id>` and offers `window.OpenLPReceiverApp.setKeepScreenOn(bool)`, which the page calls when OpenLP puts the display in
standby (false) or wakes it (true). Other apps (a Windows/WebView2 app, a kiosk) can offer the same object. Apps must
ignore UDP datagrams whose `role` is not `server`.

OpenLP chooses the delivery per receiver (`server.delivery_mode`): `cached` if the receiver has the live item and
can cache, live pictures (`frame`) otherwise, file playback (`video`) when it can play files. A receiver without
`video` in `modes` gets pictures, and one without `frame` gets `black`. A protocol 1 receiver (no capabilities) can
do everything, as before.

**Reserved for later:** `stream` mode (a video stream such as HLS or RTSP for displays that cannot run the receiver
page, e.g. projectors that only play a stream). Receivers would announce `"modes": ["stream"]`. OpenLP does not
produce it yet; nothing in the protocol depends on a page or a browser.

## Limits

* All network displays show the same live output, drawn at the size of the network display that is the display.
  Other receivers scale it.
* Device and network streams (cameras, `networkstream:`) are not sent to network displays.
* Live pictures are one JPEG per change, not a video stream. Text, images and
  presentations look sharp; transitions arrive as a few pictures, and items in the cache show their own fades.
* Song background audio plays on this computer, not on the TVs.
* Presentations: tested here with PDF only. The PowerPoint and Impress exporters are written against their APIs and
  unit tested with mocks, but no PowerPoint or registered LibreOffice was available.
* Android TV app builds before 1.1.0 treat any `openlp-receiver` datagram as a server: update the app before
  receivers announce themselves over UDP (receivers that only connect over the WebSocket are not affected).
* No encryption or pairing: like OpenLP's remote, anyone on the network can open the receiver page and see the live
  output. *Find displays on the network* switches the server off.

## Tests

* `tests/openlp_core/display/test_network_screens.py`, `tests/openlp_core/display/network/` (server, protocol 1/2
  compatibility, delivery modes, UDP discovery, manager, watcher), `tests/openlp_plugins/presentations/test_networkslides.py`,
  `tests/openlp_core/ui/media/test_remote.py` (seek, status), `tests/openlp_core/api/test_main.py` (tablet).
* `tests/live/run_netdisplay_live.py` (not collected by pytest) runs the real start-up with a portable data folder,
  steps the first time wizard to the Displays page, waits for a network display, and then plays a scripted service.
  `--one-screen` pretends the computer has one screen and `--media <folder>` adds the test service.
