/*
 * OpenLP tablet controller.
 *
 * Copyright (c) 2008 OpenLP Developers. This program is free software: you can redistribute it and/or modify it
 * under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3
 * of the License, or (at your option) any later version.
 *
 * A touch-first operator page that uses only OpenLP's API v2 (/api/v2/...) and the state websocket. Skins are CSS
 * themes (data-theme on <html>): dark, light and contrast; ?theme=light picks one, the choice is remembered.
 */
(function () {
  'use strict';

  var API = '/api/v2/';
  var params = new URLSearchParams(window.location.search);
  var token = window.sessionStorage.getItem('openlp-token') || '';
  var state = {};
  var liveItem = null;
  var mediaTimer = null;
  var seeking = false;

  function $(id) { return document.getElementById(id); }

  // ------------------------------------------------------------------ theme
  function setTheme(name) {
    if (['dark', 'light', 'contrast'].indexOf(name) < 0) { name = 'dark'; }
    document.documentElement.setAttribute('data-theme', name);
    $('theme-select').value = name;
    try { window.localStorage.setItem('openlp-tablet-theme', name); } catch (e) { /* private mode */ }
  }
  setTheme(params.get('theme') || window.localStorage.getItem('openlp-tablet-theme') ||
           (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'));
  $('theme-select').addEventListener('change', function () { setTheme(this.value); });

  // ------------------------------------------------------------------ API
  function toast(text) {
    var box = $('toast');
    box.textContent = text;
    box.classList.remove('hidden');
    clearTimeout(toast.timer);
    toast.timer = setTimeout(function () { box.classList.add('hidden'); }, 2500);
  }

  function request(method, path, body) {
    var options = {method: method, headers: {}};
    if (token) { options.headers.Authorization = token; }
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    return fetch(API + path, options).then(function (response) {
      if (response.status === 401) {
        showLogin();
        throw new Error('login');
      }
      if (!response.ok) { throw new Error(response.status + ' ' + path); }
      var type = response.headers.get('Content-Type') || '';
      return type.indexOf('json') >= 0 ? response.json() : null;
    });
  }
  function get(path) { return request('GET', path); }
  function post(path, body) {
    return request('POST', path, body || {}).catch(function (error) {
      if (error.message !== 'login') { toast('OpenLP did not accept that (' + error.message + ')'); }
    });
  }

  function showLogin() { $('login').classList.remove('hidden'); $('login-user').focus(); }
  $('login-form').addEventListener('submit', function (event) {
    event.preventDefault();
    fetch(API + 'core/login', {method: 'POST', headers: {'Content-Type': 'application/json'},
                               body: JSON.stringify({username: $('login-user').value,
                                                     password: $('login-pass').value})})
      .then(function (response) { return response.ok ? response.json() : Promise.reject(); })
      .then(function (data) {
        token = data.token;
        window.sessionStorage.setItem('openlp-token', token);
        $('login').classList.add('hidden');
        $('login-error').classList.add('hidden');
        refreshAll();
      })
      .catch(function () { $('login-error').classList.remove('hidden'); });
  });

  // ------------------------------------------------------------------ service
  function renderService(items) {
    var list = $('service-list');
    list.textContent = '';
    items.forEach(function (item, index) {
      var li = document.createElement('li');
      li.setAttribute('role', 'button');
      li.tabIndex = 0;
      if (item.selected) { li.classList.add('live'); }
      var title = document.createElement('span');
      title.textContent = (index + 1) + '. ' + item.title;
      var meta = document.createElement('span');
      meta.className = 'meta';
      meta.textContent = item.plugin;
      li.appendChild(title);
      li.appendChild(meta);
      li.addEventListener('click', function () { post('service/show', {id: item.id}); });
      li.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') { post('service/show', {id: item.id}); }
      });
      list.appendChild(li);
    });
    if (!items.length) {
      var empty = document.createElement('li');
      empty.textContent = 'The service is empty. Use Search to add songs.';
      list.appendChild(empty);
    }
  }

  // ------------------------------------------------------------------ live item
  function slideText(slide) {
    if (slide.text) { return slide.text; }
    if (slide.title && slide.title !== (liveItem && liveItem.title)) { return slide.title; }
    return '';
  }

  function renderLive(item) {
    liveItem = item && item.slides ? item : null;
    $('live-title').textContent = liveItem ? liveItem.title : 'Nothing live';
    var box = $('slides');
    box.textContent = '';
    if (!liveItem) { $('media').classList.add('hidden'); return; }
    liveItem.slides.forEach(function (slide, index) {
      var button = document.createElement('button');
      button.className = 'slide' + (slide.selected ? ' live' : '');
      var tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = slide.tag || (index + 1);
      button.appendChild(tag);
      var text = slideText(slide);
      if (slide.img && slide.img.indexOf('data:') === 0 && !text) {
        var img = document.createElement('img');
        img.src = slide.img;
        img.alt = 'Slide ' + (index + 1);
        button.appendChild(img);
      } else {
        button.appendChild(document.createTextNode(text || ('Slide ' + (index + 1))));
      }
      button.addEventListener('click', function () { post('controller/show', {id: index}); });
      box.appendChild(button);
      if (slide.selected) { setTimeout(function () { button.scrollIntoView({block: 'nearest'}); }, 0); }
    });
    var isMedia = liveItem.name === 'media';
    $('media').classList.toggle('hidden', !isMedia);
    clearInterval(mediaTimer);
    if (isMedia) { updateMedia(); mediaTimer = setInterval(updateMedia, 1000); }
  }

  // ------------------------------------------------------------------ media
  function clock(ms) {
    var seconds = Math.max(0, Math.floor(ms / 1000));
    var minutes = Math.floor(seconds / 60);
    return minutes + ':' + ('0' + (seconds % 60)).slice(-2);
  }
  function updateMedia() {
    get('media/status').then(function (status) {
      if (!status || !status.is_media) { return; }
      var length = status.length || 1;
      if (!seeking) { $('media-seek').value = Math.round(status.position / length * 1000); }
      $('media-time').textContent = clock(status.position) + ' / ' + clock(status.length);
      $('media-play').classList.toggle('primary', !status.playing);
    }).catch(function () {});
  }
  $('media-play').addEventListener('click', function () { post('media/play').then(updateMedia); });
  $('media-pause').addEventListener('click', function () { post('media/pause').then(updateMedia); });
  $('media-stop').addEventListener('click', function () { post('media/stop').then(updateMedia); });
  $('media-seek').addEventListener('input', function () { seeking = true; });
  $('media-seek').addEventListener('change', function () {
    seeking = false;
    get('media/status').then(function (status) {
      post('media/seek', {position: Math.round($('media-seek').value / 1000 * (status.length || 0))})
        .then(updateMedia);
    });
  });

  // ------------------------------------------------------------------ display mode, navigation
  function renderDisplay() {
    var mode = state.blank ? 'blank' : state.theme ? 'theme' : state.display ? 'desktop' : 'show';
    Array.prototype.forEach.call(document.querySelectorAll('[data-display]'), function (button) {
      button.classList.toggle('active', button.getAttribute('data-display') === mode);
      button.setAttribute('aria-pressed', button.getAttribute('data-display') === mode);
    });
  }
  Array.prototype.forEach.call(document.querySelectorAll('[data-display]'), function (button) {
    button.addEventListener('click', function () { post('core/display', {display: button.getAttribute('data-display')}); });
  });
  $('slide-next').addEventListener('click', function () { post('controller/progress', {action: 'next'}); });
  $('slide-prev').addEventListener('click', function () { post('controller/progress', {action: 'previous'}); });
  $('service-next').addEventListener('click', function () { post('service/progress', {action: 'next'}); });
  $('service-prev').addEventListener('click', function () { post('service/progress', {action: 'previous'}); });
  document.addEventListener('keydown', function (event) {
    if (event.target.tagName === 'INPUT' || !$('search').classList.contains('hidden')) { return; }
    if (event.key === 'ArrowRight' || event.key === 'PageDown' || event.key === ' ') {
      post('controller/progress', {action: 'next'}); event.preventDefault();
    } else if (event.key === 'ArrowLeft' || event.key === 'PageUp') {
      post('controller/progress', {action: 'previous'}); event.preventDefault();
    }
  });

  // ------------------------------------------------------------------ search
  var searchTimer = null;
  function runSearch() {
    var text = $('search-text').value.trim();
    var plugin = $('search-plugin').value;
    var list = $('search-results');
    if (text.length < 2) { list.textContent = ''; return; }
    get('plugins/' + plugin + '/search?text=' + encodeURIComponent(text)).then(function (results) {
      list.textContent = '';
      (results || []).slice(0, 100).forEach(function (result) {
        var li = document.createElement('li');
        var title = document.createElement('span');
        title.className = 'title';
        title.textContent = result[1] + (result[2] ? ' (' + result[2] + ')' : '');
        var add = document.createElement('button');
        add.textContent = 'Add';
        add.addEventListener('click', function () {
          post('plugins/' + plugin + '/add', {id: result[0]}).then(function () { toast('Added to the service'); });
        });
        var live = document.createElement('button');
        live.textContent = 'Live';
        live.addEventListener('click', function () {
          post('plugins/' + plugin + '/live', {id: result[0]});
          $('search').classList.add('hidden');
        });
        li.appendChild(title);
        li.appendChild(add);
        li.appendChild(live);
        list.appendChild(li);
      });
      if (!list.children.length) {
        var none = document.createElement('li');
        none.textContent = 'Nothing found.';
        list.appendChild(none);
      }
    }).catch(function () {});
  }
  $('search-open').addEventListener('click', function () {
    $('search').classList.remove('hidden');
    $('search-text').focus();
  });
  $('search-close').addEventListener('click', function () { $('search').classList.add('hidden'); });
  $('search-text').addEventListener('input', function () {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(runSearch, 300);
  });
  $('search-plugin').addEventListener('change', runSearch);

  // ------------------------------------------------------------------ live updates
  function refreshAll() {
    get('service/items').then(renderService).catch(function () {});
    get('controller/live-items').then(renderLive).catch(function () {});
    renderDisplay();
  }

  function onState(newState) {
    var itemChanged = newState.item !== state.item || newState.service !== state.service;
    var slideChanged = newState.slide !== state.slide;
    state = newState;
    renderDisplay();
    if (itemChanged) {
      refreshAll();
    } else if (slideChanged && liveItem) {
      Array.prototype.forEach.call($('slides').children, function (child, index) {
        child.classList.toggle('live', index === state.slide);
        if (index === state.slide) { child.scrollIntoView({block: 'nearest'}); }
      });
    }
  }

  function connect(port) {
    var socket = new WebSocket('ws://' + window.location.hostname + ':' + port + '/state');
    socket.onopen = function () { $('connection').classList.add('on'); refreshAll(); };
    socket.onmessage = function (event) {
      var read = typeof event.data === 'string' ? Promise.resolve(event.data) : event.data.text();
      read.then(function (text) {
        var data = JSON.parse(text);
        if (data && data.results) { onState(data.results); }
      }).catch(function () {});
    };
    socket.onclose = function () {
      $('connection').classList.remove('on');
      setTimeout(function () { connect(port); }, 2000);
    };
  }

  get('core/system').then(function (system) {
    if (system.login_required && !token) { showLogin(); }
    connect(system.websocket_port);
  }).catch(function () { toast('OpenLP is not reachable'); });
  refreshAll();
})();
