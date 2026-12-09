/*
 * OpenLP Receiver TV web app. GPL v3 or later.
 *
 * The whole service is cached on the TV ahead of time (manifest from OpenLP): pre-drawn words layers,
 * theme backgrounds, images and videos are downloaded in service order and kept in IndexedDB. While
 * the service runs OpenLP then only sends "show item X slide Y" ('cached' state); items that are not
 * cached yet are shown with live pictures from OpenLP as before.
 *
 * URL options:  ?muted=1   start muted (no "press OK" prompt)
 *               ?name=Lounge  name shown for this TV in OpenLP's TV Receiver settings
 *               ?nocache=1 do not cache (live pictures only)
 *               ?offset=ms shift video timing (positive = later, compensates TV display latency)
 *               ?host=ip:port connect to another server than the page origin
 *
 * The wire protocol is shared with the OpenLP 3.1 "receiver" plugin and the OpenLP network display fork; see
 * NETWORK_DISPLAYS.md. New fields are optional, so this page works with both servers.
 *
 * Plain ES2017 (no optional chaining) so older Android TV / Fire TV WebViews work.
 */
(function () {
  'use strict';

  var params = new URLSearchParams(window.location.search);
  var OPT_MUTED = params.get('muted') === '1';
  var OPT_OFFSET = (parseFloat(params.get('offset') || '0') || 0) / 1000;  // seconds
  var HOST = params.get('host') || window.location.host;
  var TV_NAME = params.get('name') || '';
  var CACHE_ENABLED = params.get('nocache') !== '1';
  var PROTOCOL_VERSION = 2;

  // A stable id for this receiver, kept in local storage (OpenLP remembers the display by it)
  function receiverId() {
    var id = params.get('id');
    try {
      id = id || window.localStorage.getItem('openlp-receiver-id');
      if (!id) {
        id = 'web-' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
      }
      window.localStorage.setItem('openlp-receiver-id', id);
    } catch (e) {
      id = id || 'web-' + Math.random().toString(36).slice(2, 10);
    }
    return id;
  }
  var RECEIVER_ID = receiverId();

  // What this receiver can do (optional "capabilities" of protocol version 2)
  function capabilities() {
    var probe = document.createElement('video');
    var codecs = [];
    var types = {h264: 'video/mp4; codecs="avc1.42E01E"', hevc: 'video/mp4; codecs="hvc1.1.6.L93.B0"',
                 vp9: 'video/webm; codecs="vp9"', av1: 'video/mp4; codecs="av01.0.05M.08"'};
    Object.keys(types).forEach(function (name) {
      if (probe.canPlayType && probe.canPlayType(types[name])) { codecs.push(name); }
    });
    var ratio = window.devicePixelRatio || 1;
    return {
      device: params.get('device') || 'browser',
      width: Math.round(window.screen.width * ratio),
      height: Math.round(window.screen.height * ratio),
      codecs: codecs,
      audio: !OPT_MUTED,
      cache: CACHE_ENABLED,
      modes: ['black', 'frame', 'video', 'cached']
    };
  }

  var SEEK_THRESHOLD = 0.6;   // s: drift above this is fixed by seeking
  var SEEK_LEAD = 0.15;       // s: first guess how far ahead to seek (grows if seeks are slower)
  var MAX_RATE_ADJUST = 0.06; // +-6 % playbackRate correction
  var DEAD_BAND = 0.008;      // s: no correction below this
  var RATE_GAIN = 1.0;        // fraction of drift corrected per second (clamped to +-6 %)

  var el = {
    stage: document.getElementById('stage'),
    bgImage: document.getElementById('bgimage'),
    bgVideos: [document.getElementById('background'), document.getElementById('background2')],
    prep: document.getElementById('prep'),
    background: document.getElementById('background'),
    frames: [document.getElementById('frame0'), document.getElementById('frame1')],
    media: document.getElementById('media'),
    black: document.getElementById('black'),
    sound: document.getElementById('sound'),
    status: document.getElementById('status')
  };

  var ws = null;
  var backoff = 500;
  var pendingFrame = null;         // frame header waiting for its binary payload
  var frontIndex = 0;              // which <img> is showing
  var frameUrls = [null, null];
  var latestFrameId = 0;
  var samples = [];                // clock samples {rtt, offset}
  var clockOffset = null;          // serverTime - performance.now(), ms
  var state = {mode: 'black', video: null, background: null, cached: null};
  var clock = null;                // {position, playing, rate, server_time}
  var lastSeekAt = 0;
  var seekLead = SEEK_LEAD;        // how far ahead the next seek aims
  var syncing = false;             // a "seek ahead, wait, start on time" is in progress
  var startTimer = null;
  var alignPending = false;        // a new video: seek once it can play
  var needsGesture = false;

  // Debug/test hook.
  var debug = window.receiver = {
    get state() { return state; },
    get clock() { return clock; },
    get clockOffset() { return clockOffset; },
    get frameId() { return latestFrameId; },
    get shownFrameId() { return shownFrameId; },
    drift: null,
    targetPosition: targetPosition,
    seeks: 0,
    get manifest() { return manifest; },
    get ready() { return Array.from(readyIds); },
    get cachedFiles() { return haveKeys.size; },
    get shownCached() { return shownCached; }
  };
  var shownFrameId = 0;

  function setStatus(text, ok) {
    el.status.textContent = text;
    el.status.className = ok ? 'ok' : '';
  }

  // ------------------------------------------------------------------ clock
  function serverNow() {
    return clockOffset === null ? null : performance.now() + clockOffset;
  }

  function addSample(msg) {
    var t1 = performance.now();
    var t0 = msg.client_time;
    if (typeof t0 !== 'number') { return; }
    var recv = msg.server_time;
    var send = typeof msg.server_send === 'number' ? msg.server_send : recv;
    var rtt = (t1 - t0) - (send - recv);
    var offset = ((recv - t0) + (send - t1)) / 2;
    samples.push({rtt: rtt, offset: offset});
    if (samples.length > 10) { samples.shift(); }
    var best = samples[0];
    for (var i = 1; i < samples.length; i++) {
      if (samples[i].rtt < best.rtt) { best = samples[i]; }
    }
    clockOffset = best.offset;
  }

  var pingCount = 0;
  function ping() {
    if (ws && ws.readyState === 1) {
      ws.send(JSON.stringify({type: 'ping', t: performance.now()}));
      pingCount++;
    }
  }

  // Media position the TV should be at right now (seconds), or null.
  function targetPosition() {
    if (!clock) { return null; }
    var now = serverNow();
    var position = clock.position;
    if (clock.playing && now !== null) {
      position += (now - clock.server_time) / 1000 * clock.rate;
    }
    return position - OPT_OFFSET;
  }

  // ------------------------------------------------------------------ frames
  function showFrame(header, data) {
    var id = header.frame_id;
    latestFrameId = Math.max(latestFrameId, id);
    var blob = new Blob([data], {type: header.mime || 'image/jpeg'});
    var url = URL.createObjectURL(blob);
    var backIndex = 1 - frontIndex;
    var back = el.frames[backIndex];
    back.src = url;
    var done = function () {
      if (id < latestFrameId) {        // a newer frame arrived while decoding
        URL.revokeObjectURL(url);
        return;
      }
      back.classList.add('visible');
      el.frames[frontIndex].classList.remove('visible');
      if (frameUrls[frontIndex]) { URL.revokeObjectURL(frameUrls[frontIndex]); }
      frameUrls[backIndex] = url;
      frontIndex = backIndex;
      shownFrameId = id;
    };
    if (back.decode) {
      back.decode().then(done, done);
    } else {
      back.onload = done;
    }
  }

  // ------------------------------------------------------------------ cache store (IndexedDB)
  // IndexedDB works on plain http:// pages (Cache Storage needs https), and in Android TV WebViews.
  var store = (function () {
    var memory = new Map();          // fallback when IndexedDB is unavailable (private mode)
    var dbPromise = null;
    function db() {
      if (!dbPromise) {
        dbPromise = new Promise(function (resolve) {
          if (!window.indexedDB) { resolve(null); return; }
          var request;
          try { request = indexedDB.open('openlp-receiver', 1); } catch (e) { resolve(null); return; }
          request.onupgradeneeded = function () { request.result.createObjectStore('files'); };
          request.onsuccess = function () { resolve(request.result); };
          request.onerror = function () { resolve(null); };
        });
      }
      return dbPromise;
    }
    function request(mode, action) {
      return db().then(function (database) {
        if (!database) { return action(null); }
        return new Promise(function (resolve, reject) {
          var tx = database.transaction('files', mode);
          var req = action(tx.objectStore('files'));
          tx.oncomplete = function () { resolve(req ? req.result : undefined); };
          tx.onerror = tx.onabort = function () { reject(tx.error); };
        });
      });
    }
    return {
      get: function (key) {
        return request('readonly', function (os) { return os ? os.get(key) : {result: memory.get(key)}; });
      },
      put: function (key, blob) {
        return request('readwrite', function (os) {
          if (os) { return os.put(blob, key); }
          memory.set(key, blob);
          return null;
        });
      },
      remove: function (key) {
        return request('readwrite', function (os) {
          if (os) { return os['delete'](key); }
          memory['delete'](key);
          return null;
        });
      },
      keys: function () {
        return request('readonly', function (os) {
          return os ? os.getAllKeys() : {result: Array.from(memory.keys())};
        });
      }
    };
  })();

  var manifest = null;               // the service, from OpenLP
  var byId = {};                     // manifest entry id -> entry
  var haveKeys = new Set();          // file keys (server paths) stored on this TV
  var readyIds = new Set();          // entry ids with every file stored
  var objectUrls = new Map();        // file key -> blob: URL (kept for the session)
  var downloading = false;
  var failedKeys = {};
  var storageFull = false;
  var shownCached = null;
  var layerToken = 0;
  var bgActive = 0;                  // which background <video> is in front

  function entryFiles(entry) {
    if (entry.kind === 'text') {
      if (!entry.slides) { return null; }               // still being drawn by OpenLP
      var files = entry.slides.slice();
      if (entry.background && entry.background.url) { files.unshift(entry.background.url); }
      return files;
    }
    if (entry.kind === 'images') { return entry.images.slice(); }
    if (entry.kind === 'media') { return [entry.url]; }
    return [];
  }

  function isReady(entry) {
    var files = entryFiles(entry);
    if (!files || entry.kind === 'live') { return false; }
    for (var i = 0; i < files.length; i++) {
      if (!haveKeys.has(files[i])) { return false; }
    }
    return true;
  }

  // Items in the order they will be needed: from the live item to the end, then the rest.
  function orderedEntries() {
    if (!manifest) { return []; }
    var items = manifest.items;
    var start = 0;
    if (state.cached) {
      for (var i = 0; i < items.length; i++) { if (items[i].id === state.cached.id) { start = i; break; } }
    }
    return items.slice(start).concat(items.slice(0, start));
  }

  function nextMissing() {
    var entries = orderedEntries();
    for (var i = 0; i < entries.length; i++) {
      var files = entryFiles(entries[i]) || [];
      for (var j = 0; j < files.length; j++) {
        var key = files[j];
        if (!haveKeys.has(key) && (failedKeys[key] || 0) < 3) { return key; }
      }
    }
    return null;
  }

  function updateReady() {
    var ids = new Set();
    if (manifest) {
      manifest.items.forEach(function (entry) { if (isReady(entry)) { ids.add(entry.id); } });
    }
    var changed = ids.size !== readyIds.size;
    ids.forEach(function (id) { if (!readyIds.has(id)) { changed = true; } });
    readyIds = ids;
    return changed;
  }

  var lastReport = 0;
  function reportCache(force) {
    if (!manifest) { return; }
    var total = 0;
    var done = 0;
    manifest.items.forEach(function (entry) {
      (entryFiles(entry) || []).forEach(function (key) { total++; if (haveKeys.has(key)) { done++; } });
    });
    var cacheable = manifest.items.filter(function (e) { return e.kind !== 'live'; }).length;
    showPreparation(readyIds.size, cacheable);
    if (!ws || ws.readyState !== 1) { return; }
    var now = performance.now();
    if (!force && now - lastReport < 1000) { return; }
    lastReport = now;
    ws.send(JSON.stringify({type: 'cache', ready: Array.from(readyIds), progress: {
      items_ready: readyIds.size, items_total: cacheable, files_done: done, files_total: total,
      storage_full: storageFull, enabled: CACHE_ENABLED}}));
  }

  function showPreparation(readyCount, total) {
    if (!CACHE_ENABLED || total === 0 || (readyCount >= total && !storageFull)) {
      el.prep.classList.add('hidden');
      return;
    }
    el.prep.textContent = storageFull ? 'TV storage full – some items are shown live' :
      'Preparing service … ' + readyCount + ' of ' + total;
    el.prep.classList.remove('hidden');
  }

  function purgeUnused() {
    // Make room: drop stored files that the current service does not use.
    var used = new Set();
    if (manifest) {
      manifest.items.forEach(function (entry) {
        (entryFiles(entry) || []).forEach(function (k) { used.add(k); });
      });
    }
    var victims = Array.from(haveKeys).filter(function (k) { return !used.has(k); });
    return Promise.all(victims.map(function (key) {
      haveKeys['delete'](key);
      if (objectUrls.has(key)) { URL.revokeObjectURL(objectUrls.get(key)); objectUrls['delete'](key); }
      return store.remove(key);
    })).then(function () { return victims.length; });
  }

  function downloadLoop() {
    if (downloading || !CACHE_ENABLED || storageFull || !manifest) { return; }
    // Do not compete with a video that is streaming live from OpenLP right now.
    if (state.mode === 'video' && el.media.dataset.source === 'network' && !el.media.paused) {
      setTimeout(downloadLoop, 2000);
      return;
    }
    var key = nextMissing();
    if (!key) { return; }
    downloading = true;
    fetch(absoluteUrl(key) + (key.indexOf('?') < 0 ? '?' : '&') + 'prefetch=1').then(function (response) {
      if (!response.ok) { throw new Error('HTTP ' + response.status); }
      return response.blob();
    }).then(function (blob) {
      return store.put(key, blob).catch(function (error) {
        if (error && error.name === 'QuotaExceededError') {
          return purgeUnused().then(function (freed) {
            if (!freed) { storageFull = true; throw error; }
            return store.put(key, blob);
          });
        }
        throw error;
      });
    }).then(function () {
      haveKeys.add(key);
      if (updateReady()) {
        reportCache(true);
        prepareNext();
      } else {
        reportCache(false);
      }
    }).catch(function () {
      failedKeys[key] = (failedKeys[key] || 0) + 1;
      reportCache(true);
    }).then(function () {
      downloading = false;
      setTimeout(downloadLoop, failedKeys[key] ? 1500 : 0);
    });
  }

  function objectUrl(key) {
    if (objectUrls.has(key)) { return Promise.resolve(objectUrls.get(key)); }
    return store.get(key).then(function (blob) {
      if (!blob) { return null; }
      if (objectUrls.has(key)) { return objectUrls.get(key); }
      var url = URL.createObjectURL(blob);
      objectUrls.set(key, url);
      return url;
    }, function () { return null; });
  }

  function onManifest(m) {
    manifest = m;
    byId = {};
    m.items.forEach(function (entry) { byId[entry.id] = entry; });
    failedKeys = {};
    updateReady();
    reportCache(true);
    downloadLoop();
    prepareNext();
  }

  // ------------------------------------------------------------------ cached display (layers)
  function setStageColor(color) {
    el.stage.style.backgroundColor = color || '#000';
  }

  function showBackground(background) {
    // background: {kind: 'image'|'video'|'none', url, color} from the manifest.
    var kind = background ? background.kind : 'none';
    if (kind === 'image') {
      objectUrl(background.url).then(function (url) {
        if (!url) { return; }
        if (el.bgImage.getAttribute('src') !== url) { el.bgImage.src = url; }
        el.bgImage.classList.add('visible');
        hideBackgroundVideos();
      });
      return;
    }
    el.bgImage.classList.remove('visible');
    if (kind === 'video') {
      showBackgroundVideo(background.url);
    } else {
      hideBackgroundVideos();
    }
    setStageColor(background && background.color);
  }

  function hideBackgroundVideos() {
    el.bgVideos.forEach(function (video) {
      video.classList.remove('visible');
      if (!video.paused) { video.pause(); }
    });
  }

  function videoSource(key) {
    // The stored file if this TV has it, otherwise straight from OpenLP.
    if (haveKeys.has(key)) {
      return objectUrl(key).then(function (url) { return url || absoluteUrl(key); });
    }
    return Promise.resolve(absoluteUrl(key));
  }

  function showBackgroundVideo(key) {
    var front = el.bgVideos[bgActive];
    var back = el.bgVideos[1 - bgActive];
    if (front.dataset.key === key) {
      front.classList.add('visible');
      tryPlay(front);
      return;
    }
    var swap = function () {
      // The next background is already loaded in the back element: cross-fade, no black gap.
      tryPlay(back);
      back.classList.add('visible');
      front.classList.remove('visible');
      setTimeout(function () { front.pause(); }, 600);
      bgActive = 1 - bgActive;
    };
    if (back.dataset.key === key) { swap(); return; }
    videoSource(key).then(function (url) {
      back.dataset.key = key;
      back.src = url;
      swap();
    });
  }

  function prepareBackgroundVideo(key) {
    var back = el.bgVideos[1 - bgActive];
    if (el.bgVideos[bgActive].dataset.key === key || back.dataset.key === key) { return; }
    videoSource(key).then(function (url) {
      back.dataset.key = key;
      back.preload = 'auto';
      back.src = url;            // loads paused on its first frame, ready to cross-fade
    });
  }

  function showLayer(key, token) {
    return objectUrl(key).then(function (url) {
      if (!url || token !== layerToken) { return; }
      var backIndex = 1 - frontIndex;
      var back = el.frames[backIndex];
      if (frameUrls[backIndex]) { URL.revokeObjectURL(frameUrls[backIndex]); }
      frameUrls[backIndex] = null;       // cache blob URLs are kept for the session, never revoked
      back.src = url;
      var done = function () {
        if (token !== layerToken) { return; }
        back.classList.add('visible');
        el.frames[frontIndex].classList.remove('visible');
        frontIndex = backIndex;
      };
      if (back.decode) { back.decode().then(done, done); } else { back.onload = done; }
    });
  }

  function showCached(cached) {
    var entry = cached && byId[cached.id];
    if (!entry || !readyIds.has(entry.id)) {
      // OpenLP thinks this TV has the item but it does not (storage cleared?): report again so
      // OpenLP switches this TV back to live pictures.
      readyIds['delete'](cached && cached.id);
      reportCache(true);
      return;
    }
    layerToken++;
    shownCached = {id: entry.id, slide: cached.slide};
    if (entry.kind === 'text') {
      showBackground(entry.background);
      var index = Math.max(0, Math.min(entry.slides.length - 1, cached.slide || 0));
      showLayer(entry.slides[index], layerToken);
      decodeAhead(entry.slides[index + 1]);
    } else if (entry.kind === 'images') {
      showBackground({kind: 'none', color: entry.color});
      var i = Math.max(0, Math.min(entry.images.length - 1, cached.slide || 0));
      showLayer(entry.images[i], layerToken);
      decodeAhead(entry.images[i + 1]);
    }
    prepareNext();
  }

  function decodeAhead(key) {
    if (!key || !haveKeys.has(key)) { return; }
    objectUrl(key).then(function (url) {
      if (!url) { return; }
      var image = new Image();
      image.src = url;
      if (image.decode) { image.decode().catch(function () {}); }
    });
  }

  function prepareNext() {
    // Get the item after the live one ready: its background video loaded, its first picture decoded.
    if (!manifest || !state.cached) { return; }
    var items = manifest.items;
    for (var i = 0; i < items.length; i++) {
      if (items[i].id !== state.cached.id) { continue; }
      var next = items[i + 1];
      if (!next || !readyIds.has(next.id)) { return; }
      if (next.kind === 'text') {
        if (next.background && next.background.kind === 'video') {
          prepareBackgroundVideo(next.background.url);
        }
        decodeAhead(next.slides[0]);
      } else if (next.kind === 'images') {
        decodeAhead(next.images[0]);
      }
      return;
    }
  }

  // ------------------------------------------------------------------ media
  function tryPlay(video) {
    var promise = video.play();
    if (promise && promise.catch) {
      promise.catch(function (error) {
        if (error && error.name === 'NotAllowedError' && !video.muted) {
          // Autoplay with sound blocked: play muted and ask for a key press.
          video.muted = true;
          needsGesture = true;
          el.sound.classList.remove('hidden');
          video.play().catch(function () {});
        }
      });
    }
  }

  function enableSound() {
    if (!needsGesture) { return; }
    needsGesture = false;
    el.sound.classList.add('hidden');
    el.media.muted = OPT_MUTED;
    if (state.mode === 'video' && clock && clock.playing) { tryPlay(el.media); }
  }
  document.addEventListener('keydown', enableSound);
  document.addEventListener('click', enableSound);
  document.addEventListener('touchstart', enableSound);

  function absoluteUrl(path) {
    return path ? 'http://' + HOST + path : '';
  }

  // Protocol 2: OpenLP can pause this display ("Disconnect") or put it in standby. Both come with mode 'black'.
  var power = 'on';
  function applyPower(newPower) {
    newPower = newPower || 'on';
    if (newPower === power) { return; }
    power = newPower;
    var box = document.getElementById('power');
    if (!box) {
      box = document.createElement('div');
      box.id = 'power';
      el.stage.appendChild(box);
    }
    if (power === 'paused') {
      box.textContent = 'Paused by OpenLP';
      box.className = 'shown';
    } else {
      box.className = '';
    }
    if (power === 'standby') {
      // Let the device sleep: stop keeping the screen on (an app may switch the screen off here)
      if (wakeLock) { wakeLock.release().catch(function () {}); wakeLock = null; }
      document.documentElement.classList.add('standby');
    } else {
      document.documentElement.classList.remove('standby');
      requestWakeLock();
    }
    // The Android TV app keeps the screen on itself: tell it (other browsers do not have this bridge)
    if (window.OpenLPReceiverApp && window.OpenLPReceiverApp.setKeepScreenOn) {
      try { window.OpenLPReceiverApp.setKeepScreenOn(power !== 'standby'); } catch (e) { /* older app */ }
    }
  }

  function applyState(msg) {
    applyPower(msg.power);
    state = {mode: msg.mode, video: msg.video || null, background: msg.background || null,
             cached: msg.cached || null};
    if (msg.video) {
      clock = {position: msg.video.position || 0, playing: !!msg.video.playing, rate: msg.video.rate || 1,
               server_time: msg.server_time};
    } else {
      clock = null;
    }
    if (state.mode === 'cached') {
      // Shown from this TV's own cache: OpenLP sends no pictures for it.
      showCached(state.cached);
    } else {
      shownCached = null;
      layerToken++;
      el.bgImage.classList.remove('visible');
      if (state.mode === 'frame' && state.background) {
        // Live pictures (transparent PNG) over a theme video background that loops here.
        showBackgroundVideo(state.background.url);
      } else {
        hideBackgroundVideos();
      }
      setStageColor('#000');
    }
    // Media item.
    if (state.mode === 'video' && state.video) {
      var key = state.video.url;
      if (el.media.dataset.key !== key) {
        el.media.dataset.key = key;
        el.media.dataset.source = haveKeys.has(key) ? 'cache' : 'network';
        videoSource(key).then(function (url) {
          if (el.media.dataset.key !== key) { return; }
          el.media.src = url;
          el.media.currentTime = Math.max(0, targetPosition() || 0);
          alignPending = true;
          correct();
        });
      }
      el.media.loop = !!state.video.loop;
      el.media.muted = OPT_MUTED || needsGesture;
      el.media.classList.remove('hidden');
      el.frames.forEach(function (f) { f.classList.add('hidden'); });
      correct();
    } else {
      cancelTimedStart();
      el.media.pause();
      if (el.media.getAttribute('src')) {
        el.media.removeAttribute('src');
        delete el.media.dataset.key;
        el.media.load();
      }
      el.media.classList.add('hidden');
      el.frames.forEach(function (f) { f.classList.remove('hidden'); });
    }
    if (state.mode === 'black') {
      el.black.classList.remove('off');
    } else {
      el.black.classList.add('off');
    }
    downloadLoop();
  }

  function applySync(msg) {
    clock = {position: msg.position, playing: !!msg.playing, rate: msg.rate || 1, server_time: msg.server_time};
    correct();
  }

  // Keep the <video> on the OpenLP clock.
  function correct() {
    var video = el.media;
    if (state.mode !== 'video' || !clock || !video.getAttribute('src')) { return; }
    var target = targetPosition();
    if (target === null) { return; }
    if (!clock.playing) {
      cancelTimedStart();
      if (!video.paused) { video.pause(); }
      if (Math.abs(video.currentTime - target) > 0.05 && !video.seeking) {
        video.currentTime = Math.max(0, target);
      }
      video.playbackRate = clock.rate;
      debug.drift = video.currentTime - target;
      return;
    }
    if (syncing) { return; }
    if (video.paused && !alignPending) { tryPlay(video); }
    if (video.readyState < 2 || video.seeking) { return; }
    if (video.duration && video.loop && target > video.duration) {
      target = target % video.duration;
    }
    var drift = video.currentTime - target;
    debug.drift = drift;
    var now = performance.now();
    // Align once when a new video becomes playable (it starts late while buffering), and
    // whenever the drift is too large for rate correction.
    if (alignPending || Math.abs(drift) > SEEK_THRESHOLD) {
      if (alignPending || now - lastSeekAt > 1000) {
        alignPending = false;
        seekTo(video, target);
      }
      return;
    }
    if (Math.abs(drift) < DEAD_BAND) {
      video.playbackRate = clock.rate;
      return;
    }
    var adjust = Math.max(-MAX_RATE_ADJUST, Math.min(MAX_RATE_ADJUST, -drift * RATE_GAIN));
    video.playbackRate = clock.rate * (1 + adjust);
  }
  // Seek AHEAD of OpenLP while paused, wait until that frame is decoded and enough is buffered, then
  // start playing exactly when OpenLP's clock reaches it. How long a seek takes varies a lot (decoding
  // from the previous keyframe, network buffering), so it is measured instead of guessed: if the seek
  // was slower than the lead, try again further ahead.
  function seekTo(video, target) {
    lastSeekAt = performance.now();
    debug.seeks++;
    cancelTimedStart();
    syncing = true;
    video.pause();
    video.playbackRate = clock.rate;
    var onSeeked = function () {
      video.removeEventListener('seeked', onSeeked);
      waitAndStart(video);
    };
    video.addEventListener('seeked', onSeeked);
    video.currentTime = Math.max(0, target + seekLead);
  }

  function waitAndStart(video) {
    if (!syncing) { return; }
    if (!clock || !clock.playing || state.mode !== 'video') { syncing = false; return; }
    var lead = video.currentTime - targetPosition();
    if (lead < 0.02) {
      // The seek took longer than the lead: aim further ahead next time.
      seekLead = Math.min(3, seekLead * 2 + 0.1);
      debug.seekLead = seekLead;
      syncing = false;
      alignPending = true;
      return;
    }
    if (video.readyState < 4) {                 // HAVE_ENOUGH_DATA: can play on without stalling
      startTimer = setTimeout(function () { waitAndStart(video); }, 20);
      return;
    }
    startTimer = setTimeout(function () {
      startTimer = null;
      syncing = false;
      seekLead = Math.max(SEEK_LEAD, seekLead * 0.8);   // drift back towards a short wait
      debug.seekLead = seekLead;
      tryPlay(video);
    }, lead / clock.rate * 1000);
  }

  function cancelTimedStart() {
    if (startTimer) { clearTimeout(startTimer); startTimer = null; }
    syncing = false;
  }
  setInterval(correct, 100);

  // ------------------------------------------------------------------ socket
  function connect() {
    setStatus('Connecting to ' + HOST + '…', false);
    try {
      ws = new WebSocket('ws://' + HOST + '/ws');
    } catch (e) {
      scheduleReconnect();
      return;
    }
    ws.binaryType = 'arraybuffer';
    ws.onopen = function () {
      backoff = 500;
      samples = [];
      pingCount = 0;
      var caps = capabilities();
      ws.send(JSON.stringify({type: 'hello', ua: navigator.userAgent, name: TV_NAME, protocol: PROTOCOL_VERSION,
                              id: RECEIVER_ID, role: 'display', width: caps.width, height: caps.height,
                              capabilities: caps}));
      ping();
      reportCache(true);
    };
    ws.onmessage = function (event) {
      if (typeof event.data !== 'string') {
        if (pendingFrame) {
          showFrame(pendingFrame, event.data);
          pendingFrame = null;
        }
        return;
      }
      var msg;
      try { msg = JSON.parse(event.data); } catch (e) { return; }
      switch (msg.type) {
        case 'hello':
          setStatus('Connected to ' + (msg.name || 'OpenLP'), true);
          break;
        case 'state':
          applyState(msg);
          break;
        case 'frame':
          pendingFrame = msg;
          break;
        case 'manifest':
          if (CACHE_ENABLED && msg.manifest) { onManifest(msg.manifest); }
          break;
        case 'sync':
          applySync(msg);
          break;
        case 'pong':
          addSample(msg);
          break;
        case 'identify':
          showIdentify(msg.text || '');
          break;
      }
    };
    ws.onclose = function () {
      setStatus('Disconnected – reconnecting…', false);
      el.black.classList.remove('off');
      el.media.pause();
      scheduleReconnect();
    };
    ws.onerror = function () { /* onclose follows */ };
  }

  var identifyTimer = null;
  function showIdentify(text) {
    var box = document.getElementById('identify');
    if (!box) {
      box = document.createElement('div');
      box.id = 'identify';
      el.stage.appendChild(box);
    }
    box.textContent = text;
    box.className = 'shown';
    clearTimeout(identifyTimer);
    identifyTimer = setTimeout(function () { box.className = ''; }, 10000);
  }

  function scheduleReconnect() {
    ws = null;
    setTimeout(connect, backoff);
    backoff = Math.min(backoff * 2, 10000);
  }

  // Fast pings at first to settle the clock, then every 2 s.
  setInterval(function () { if (pingCount < 10) { ping(); } }, 150);
  setInterval(function () { if (pingCount >= 10) { ping(); } }, 2000);

  // ------------------------------------------------------------------ wake lock
  var wakeLock = null;
  function requestWakeLock() {
    if (power === 'standby') { return; }
    if (!('wakeLock' in navigator) || document.visibilityState !== 'visible') { return; }
    navigator.wakeLock.request('screen').then(function (lock) {
      wakeLock = lock;
    }).catch(function () {});
  }
  document.addEventListener('visibilitychange', requestWakeLock);
  requestWakeLock();

  // What is already stored from earlier services (songs, backgrounds and videos reused weekly).
  store.keys().then(function (keys) {
    (keys || []).forEach(function (k) { haveKeys.add(k); });
    if (manifest) { updateReady(); reportCache(true); downloadLoop(); }
  }).catch(function () {}).then(connect);
})();
