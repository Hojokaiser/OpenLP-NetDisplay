# Draft merge request (not posted)

**Title:** Network displays: use TVs and other displays on the local network as the live display

## What this does

OpenLP can now use a display on the local network as its live display: any TV with a web browser, a TV or mini PC
running a receiver app, or a projector with a network connection. A laptop with only its own screen can project
without a second monitor or a cable.

* **Discovery, not detection:** OpenLP finds receivers on the network (UDP announcements on port 4318, and receivers
  that connect). They appear as screens next to the physical ones in the first time wizard and in
  Settings → Screens. On a computer with one screen, the wizard chooses the first network display it finds.
* **Off-screen live display:** with a network display, the live `DisplayWindow` is drawn off-screen
  (`WA_DontShowOnScreen`) at the network display's size and streamed. Nothing covers the operator's screen.
  Physical screens behave as before.
* **Streaming:** text, images and themes are sent as live pictures. Videos are played by the receiver from the file
  and follow the clock of the QtMultimedia live player. Blank, theme and desktop work as usual.
* **Service cache:** receivers download the service ahead of time: words layers pre-drawn by OpenLP's own display
  code on a transparent background, theme backgrounds, images and media. While the service runs, a receiver that
  has an item gets only "item, slide".
* **Presentations:** on a network display PowerPoint/Impress slides are exported as pictures at the display's size
  and stepped through; no slide-show window opens. PDF/XPS work as before (they are images already).
* **Tablet controller** at `/tablet/`: a touch-first operator page (service, slides with big previous/next,
  show/blank/theme/desktop, video transport, search with add/live) with light, dark and high-contrast themes. It
  uses API v2; two endpoints were added: `POST /api/v2/media/seek` and `GET /api/v2/media/status`.
* **Documented receiver protocol** (`NETWORK_DISPLAYS.md`), versioned and device-agnostic, with optional
  capabilities (device, size, codecs, audio, cache, modes), so third parties can write receivers. A `stream` mode is
  reserved for displays that can only play a video stream.

## Changes to existing code

* `ScreenList`: `NetworkScreen`, `physical_screens`, `network_screens`, `physical_count`, `add_network_screen()`,
  `set_network_screen_offline()`, `screen_settings_dict()`. `find_new_display_screen()` prefers a second physical
  screen, then a network display, then the primary screen.
* "Is there a second monitor?" now uses `ScreenList().physical_count` instead of `len(ScreenList())` (display
  window, alerts, PowerPoint, Impress, macOS LibreOffice).
* `ScreenSelectionWidget`: lists network displays live (`network_screens_changed`), keeps the selection on refresh,
  identifies network displays on the display itself, and shows how to add one. Screens tab: a *Displays on the
  network* group.
* `MediaBase.set_visible()`: on a network display the live video widget is not shown and is muted (setting).
* `SlideController`: the live preview of a network display is captured from its window; new
  `mediacontroller_live_seek` signal.
* Presentations: `PresentationDocument.export_slide_images()` (PowerPoint and Impress implement it), and a network
  mode in the message listener's `Controller`.
* New settings: `core/network displays enabled`, `core/network display port`, `core/network display name`,
  `core/network display server id`, `core/network display mirror`, `core/network display local audio`,
  `core/network display jpeg quality`, `core/network display caching`.

## Testing

* `pytest`: 2604 passed, 0 failed (Windows 11, Python 3.12, PySide6 6.10.3, offscreen). `flake8`: clean.
* New tests: network screens, server/protocol (including protocol 1 compatibility and UDP discovery), manager,
  watcher (QtMultimedia clock), presentations network mode, media seek/status, tablet routes.
* Manual run (`tests/live/run_netdisplay_live.py --one-screen --media ...`) with a browser tab as the TV:
  * The wizard listed the TV and chose it on a one-screen computer.
  * The live display ran off-screen at 1920×1080.
  * A custom slide, an image and a video were cached by the TV and shown from its cache.
  * The video played and followed play, pause and seek (paused 42 ms apart).
  * A PDF stepped through its slides, and Blank went black.
  * The tablet page controlled all of it.
* Not tested: PowerPoint and Impress exporters with the real applications, macOS, Linux/Wayland, real TVs.

## Open questions for the team

* Default on or off for *Find displays on the network* (it opens TCP/UDP 4318, like the remote opens 4316/4317)?
* Should the tablet controller replace or live next to the downloadable web remote?
* Pairing/PIN for receivers?

🤖 Generated with [Claude Code](https://claude.com/claude-code)
