/* Wires the on-page Push 2 to the app in push2.js. */
'use strict';
(async function () {
  const { App, Screen, ImageCache, FakeBackend, SpotifyBackend, SpotifyAuth, redirectUri } = window.P2S;
  const $ = (s) => document.querySelector(s);

  // ---------------------------------------------------------------- build the controls
  const mk = (parent, cls, attrs, text) => {
    const el = document.createElement('button');
    el.type = 'button'; el.className = cls;
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text) el.textContent = text;
    parent.appendChild(el);
    return el;
  };
  for (let i = 0; i < 8; i++) {
    mk($('#knobs'), 'knob', { 'data-enc': 'e' + i, 'aria-label': 'Encoder ' + (i + 1) });
    mk($('#upper'), 'b', { 'data-b': 'up' + i, 'aria-label': 'Upper button ' + (i + 1) });
    mk($('#lower'), 'b', { 'data-b': 'low' + i, 'aria-label': 'Lower button ' + (i + 1) });
  }
  [['delete', 'Delete'], ['undo', 'Undo'], ['mute', 'Mute'], ['solo', 'Solo'], ['stop', 'Stop Clip'], ['convert', 'Convert'], ['double', 'Double Loop'],
    ['quantize', 'Quantize'], ['duplicate', 'Duplicate'], ['new', 'New'], ['fixed', 'Fixed Length'], ['automate', 'Automate'], ['record', 'Record'], ['play', 'Play']]
    .forEach(([n, t]) => mk($('#leftSide'), 'b', { 'data-b': n }, t));
  [['repeat', 'Repeat'], ['accent', 'Accent'], ['scale', 'Scale'], ['layout', 'Layout'], ['note', 'Note'], ['session', 'Session'],
    ['octup', 'Octave Up'], ['octdown', 'Octave Down'], ['pagel', 'Page ‹'], ['pager', 'Page ›'], ['shift', 'Shift'], ['select', 'Select']]
    .forEach(([n, t]) => mk($('#rightSide'), 'b', { 'data-b': n }, t));
  ['1/4', '1/4t', '1/8', '1/8t', '1/16', '1/16t', '1/32', '1/32t'].forEach((t, i) => mk($('#scenes'), 'b', { 'data-b': 'sc' + i }, t));
  const padEls = [];
  for (let r = 0; r < 8; r++) { padEls.push([]); for (let c = 0; c < 8; c++) padEls[r].push(mk($('#pads'), 'pad', { 'data-r': r, 'data-c': c, 'aria-label': 'Pad, row ' + (r + 1) + ', column ' + (c + 1) })); }
  ['PREV', 'PLAY', 'NEXT', 'SHUF', 'RPT', 'LIKE', 'VOL −', 'VOL +'].forEach((t, c) => { padEls[7][c].textContent = t; });
  const strip = $('#strip');
  for (let i = 0; i < 12; i++) strip.appendChild(document.createElement('span'));
  const buttons = {};
  document.querySelectorAll('[data-b]').forEach((el) => { buttons[el.dataset.b] = el; });
  const knobs = {};
  document.querySelectorAll('[data-enc]').forEach((el) => { knobs[el.dataset.enc] = el; el.setAttribute('aria-label', el.getAttribute('aria-label') || ({ tempo: 'Tempo encoder', swing: 'Swing encoder', master: 'Master encoder' }[el.dataset.enc])); });

  // ---------------------------------------------------------------- scale the Push to the page
  const fit = $('#fit'), push = $('#push');
  const resize = () => {
    const s = Math.min(1, fit.clientWidth / push.offsetWidth);
    push.style.transform = `scale(${s})`;
    fit.style.height = push.offsetHeight * s + 'px';
  };
  new ResizeObserver(resize).observe(fit);
  resize();

  // ---------------------------------------------------------------- the app
  const images = new ImageCache();
  const notice = (text, ok) => { const n = $('#notice'); n.hidden = !text; n.textContent = text || ''; n.classList.toggle('ok', !!ok); };
  const err = await SpotifyAuth.handleRedirect().catch((e) => 'Spotify login failed: ' + e.message);
  if (err) notice(err);
  const useSpotify = SpotifyAuth.loggedIn();
  const app = new App(useSpotify ? new SpotifyBackend() : new FakeBackend(), images);
  const screen = new Screen($('#screen'), app);
  window.p2sApp = app;

  const updateSource = () => {
    const spot = app.b instanceof SpotifyBackend;
    $('#srcDot').classList.toggle('on', spot);
    $('#srcText').textContent = spot ? 'Controlling your Spotify' + (app.account && app.account !== 'Spotify' ? ' (' + app.account + ')' : '') : 'Demo player (nothing is sent to Spotify)';
    $('#btnDemo').hidden = !spot;
    $('#btnLogout').hidden = !spot;
    $('#btnConnect').hidden = spot;
  };
  updateSource();
  if (useSpotify && !err) notice('Connected. The Push now controls your Spotify: start playing something in a Spotify app if nothing shows.', true);

  $('#redirUri').textContent = redirectUri();
  document.querySelectorAll('code.redir').forEach((el) => { el.textContent = redirectUri(); });
  $('#clientId').value = SpotifyAuth.clientId();
  $('#copyRedir').onclick = () => navigator.clipboard.writeText(redirectUri()).then(() => { $('#copyRedir').textContent = 'Copied'; });
  $('#btnConnect').onclick = () => {
    if (SpotifyAuth.loggedIn()) { app.setBackend(new SpotifyBackend()); updateSource(); return; }
    $('#connectBox').hidden = false; $('#clientId').focus();
  };
  $('#connectCancel').onclick = () => { $('#connectBox').hidden = true; };
  $('#connectForm').onsubmit = (e) => { e.preventDefault(); SpotifyAuth.login($('#clientId').value.trim()); };
  $('#btnDemo').onclick = () => { app.setBackend(new FakeBackend()); notice(''); updateSource(); };
  $('#btnLogout').onclick = () => { SpotifyAuth.logout(); app.setBackend(new FakeBackend()); notice('Disconnected. This browser no longer has your Spotify login.', true); updateSource(); };

  // ---------------------------------------------------------------- help line
  const FIXED = {
    play: 'Play or pause. Lit green while playing. Shift + Play restarts the song.', record: 'Like or unlike the song that is playing. Lit red when liked.',
    mute: 'Mute or unmute. Lit amber while muted.', accent: 'Shuffle on or off.', repeat: 'Repeat off, all, one.',
    aleft: 'Previous song. Shift + Left jumps back 10 seconds.', aright: 'Next song. Shift + Right jumps ahead 10 seconds.',
    aup: 'Scroll the songs, the pad grid or the search results.', adown: 'Scroll the songs, the pad grid or the search results.',
    layout: 'Pads show the album cover as 8 × 8 pixels. Press again, or tap a pad, to go back.',
    note: 'Opens Playlists.', session: 'Opens Albums.',
    octup: 'Scroll up a row (pad grid) or a column (songs).', octdown: 'Scroll down a row (pad grid) or a column (songs).', pagel: 'Scroll a page back.', pager: 'Scroll a page on.',
    shift: 'Second functions, written on the top row while it is held. Click to latch it for the next press (or hold the Shift key).',
    select: 'Hold it and tap a pad to add that item to the queue (here: click it, then a pad).',
    delete: 'Search: erase the last letter.', undo: 'Undoes your last like, shuffle, repeat or mute (for 10 s), otherwise goes back.',
    addtrack: 'Add the playing song to one of your playlists.',
    clip: 'Now Playing.', browse: 'Playlists.', mix: 'Queue.', device: 'Devices: choose where Spotify plays.',
    setup: 'Press: Setup (brightness, account). Hold: help for this page.', user: 'Hand the Push back (on the real Push, to Live; Ctrl+Alt+P brings it back).',
    swing: 'Fine seek through the song.'
  };
  const UNUSED = ['tempo', 'duplicate', 'master', 'tap', 'metro', 'solo', 'stop', 'convert', 'double', 'quantize', 'new', 'fixed', 'automate', 'adddev', 'scale'];
  const describe = (name) => {
    const scr = app.screen;
    if (UNUSED.includes(name)) return 'Not used in Spotify mode, so it stays dark.';
    if (FIXED[name]) return FIXED[name];
    let m;
    if ((m = name.match(/^up(\d)$/))) { const l = app.topLabels()[+m[1]]; return l[0] ? 'Does what the screen shows above it: ' + l[0] + '.' : 'Nothing here on this screen.'; }
    if ((m = name.match(/^low(\d)$/))) return +m[1] === 7 ? 'Back. On a page that is not a tab it shows the page name.' : 'Shows the ' + app.TABS[+m[1]][1] + ' screen.';
    if ((m = name.match(/^sc(\d)$/))) { const p = app.pins[+m[1]]; return (p ? 'Plays ' + p.name + '. ' : 'Empty pin. ') + 'Shift + press pins what is playing.'; }
    if ((m = name.match(/^e(\d)$/))) {
      const i = +m[1];
      if (scr === 'nowplaying') return ['Seek through the song.', 'Skip songs.', 'Not used here.', 'Not used here.', 'Scroll the side panel.', 'Scroll the side panel.', 'Scroll the side panel.', 'Volume.'][i];
      if (scr === 'devices') return i % 2 === 0 ? 'Volume of the device above it.' : 'Not used here.';
      if (scr === 'setup') return i === 0 ? 'Pad brightness.' : i === 1 ? 'Screen brightness.' : 'Not used here.';
      if (scr === 'search') return 'Scroll through the results.';
      return 'Scroll.';
    }
    return '';
  };
  const NAMES = { aup: 'Up', adown: 'Down', aleft: 'Left', aright: 'Right', octup: 'Octave Up', octdown: 'Octave Down', pagel: 'Page Left', pager: 'Page Right',
    addtrack: 'Add Track', adddev: 'Add Device', tempo: 'Tempo encoder', swing: 'Swing encoder', master: 'Master' };
  const label = (name) => {
    let m;
    if ((m = name.match(/^up(\d)$/))) return 'Upper button ' + (+m[1] + 1);
    if ((m = name.match(/^low(\d)$/))) return 'Lower button ' + (+m[1] + 1);
    if ((m = name.match(/^sc(\d)$/))) return 'Scene ' + (+m[1] + 1);
    if ((m = name.match(/^e(\d)$/))) return 'Encoder ' + (+m[1] + 1);
    return NAMES[name] || name.charAt(0).toUpperCase() + name.slice(1);
  };
  const kdescribe = (name) => (name === 'master' ? 'Volume (the touch strip too).' : describe(name));
  const help = $('#help');
  const showHelp = (title, text) => { help.innerHTML = ''; const b = document.createElement('strong'); b.textContent = title; help.append(b, ' · ' + text); };

  // ---------------------------------------------------------------- input
  let shiftLatch = false, selectLatch = false;
  const afterUse = (name) => {
    if (shiftLatch && name !== 'shift') { shiftLatch = false; app.onButton('shift', false); }
    if (selectLatch && name !== 'select' && app._select_used) { selectLatch = false; app.onButton('select', false); }
  };
  for (const [name, el] of Object.entries(buttons)) {
    el.addEventListener('mouseenter', () => showHelp(label(name), describe(name)));
    el.addEventListener('focus', () => showHelp(label(name), describe(name)));
    if (name === 'setup') { // press = Setup page, hold = help for this page
      el.addEventListener('pointerdown', () => app.onButton('setup', true));
      el.addEventListener('pointerup', () => { app.onButton('setup', false); showHelp(label(name), describe(name)); });
      el.addEventListener('pointerleave', () => { if (app._setup_down) app.onButton('setup', false); });
      continue;
    }
    el.addEventListener('click', () => {
      if (name === 'shift') { shiftLatch = !shiftLatch; app.onButton('shift', shiftLatch); }
      else if (name === 'select') { selectLatch = !selectLatch; app.onButton('select', selectLatch); }
      else { app.onButton(name, true); app.onButton(name, false); afterUse(name); }
      showHelp(label(name), describe(name));
    });
  }
  padEls.forEach((row, r) => row.forEach((el, c) => {
    el.addEventListener('mouseenter', () => showHelp('Pad ' + (r + 1) + '·' + (c + 1), app.padName(r, c) || 'Empty.'));
    el.addEventListener('click', () => { app.onPad(r, c); afterUse('pad'); });
  }));
  for (const [name, el] of Object.entries(knobs)) {
    let rot = 0, dragY = null;
    const turn = (delta) => { app.onEncoder(name, delta); rot += delta * 6; el.style.setProperty('--rot', rot + 'deg'); };
    el.addEventListener('mouseenter', () => showHelp(label(name), kdescribe(name)));
    el.addEventListener('wheel', (e) => { e.preventDefault(); const s = e.deltaY < 0 ? 1 : -1; turn(s * (name === 'e1' ? 6 : 4)); }, { passive: false });
    el.addEventListener('pointerdown', (e) => {
      dragY = e.clientY; el.setPointerCapture(e.pointerId); el.classList.add('touched');
      app.onTouch(name); showHelp(label(name), kdescribe(name));
    });
    el.addEventListener('pointermove', (e) => {
      if (dragY == null) return;
      const d = Math.trunc((dragY - e.clientY) / 3);
      if (d) { dragY -= d * 3; turn(d); }
    });
    const end = () => { dragY = null; el.classList.remove('touched'); };
    el.addEventListener('pointerup', end); el.addEventListener('pointercancel', end);
    el.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); e.stopPropagation(); turn(4); }
      if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); e.stopPropagation(); turn(-4); }
    });
  }
  const stripAt = (e) => { const b = strip.getBoundingClientRect(); app.setVolume(100 * (1 - (e.clientY - b.top) / b.height)); };
  let stripDown = false;
  strip.addEventListener('pointerdown', (e) => { stripDown = true; strip.setPointerCapture(e.pointerId); stripAt(e); });
  strip.addEventListener('pointermove', (e) => { if (stripDown) stripAt(e); });
  strip.addEventListener('pointerup', () => { stripDown = false; });
  strip.addEventListener('mouseenter', () => showHelp('Touch strip', 'Volume: click or drag.'));
  strip.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowUp') { e.preventDefault(); e.stopPropagation(); app.setVolume(app.state.volume + 5); }
    if (e.key === 'ArrowDown') { e.preventDefault(); e.stopPropagation(); app.setVolume(app.state.volume - 5); }
  });

  document.addEventListener('keydown', (e) => {
    if (e.target.closest && e.target.closest('input, textarea')) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const press = (n) => { e.preventDefault(); app.onButton(n, true); app.onButton(n, false); afterUse(n); };
    if (e.key === 'Shift') { app.onButton('shift', true); return; }
    if (e.key === ' ' && !(e.target instanceof HTMLButtonElement)) return press('play');
    if (e.key === 'ArrowLeft') return press('aleft');
    if (e.key === 'ArrowRight') return press('aright');
    if (e.key === 'ArrowUp') return press('aup');
    if (e.key === 'ArrowDown') return press('adown');
    if (e.key === 'Escape') return press('undo');
    if (e.key === '?') { e.preventDefault(); app.help = !app.help; return; }
    if (e.key === 'Backspace' && app.screen === 'search') return press('delete');
    if (app.screen === 'search' && e.key.length === 1 && /[\w '&.-]/.test(e.key)) { e.preventDefault(); app.setQuery(app.query + e.key.toUpperCase()); }
  });
  document.addEventListener('keyup', (e) => { if (e.key === 'Shift') { app.onButton('shift', false); shiftLatch = false; } });

  // ---------------------------------------------------------------- draw loop
  const CLS = { 101: 'dim', 102: 'on', 103: 'green', 104: 'red', 105: 'amber' };
  const last = {};
  const padLast = padEls.map((r) => r.map(() => ''));
  let lastStrip = -1, lastAccount = '', lastFrame = 0;
  function frame(t) {
    requestAnimationFrame(frame);
    if (t - lastFrame < 70) return;
    lastFrame = t;
    app.step();
    screen.draw();
    const { L, pads, strip: level } = app.leds();
    for (const [name, el] of Object.entries(buttons)) {
      const s = L[name] || ['white', 0];
      const cls = s[0] === 'white' ? (s[1] >= 100 ? 'on' : s[1] > 0 ? 'dim' : '') : (CLS[s[1]] || '');
      if (last[name] !== cls) { if (last[name]) el.classList.remove(last[name]); if (cls) el.classList.add(cls); last[name] = cls; }
    }
    const pb = app.cfg.pad_brightness / 127;
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
      const col = pads[r][c], css = `rgb(${Math.round(col[0] * pb)},${Math.round(col[1] * pb)},${Math.round(col[2] * pb)})`;
      if (padLast[r][c] !== css) { padEls[r][c].style.background = css; padLast[r][c] = css; }
    }
    const lit = Math.round(level * 12);
    if (lit !== lastStrip) { [...strip.children].forEach((s, i) => s.classList.toggle('lit', i >= 12 - lit)); strip.setAttribute('aria-valuenow', Math.round(level * 100)); lastStrip = lit; }
    $('#screen').style.filter = `brightness(${0.35 + 0.65 * app.cfg.display_brightness / 255})`;
    if (app.account !== lastAccount) { lastAccount = app.account; updateSource(); }
    if (app._pollError) { notice(app._pollError); app._pollError = null; }
  }
  requestAnimationFrame(frame);
})();
