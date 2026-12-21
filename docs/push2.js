/* Push 2 Spotify mode, in the browser.
 * A port of push2spotify/app.py (screens, controls, LEDs), render.py (the 960x160 screen) and
 * backend.py (demo player + Spotify Web API), driven by an on-page Push 2.
 * Keep it in step with the Python app: same screens, same labels, same controls. */
'use strict';

// ------------------------------------------------------------------ small helpers
const now = () => Date.now() / 1000;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
// Now Playing side panel: 2 columns of 5 songs, like Spotify's track list
const PANEL_ROWS = 5, PANEL_SIZE = 10;
// Queue page: the same list style across the whole width, 4 columns of 5
const QUEUE_COLS = 4, QUEUE_SIZE = QUEUE_COLS * PANEL_ROWS;
// Pad columns that mirror the song columns on screen (rows 1-5 = the 5 songs of that column)
// pages that show songs as a numbered track list across the whole screen (4 columns of 5)
const TRACKLISTS = ['queue', 'liked', 'list'];
const songPadCols = (screen) => (TRACKLISTS.includes(screen) ? [0, 2, 4, 6] : ({ nowplaying: [4, 6] })[screen] || null);
const panelLast = (n) => Math.max(0, Math.ceil((n - PANEL_SIZE) / PANEL_ROWS) * PANEL_ROWS);
const rgb = (c) => `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`;
function strHash(s) { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; }
function rng(seed) { let a = seed >>> 0; return () => { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
function hls2rgb(h, l, s) {
  const f = (n) => { const k = (n + h * 12) % 12, a = s * Math.min(l, 1 - l); return l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)); };
  return [f(0) * 255, f(8) * 255, f(4) * 255].map(Math.round);
}
function rgb2hls(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2;
  if (mx === mn) return [0, l, 0];
  const d = mx - mn, s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
  let h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h / 6, l, s];
}
class BackendError extends Error {}

// ------------------------------------------------------------------ images
const FAKE_PREFIX = 'fake:';
function fakeCover(url) {
  const r = rng(strHash(url)), h = r();
  const top = hls2rgb(h, 0.45, 0.8), bot = hls2rgb((h + 0.08) % 1, 0.6, 0.9);
  const sun = hls2rgb((h + 0.15) % 1, 0.8, 0.9), ground = hls2rgb((h + 0.6) % 1, 0.25, 0.4);
  const c = document.createElement('canvas'); c.width = c.height = 300;
  const d = c.getContext('2d');
  const g = d.createLinearGradient(0, 0, 0, 300); g.addColorStop(0, rgb(top)); g.addColorStop(1, rgb(bot));
  d.fillStyle = g; d.fillRect(0, 0, 300, 300);
  const cx = 80 + r() * 140, cy = 70 + r() * 70, rad = 40 + r() * 30;
  d.fillStyle = rgb(sun); d.beginPath(); d.arc(cx, cy, rad, 0, Math.PI * 2); d.fill();
  d.fillStyle = rgb(ground); d.fillRect(0, 225, 300, 75);
  d.fillStyle = rgb(ground.map((x) => Math.min(255, x + 30))); d.fillRect(0, 210, 300, 15);
  return c;
}

class ImageCache {
  constructor() { this.imgs = new Map(); this.small = new Map(); }
  get(url) {
    if (!url) return null;
    let e = this.imgs.get(url);
    if (!e) {
      if (url.startsWith(FAKE_PREFIX)) { e = { ok: true, el: fakeCover(url) }; }
      else {
        e = { ok: false, el: new Image() };
        e.el.crossOrigin = 'anonymous';
        e.el.onload = () => { e.ok = true; };
        e.el.onerror = () => { e.failed = true; };
        e.el.src = url;
      }
      this.imgs.set(url, e);
    }
    return e.ok ? e.el : null;
  }
  /** size x size pixels of the image, or null (not loaded, or the server forbids reading pixels). */
  pixels(url, size) {
    const key = url + '@' + size;
    if (this.small.has(key)) return this.small.get(key);
    const el = this.get(url);
    if (!el) return null;
    let data = null;
    try {
      const c = document.createElement('canvas'); c.width = c.height = size;
      const d = c.getContext('2d', { willReadFrequently: true });
      d.drawImage(el, 0, 0, size, size);
      data = d.getImageData(0, 0, size, size).data;
    } catch (e) { data = false; }
    this.small.set(key, data);
    return data;
  }
}

/** Representative colour for a pad: the most saturated of the dominant colours (as backend.avg_color). */
function avgColor(px) {
  const buckets = new Map();
  for (let i = 0; i < px.length; i += 4) {
    const k = (px[i] >> 5) << 6 | (px[i + 1] >> 5) << 3 | (px[i + 2] >> 5);
    const b = buckets.get(k) || { n: 0, r: 0, g: 0, b: 0 };
    b.n++; b.r += px[i]; b.g += px[i + 1]; b.b += px[i + 2];
    buckets.set(k, b);
  }
  let best = [128, 128, 128], score = -1;
  for (const b of buckets.values()) {
    const c = [b.r / b.n, b.g / b.n, b.b / b.n];
    const [, l, s] = rgb2hls(...c);
    const sc = b.n * (0.3 + s) * (0.2 + Math.min(l, 1 - l));
    if (sc > score) { score = sc; best = c; }
  }
  let [h, l, s] = rgb2hls(...best);
  l = clamp(l, 0.35, 0.6); s = Math.min(1, s * 1.3 + 0.1);
  return hls2rgb(h, l, s);
}

// ------------------------------------------------------------------ state
function emptyState() {
  return { track: null, is_playing: false, progress_ms: 0, ts: now(), shuffle: false, repeat: 'off', volume: 50,
    device: null, context_uri: null, context_name: '', liked: false };
}
function progressNow(st) {
  let p = st.progress_ms;
  if (st.is_playing) p += (now() - st.ts) * 1000;
  const d = (st.track || {}).duration_ms || 1;
  return Math.min(p, d);
}

// ------------------------------------------------------------------ demo player
const FAKE_ARTISTS = ['Nova Lines', 'Harbor Kids', 'Mona Vale', 'The Greenery', 'Kilo Echo', 'Arden Fold', 'Tess Mirren', 'Low Tide Club'];
const FAKE_PL = ['Morning Coffee', 'Deep Focus', 'Late Night Jazz', 'Running Mix', 'Weekend Vinyl', 'Ambient Sleep',
  'Road Trip', 'Weekly Discoveries', 'Rainy Sundays', 'Kitchen Disco', 'Synth Drives', 'Lo-fi Desk',
  'Old School Hip Hop', 'Piano Moods', 'Summer 2026', 'Workout Burn', 'Chill Electronic',
  'Indie Mornings', 'Jazz Standards', 'Throwbacks', 'Ambient Rooms', 'Dinner Party', 'Focus Flow',
  'Night Bus', 'Sunday Brunch', 'Guitar Heroes', 'Deep House', 'Soul Classics', 'Bossa Nova Nights',
  'Movie Scores', 'Techno Bunker', 'Acoustic Covers', 'Reggae Roots', 'Funk Fridays',
  'Classical Calm', 'Dream Pop', 'French Touch', 'Latin Heat', 'Garage Rock', 'Downtempo',
  'Disco Fever', 'Brit Pop', 'Metal Mondays', 'Country Roads', 'K-Pop Hits', 'Afrobeats',
  'Ambient Dub', 'Release Radar', 'Daily Mix 1', 'Daily Mix 2', 'Daily Mix 3', 'Daily Mix 4'];
const FAKE_AL = ['Sunset Tapes', 'Blue Hours', 'Violet Rooms', 'Field Notes', 'Red Shift', 'Grey Weather',
  'Copper Lines', 'Night Ferry', 'Paper Moons', 'Quiet Static', 'Glass Gardens', 'Long Way Home'];
const WORDS = ['Golden', 'Hour', 'Avenue', 'Paper', 'Planes', 'Overhead', 'Quiet', 'Static', 'Long', 'Way', 'to',
  'Lisbon', 'Cold', 'Brew', 'Morning', 'Satellite', 'Hearts', 'Slow', 'Tram', 'Home', 'Window', 'Seat',
  'Neon', 'Laundromat', 'Small', 'Hours', 'Last', 'Ferry', 'Blue', 'River', 'Night', 'Drive'];

class FakeBackend {
  constructor() {
    this.name = 'Demo player';
    const r = rng(7), ri = (a, b) => a + Math.floor(r() * (b - a + 1));
    const sample = (arr, k) => { const a = arr.slice(), out = []; for (let i = 0; i < k; i++) out.push(a.splice(Math.floor(r() * a.length), 1)[0]); return out; };
    this.tracks = [];
    for (let i = 0; i < 120; i++) {
      const a = FAKE_ARTISTS[i % 8], al = FAKE_AL[i % 12];
      this.tracks.push({ kind: 'track', uri: 'fake:track:' + i, id: String(i), name: sample(WORDS, ri(2, 3)).join(' '), sub: a, artist: a,
        artist_id: a, album: al, album_id: al, image: 'fake:album:' + al, duration_ms: ri(150, 300) * 1000 });
    }
    Object.assign(this.tracks[0], { name: 'Golden Hour Avenue', artist: 'Nova Lines', sub: 'Nova Lines', album: 'Sunset Tapes', image: 'fake:album:Sunset Tapes' });
    this.playlists = FAKE_PL.map((n, i) => ({ kind: 'playlist', uri: 'fake:playlist:' + i, id: String(i), name: n, sub: ri(20, 150) + ' songs', image: 'fake:pl:' + n, mine: i % 3 !== 2 }));
    this.albums = FAKE_AL.map((n, i) => ({ kind: 'album', uri: 'fake:album:' + n, id: n, name: n, sub: FAKE_ARTISTS[i % 8], image: 'fake:album:' + n }));
    this.liked = new Set(this.tracks.filter((t, i) => i % 3 === 0).map((t) => t.uri));
    this.devices = [
      { id: 'pc', name: 'This PC', type: 'Computer', active: true, volume: 68, supports_volume: true },
      { id: 'lr', name: 'Living Room', type: 'Speaker', active: false, volume: 40, supports_volume: true },
      { id: 'ph', name: 'My Phone', type: 'Smartphone', active: false, volume: 80, supports_volume: false }];
    this.order = this._ctxOrder(this.playlists[0].uri); this.pos = 0;
    this.extra = [];
    this.st = Object.assign(emptyState(), { is_playing: true, progress_ms: 102000, shuffle: true, repeat: 'context', volume: 68,
      context_uri: this.playlists[0].uri, context_name: this.playlists[0].name });
    this._setTrack();
  }
  _ctxOrder(uri) {
    if (uri.includes(':album:')) { const al = uri.split(':').pop(); return this.tracks.map((t, i) => i).filter((i) => this.tracks[i].album === al).slice(0, 12); }
    const n = strHash(uri) % 60; const out = [0]; for (let i = n; i < n + 29; i++) if (i) out.push(i); return out;
  }
  _setTrack() { const t = this.tracks[this.order[this.pos % this.order.length]]; Object.assign(this.st, { track: t, liked: this.liked.has(t.uri), device: this.devices.find((d) => d.active).name }); }
  _tick() {
    const st = this.st;
    if (!st.is_playing) return;
    let p = progressNow(st);
    if (p >= st.track.duration_ms) { this.pos++; this._setTrack(); p = 0; }
    st.progress_ms = p; st.ts = now();
  }
  async accountName() { return 'Demo (no Spotify login)'; }
  async playback() { this._tick(); return Object.assign({}, this.st); }
  async queue() {
    const out = [];
    for (let i = this.pos + 1; i < this.order.length && out.length < 20; i++) out.push(this.tracks[this.order[i]]);
    // like Spotify, the queue also holds songs that are not from the album or playlist (autoplay, queued by hand)
    for (let i = 0; out.length < 20; i++) out.push(this.tracks[(strHash(this.st.track.uri) + i * 7) % 120]);
    return out;
  }
  async listDevices() { return this.devices.map((d) => Object.assign({}, d)); }
  async listPlaylists() { return this.playlists; }
  async listAlbums() { return this.albums; }
  async listLiked() { return this.tracks.filter((t) => this.liked.has(t.uri)).slice(0, 50); }
  async contextTracks(ctx) { return this._ctxOrder(ctx.uri).map((i) => this.tracks[i]); }
  async contextTrackList(uri) { return this._ctxOrder(uri).map((i) => this.tracks[i]); }
  async artistTracks(a) { return this.tracks.filter((t) => t.artist === a.artist).slice(0, 10); }
  async artistAlbums(artist) {
    const out = this.albums.map((a, i) => Object.assign({}, a, { sub: 'Album · ' + (2010 + i) })).filter((a, i) => this.albums[i].sub === artist.name);
    ['Paper', 'Static', 'Harbor', 'Neon'].forEach((w, i) => out.push({ kind: 'album', uri: `fake:album:${artist.name} EP ${i}`, id: `${artist.name} EP ${i}`,
      name: w + ' EP', sub: 'Single/EP · ' + (2015 + i), image: `fake:album:${artist.name}${i}` }));
    return out;
  }
  async albumTracks(t) { return this.tracks.filter((x) => x.album === t.album).slice(0, 12); }
  async search(q, kind) {
    q = q.toLowerCase().trim();
    if (!q) return [];
    let out = [];
    if (kind === 'all' || kind === 'artist') out = out.concat(FAKE_ARTISTS.filter((a) => a.toLowerCase().includes(q)).map((a) => ({ kind: 'artist', uri: 'fake:artist:' + a, id: a, name: a, sub: 'Artist', image: 'fake:artist:' + a })));
    if (kind === 'all' || kind === 'track') out = out.concat(this.tracks.filter((t) => t.name.toLowerCase().includes(q) || t.artist.toLowerCase().includes(q)).slice(0, 10).map((t) => Object.assign({}, t, { sub: 'Song · ' + t.artist })));
    if (kind === 'all' || kind === 'album') out = out.concat(this.albums.filter((a) => a.name.toLowerCase().includes(q) || a.sub.toLowerCase().includes(q)).map((a) => Object.assign({}, a, { sub: 'Album · ' + a.sub })));
    if (kind === 'all' || kind === 'playlist') out = out.concat(this.playlists.filter((p) => p.name.toLowerCase().includes(q)).map((p) => Object.assign({}, p, { sub: 'Playlist' })));
    return out.slice(0, 20);
  }
  likedCached(uri) { return this.liked.has(uri); }
  async setPlaying(on) { this._tick(); this.st.is_playing = on; this.st.ts = now(); }
  async next() { this.pos++; this._setTrack(); Object.assign(this.st, { progress_ms: 0, ts: now() }); }
  async previous() {
    if (progressNow(this.st) > 3000) { Object.assign(this.st, { progress_ms: 0, ts: now() }); return; }
    this.pos = Math.max(0, this.pos - 1); this._setTrack(); Object.assign(this.st, { progress_ms: 0, ts: now() });
  }
  async seek(ms) { Object.assign(this.st, { progress_ms: Math.max(0, ms), ts: now() }); }
  async setVolume(v, id) {
    const act = this.devices.find((d) => d.active);
    for (const d of this.devices) if ((id && d.id === id) || (!id && d.active)) d.volume = v | 0;
    if (!id || id === act.id) this.st.volume = v | 0;
  }
  async setShuffle(on) { this.st.shuffle = on; }
  async setRepeat(m) { this.st.repeat = m; }
  async setLiked(uri, on) { on ? this.liked.add(uri) : this.liked.delete(uri); if (this.st.track && this.st.track.uri === uri) this.st.liked = on; }
  async playContext(ctx, offsetUri) {
    this.order = this._ctxOrder(ctx.uri);
    const j = offsetUri ? this.order.findIndex((i) => this.tracks[i].uri === offsetUri) : -1;
    if (offsetUri && j < 0) { const k = this.tracks.findIndex((t) => t.uri === offsetUri); if (k >= 0) this.order.unshift(k); }
    this.pos = Math.max(0, j);
    Object.assign(this.st, { context_uri: ctx.uri, context_name: ctx.name, is_playing: true, progress_ms: 0, ts: now() });
    this._setTrack();
  }
  async playTracks(tracks, index, name) {
    const ids = tracks.filter((t) => t.uri.startsWith('fake:track')).map((t) => +t.id);
    if (ids.length) { this.order = ids; this.pos = index || 0; }
    Object.assign(this.st, { context_uri: null, context_name: name || '', is_playing: true, progress_ms: 0, ts: now() });
    this._setTrack();
  }
  async enqueue(it) { return it.kind === 'track' ? 1 : 12; }
  async transfer(id) {
    for (const d of this.devices) d.active = d.id === id;
    const a = this.devices.find((d) => d.active); this.st.device = a.name; this.st.volume = a.volume;
  }
  async addToPlaylist() {}
  async skipTo(n) { this.pos += n; this._setTrack(); Object.assign(this.st, { progress_ms: 0, ts: now() }); }
}

// ------------------------------------------------------------------ Spotify (browser, PKCE)
const API = 'https://api.spotify.com/v1';
const AUTH_URL = 'https://accounts.spotify.com/authorize';
const TOKEN_URL = 'https://accounts.spotify.com/api/token';
const SCOPES = ['user-read-playback-state', 'user-modify-playback-state', 'user-read-currently-playing',
  'playlist-read-private', 'playlist-read-collaborative', 'playlist-modify-private',
  'playlist-modify-public', 'user-library-read', 'user-library-modify'].join(' ');
const LS = { client: 'p2s.clientId', token: 'p2s.token', verifier: 'p2s.verifier', state: 'p2s.state', pins: 'p2s.pins', cfg: 'p2s.cfg' };

function redirectUri() { return location.origin + location.pathname; }
function b64url(buf) { return btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''); }

const SpotifyAuth = {
  clientId() { return localStorage.getItem(LS.client) || ''; },
  token() { try { return JSON.parse(localStorage.getItem(LS.token) || 'null'); } catch (e) { return null; } },
  loggedIn() { const t = this.token(); return !!(t && t.refresh_token && this.clientId()); },
  logout() { localStorage.removeItem(LS.token); },
  async login(clientId) {
    localStorage.setItem(LS.client, clientId);
    const verifier = b64url(crypto.getRandomValues(new Uint8Array(64)));
    const challenge = b64url(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier)));
    const state = b64url(crypto.getRandomValues(new Uint8Array(16)));
    sessionStorage.setItem(LS.verifier, verifier); sessionStorage.setItem(LS.state, state);
    const p = new URLSearchParams({ client_id: clientId, response_type: 'code', redirect_uri: redirectUri(),
      code_challenge_method: 'S256', code_challenge: challenge, scope: SCOPES, state });
    location.assign(AUTH_URL + '?' + p);
  },
  /** Finishes the login when Spotify redirects back here with ?code=. Returns an error text or null. */
  async handleRedirect() {
    const q = new URLSearchParams(location.search);
    if (!q.has('code') && !q.has('error')) return null;
    history.replaceState(null, '', location.pathname + location.hash);
    if (q.get('error')) return 'Spotify login refused: ' + q.get('error');
    if (q.get('state') !== sessionStorage.getItem(LS.state)) return 'Spotify login failed (state mismatch). Try again.';
    const r = await fetch(TOKEN_URL, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ grant_type: 'authorization_code', code: q.get('code'), redirect_uri: redirectUri(),
        client_id: this.clientId(), code_verifier: sessionStorage.getItem(LS.verifier) || '' }) });
    if (!r.ok) return 'Token exchange failed: ' + r.status + ' ' + (await r.text()).slice(0, 160);
    const tok = await r.json();
    tok.expires_at = now() + tok.expires_in - 60;
    localStorage.setItem(LS.token, JSON.stringify(tok));
    return null;
  },
  async accessToken(force) {
    let tok = this.token();
    if (!tok) throw new BackendError('Not logged in to Spotify');
    if (force || now() >= (tok.expires_at || 0)) {
      if (!this._refreshing) {
        this._refreshing = (async () => {
          const r = await fetch(TOKEN_URL, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: new URLSearchParams({ grant_type: 'refresh_token', refresh_token: tok.refresh_token, client_id: this.clientId() }) });
          if (!r.ok) { if (r.status === 400) this.logout(); throw new BackendError('Spotify login expired, connect again'); }
          const n = await r.json();
          n.refresh_token = n.refresh_token || tok.refresh_token;
          n.expires_at = now() + n.expires_in - 60;
          localStorage.setItem(LS.token, JSON.stringify(n));
        })().finally(() => { this._refreshing = null; });
      }
      await this._refreshing;
      tok = this.token();
    }
    return tok.access_token;
  }
};

async function sp(method, path, params, body) {
  let url = path.startsWith('http') ? path : API + path;
  if (params) { const q = new URLSearchParams(); for (const [k, v] of Object.entries(params)) if (v != null) q.set(k, v); url += '?' + q; }
  for (let attempt = 0; attempt < 3; attempt++) {
    const r = await fetch(url, { method, headers: Object.assign({ Authorization: 'Bearer ' + await SpotifyAuth.accessToken(attempt > 0 && attempt === 1 && sp._401) },
      body ? { 'Content-Type': 'application/json' } : {}), body: body ? JSON.stringify(body) : undefined });
    sp._401 = false;
    if (r.status === 429) { await new Promise((res) => setTimeout(res, Math.min(10, +(r.headers.get('Retry-After') || 1)) * 1000)); continue; }
    if (r.status === 401 && attempt === 0) { sp._401 = true; continue; }
    const text = await r.text();
    if (r.status >= 400) {
      if (r.status === 404 && text.includes('NO_ACTIVE_DEVICE')) throw new BackendError('No active Spotify device. Start playing in Spotify once.');
      if (r.status === 403 && text.toUpperCase().includes('PREMIUM')) throw new BackendError('Spotify Premium is needed for playback control.');
      if (r.status === 403 && text.toLowerCase().includes('restriction')) throw new BackendError('Spotify refused: not allowed on this device right now.');
      if (r.status === 403) throw new BackendError('Spotify refused (403). Is your account on the app\'s user list?');
      throw new BackendError('Spotify error ' + r.status);
    }
    if (!text) return null;
    try { return JSON.parse(text); } catch (e) { return null; }
  }
  throw new BackendError('Spotify is rate limiting, try again in a moment');
}

function pickImg(images, prefer = 300) {
  if (!images || !images.length) return null;
  return images.slice().sort((a, b) => Math.abs((a.width || prefer) - prefer) - Math.abs((b.width || prefer) - prefer))[0].url;
}
function toTrack(t) {
  if (!t) return null;
  if (t.type === 'episode') {
    const show = t.show || {};
    return { kind: 'track', uri: t.uri, id: t.id, name: t.name, sub: show.name || '', artist: show.name || '', artist_id: null,
      album: show.name || '', album_id: null, image: pickImg(t.images || show.images), duration_ms: t.duration_ms || 1 };
  }
  const artists = t.artists || [], album = t.album || {};
  return { kind: 'track', uri: t.uri, id: t.id, name: t.name, sub: artists.map((a) => a.name).join(', '),
    artist: artists[0] ? artists[0].name : '', artist_id: artists[0] ? artists[0].id : null, album: album.name || '',
    album_id: album.id || null, image: pickImg(album.images), duration_ms: t.duration_ms || 1 };
}

class SpotifyBackend {
  constructor() { this.name = 'Spotify'; this.me = null; this.ctxNames = {}; this.likedCache = {}; this.lastVolume = 50; this.lastDevice = null; }
  async getMe() { if (!this.me) this.me = await sp('GET', '/me'); return this.me; }
  async accountName() { const m = (await this.getMe()) || {}; return m.display_name || m.id || 'Spotify'; }
  async playback() {
    const pb = await sp('GET', '/me/player', { additional_types: 'track,episode' });
    const st = emptyState();
    if (!pb) { st.volume = this.lastVolume; return st; }
    const dev = pb.device || {}, tr = toTrack(pb.item);
    Object.assign(st, { track: tr, is_playing: !!pb.is_playing, progress_ms: pb.progress_ms || 0, ts: now(), shuffle: !!pb.shuffle_state,
      repeat: pb.repeat_state || 'off', volume: dev.volume_percent != null ? dev.volume_percent : this.lastVolume, device: dev.name });
    this.lastVolume = st.volume; this.lastDevice = dev.id;
    const ctx = pb.context || {};
    st.context_uri = ctx.uri || null;
    st.context_name = this.ctxNames[ctx.uri] || '';
    if (ctx.type === 'collection') st.context_name = 'Liked Songs';
    else if (ctx.uri && !st.context_name && ctx.type === 'album' && tr && tr.album_id === ctx.uri.split(':').pop()) st.context_name = this.ctxNames[ctx.uri] = tr.album;
    else if (ctx.uri && !st.context_name && ctx.type === 'playlist') this._nameOf(ctx.uri);
    if (tr) st.liked = await this.isLiked(tr.uri);
    return st;
  }
  _nameOf(uri) {
    if (this.ctxNames[uri] !== undefined) return;
    this.ctxNames[uri] = '';
    sp('GET', '/playlists/' + uri.split(':').pop(), { fields: 'name' }).then((r) => { if (r && r.name) this.ctxNames[uri] = r.name; }).catch(() => {});
  }
  async isLiked(uri) {
    if (uri.startsWith('spotify:local')) return false;
    if (!(uri in this.likedCache)) {
      try { const r = await sp('GET', '/me/library/contains', { uris: uri }); this.likedCache[uri] = !!(r && r[0]); }
      catch (e) { this.likedCache[uri] = false; }
    }
    return this.likedCache[uri];
  }
  likedCached(uri) { return !!this.likedCache[uri]; }
  async queue() { const q = (await sp('GET', '/me/player/queue')) || {}; return (q.queue || []).map(toTrack).filter(Boolean); }
  async listDevices() {
    const r = (await sp('GET', '/me/player/devices')) || {};
    return (r.devices || []).map((d) => ({ id: d.id, name: d.name, type: d.type || '', active: !!d.is_active, volume: d.volume_percent || 0,
      supports_volume: d.supports_volume !== false }));
  }
  async listPlaylists() {
    const me = ((await this.getMe()) || {}).id, out = [];
    for (let off = 0; off < 200; off += 50) {
      const page = (await sp('GET', '/me/playlists', { limit: 50, offset: off })) || {};
      for (const p of page.items || []) {
        if (!p) continue;
        const count = (p.items || p.tracks || {}).total;
        out.push({ kind: 'playlist', uri: p.uri, id: p.id, name: p.name, sub: count != null ? count + ' songs' : ((p.owner || {}).display_name || ''),
          image: pickImg(p.images), mine: (p.owner || {}).id === me || !!p.collaborative });
        this.ctxNames[p.uri] = p.name;
      }
      if (!page.next) break;
    }
    return out;
  }
  async listAlbums() {
    const out = [];
    for (let off = 0; off < 200; off += 50) {
      const page = (await sp('GET', '/me/albums', { limit: 50, offset: off })) || {};
      for (const it of page.items || []) {
        const a = it.album || {};
        out.push({ kind: 'album', uri: a.uri, id: a.id, name: a.name, sub: (a.artists || []).map((x) => x.name).join(', '), image: pickImg(a.images) });
        this.ctxNames[a.uri] = a.name;
      }
      if (!page.next) break;
    }
    return out;
  }
  async listLiked() {
    let out = [];
    for (let offset = 0; offset < 200; offset += 50) {
      const page = (await sp('GET', '/me/tracks', { limit: 50, offset })) || {};
      out = out.concat((page.items || []).map((it) => toTrack(it.track)).filter(Boolean));
      if (!page.next) break;
    }
    for (const t of out) this.likedCache[t.uri] = true;
    return out;
  }
  async _album(id, name, image) {
    const page = (await sp('GET', `/albums/${id}/tracks`, { limit: 50 })) || {};
    return (page.items || []).map((t) => Object.assign(toTrack(Object.assign({}, t, { album: { name, id, images: [] } })), { image }));
  }
  async albumTracks(t) { return t.album_id ? this._album(t.album_id, t.album, t.image) : []; }
  async artistTracks(a) {
    const r = (await sp('GET', '/search', { q: `artist:"${a.artist || ''}"`, type: 'track', limit: 10 })) || {};
    return ((r.tracks || {}).items || []).filter(Boolean).map(toTrack);
  }
  async artistAlbums(artist) {
    const out = [];
    for (const [group, label] of [['album', 'Album'], ['single', 'Single/EP']]) {
      for (let off = 0; off < 50; off += 10) {
        const page = (await sp('GET', `/artists/${artist.id}/albums`, { include_groups: group, limit: 10, offset: off })) || {};
        for (const a of page.items || []) {
          const y = (a.release_date || '').slice(0, 4);
          out.push({ kind: 'album', uri: a.uri, id: a.id, name: a.name, sub: y ? `${label} · ${y}` : label, image: pickImg(a.images) });
          this.ctxNames[a.uri] = a.name;
        }
        if (!page.next) break;
      }
    }
    return out;
  }
  async contextTracks(ctx) {
    if (ctx.kind === 'album') return this._album(ctx.id, ctx.name, ctx.image);
    if (ctx.kind === 'playlist') {
      const page = (await sp('GET', `/playlists/${ctx.id}/items`, { limit: 50 })) || {};
      return (page.items || []).map((it) => toTrack(it.item || it.track)).filter(Boolean);
    }
    if (ctx.kind === 'artist') return this.artistTracks({ artist: ctx.name });
    return [];
  }
  async contextTrackList(uri, name, image) {
    const id = uri.split(':').pop();
    try {
      if (uri.includes(':album:')) return await this._album(id, name, image);
      let out = [];
      for (let off = 0; off < 500; off += 50) {
        const page = (await sp('GET', `/playlists/${id}/items`, { limit: 50, offset: off })) || {};
        out = out.concat((page.items || []).map((it) => toTrack(it.item || it.track)).filter(Boolean));
        if (!page.next) break;
      }
      return out;
    } catch (e) { return null; }
  }
  async search(q, kind) {
    q = q.trim();
    if (!q) return [];
    const types = kind === 'all' ? ['artist', 'track', 'album', 'playlist'] : [kind];
    const r = (await sp('GET', '/search', { q, type: types.join(','), limit: kind === 'all' ? 5 : 10 })) || {};
    let out = [];
    for (const t of types) {
      for (const it of ((r[t + 's'] || {}).items || [])) {
        if (!it) continue;
        let x;
        if (t === 'track') { x = toTrack(it); x.sub = 'Song · ' + x.artist; }
        else if (t === 'artist') x = { kind: 'artist', uri: it.uri, id: it.id, name: it.name, sub: 'Artist', image: pickImg(it.images, 160) };
        else if (t === 'album') x = { kind: 'album', uri: it.uri, id: it.id, name: it.name, sub: 'Album · ' + (it.artists || []).map((a) => a.name).join(', '), image: pickImg(it.images, 160) };
        else x = { kind: 'playlist', uri: it.uri, id: it.id, name: it.name, sub: 'Playlist', image: pickImg(it.images, 160) };
        if (!this.ctxNames[x.uri]) this.ctxNames[x.uri] = x.name;
        out.push(x);
      }
    }
    if (kind === 'all') {
      const b = ['artist', 'track', 'album', 'playlist'].map((k) => out.filter((x) => x.kind === k));
      const mix = []; for (let i = 0; i < 10; i++) for (const l of b) if (i < l.length) mix.push(l[i]);
      out = mix;
    }
    return out;
  }
  async _device() {
    if (this.lastDevice) return null;
    const devs = await this.listDevices();
    if (!devs.length) throw new BackendError('No Spotify device found. Open Spotify on a computer or phone.');
    return (devs.find((d) => d.type === 'Computer') || devs[0]).id;
  }
  async _play(body) { const dev = await this._device(); return sp('PUT', '/me/player/play', dev ? { device_id: dev } : null, body); }
  async setPlaying(on) { if (on) await this._play(null); else await sp('PUT', '/me/player/pause'); }
  async next() { await sp('POST', '/me/player/next'); }
  async previous() { await sp('POST', '/me/player/previous'); }
  async seek(ms) { await sp('PUT', '/me/player/seek', { position_ms: Math.max(0, ms | 0) }); }
  async setVolume(v, id) { await sp('PUT', '/me/player/volume', { volume_percent: clamp(v | 0, 0, 100), device_id: id || null }); if (!id) this.lastVolume = v | 0; }
  async setShuffle(on) { await sp('PUT', '/me/player/shuffle', { state: on ? 'true' : 'false' }); }
  async setRepeat(m) { await sp('PUT', '/me/player/repeat', { state: m }); }
  async setLiked(uri, on) { await sp(on ? 'PUT' : 'DELETE', '/me/library', { uris: uri }); this.likedCache[uri] = on; }
  async playContext(ctx, offsetUri) {
    if (ctx.kind === 'liked') { const t = await this.listLiked(); return this._play({ uris: t.map((x) => x.uri) }); }
    if (ctx.kind === 'artist') { const t = await this.artistTracks({ artist: ctx.name }); return this._play({ uris: t.map((x) => x.uri) }); }
    this.ctxNames[ctx.uri] = ctx.name;
    const body = { context_uri: ctx.uri };
    if (offsetUri) body.offset = { uri: offsetUri };
    return this._play(body);
  }
  async playTracks(tracks, index) { return this._play({ uris: tracks.map((t) => t.uri).slice(0, 100), offset: { position: index || 0 } }); }
  async enqueue(it) {
    if (it.kind === 'track') { await sp('POST', '/me/player/queue', { uri: it.uri }); return 1; }
    const tr = (await this.contextTracks(it)).slice(0, 20);
    for (const t of tr) await sp('POST', '/me/player/queue', { uri: t.uri });
    return tr.length;
  }
  async transfer(id) { await sp('PUT', '/me/player', null, { device_ids: [id], play: true }); this.lastDevice = id; }
  async addToPlaylist(pl, t) { await sp('POST', `/playlists/${pl.id}/items`, null, { uris: [t.uri] }); }
  async skipTo(n) { for (let i = 0; i < n; i++) await sp('POST', '/me/player/next'); }
}

// ------------------------------------------------------------------ jobs (one worker, like app.Jobs)
class Jobs {
  constructor(onError) { this.q = []; this.keyed = new Map(); this.onError = onError; this.running = false; }
  add(fn, key) {
    if (key != null) { if (!this.keyed.has(key)) this.q.push({ key }); this.keyed.set(key, fn); }
    else this.q.push({ fn });
    this._run();
  }
  async _run() {
    if (this.running) return;
    this.running = true;
    while (this.q.length) {
      const it = this.q.shift();
      const fn = it.fn || this.keyed.get(it.key);
      if (it.key != null) this.keyed.delete(it.key);
      try { await fn(); }
      catch (e) { console.error(e); this.onError(e instanceof BackendError ? e.message : 'Something went wrong (see the console)'); }
    }
    this.running = false;
  }
  clear() { this.q = []; this.keyed.clear(); }
}

// ------------------------------------------------------------------ the app (port of app.py)
const C_OFF = 0, C_DIM = 101, C_WHITE = 102, C_GREEN = 103, C_RED = 104, C_AMBER = 105;
const REPEAT_CYCLE = ['off', 'context', 'track'];
const LIST_SCREENS = ['playlists', 'albums', 'liked', 'queue', 'list', 'addto', 'artist'];
const GREEN = [43, 217, 138], RED = [255, 90, 95], AMBER = [255, 181, 71], WHITE = [255, 255, 255], GREY = [176, 176, 176], DIM = [150, 150, 150], LINE = [38, 38, 38];
const SUB = [172, 172, 172], MUTE_T = [135, 135, 135]; // secondary text: 12 px and light enough to read from arm's length
// pages whose screen is the 6x8 pad grid: one cell per pad, same order
const GRIDS = ['playlists', 'albums', 'artist', 'addto'], GRID_ROWS = 6;
const UNDO_SECS = 10; // Undo reverts the last like / shuffle / repeat / mute for this long
const SONG_WHITE = [110, 110, 110]; // calmer white for song pads
const PAD_GREEN = [30, 215, 96], PAD_RED = [255, 60, 70];
const KEY_LABELS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q', 'R', 'S', 'T',
  'U', 'V', 'W', 'X', 'Y', 'Z', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', "'", '-', '&', '.',
  'Space', 'Erase', 'Clear', 'All', 'Artists', 'Songs', 'Albums', 'Lists'];
const BLUE_A = [22, 58, 120], BLUE_B = [50, 125, 205], GREY_A = [48, 48, 52], GREY_B = [92, 92, 98];
function keyColors(r, c, filt) {
  const alt = (r + c) % 2, fg = [244, 244, 244];
  if (r < 3 || (r === 3 && c < 2)) return [alt ? BLUE_B : BLUE_A, fg];
  if (r < 5) return [alt ? GREY_B : GREY_A, fg];
  if (c < 3) return [[122, 84, 20], fg];
  if (filt === c - 3) return [[233, 233, 233], [17, 17, 17]];
  return [[58, 58, 61], fg];
}

class App {
  constructor(backend, images) {
    this.TABS = [['nowplaying', 'Now Playing'], ['queue', 'Queue'], ['playlists', 'Playlists'], ['albums', 'Albums'],
      ['liked', 'Liked'], ['search', 'Search'], ['devices', 'Devices'], ['', '']];
    this.FILTERS = [['all', 'All types'], ['artist', 'Artists'], ['track', 'Songs'], ['album', 'Albums'], ['playlist', 'Playlists']];
    this.images = images;
    let cfg = {}; try { cfg = JSON.parse(localStorage.getItem(LS.cfg) || '{}'); } catch (e) { /* ignore */ }
    this.cfg = Object.assign({ pad_brightness: 100, display_brightness: 200 }, cfg);
    this.jobs = new Jobs((t) => this._jobError(t));
    this.colors = {};
    this.setBackend(backend);
    setInterval(() => this._poll(), 1000);
  }

  setBackend(b) {
    this.jobs.clear();
    this.b = b;
    this.gen = (this.gen || 0) + 1;
    this.account = b.name;
    this.state = emptyState();
    this.queue_items = []; this.playlists = []; this.albums = []; this.liked = []; this.devices = [];
    this.list_items = []; this.list_title = ''; this.list_ctx = null;
    this.artist = null; this.artist_items = [];
    this.history = []; this.screen = 'nowplaying';
    this.offsets = {}; this.sel = {};
    this.pad_mode = 'library';
    this.shift = false; this.select_held = false; this._select_used = false;
    this.muted = false; this.unmute_volume = 50;
    this.query = ''; this.search_filter = 0; this.search_results = []; this.search_offset = 0; this.search_busy = false; this._search_due = null;
    this.message = null; this.toast = null;
    this.banner = null; this.undo_action = null; this.help = false; this._setup_down = null;
    this._acc = {}; this._hold_poll_until = 0; this._last_track_uri = undefined;
    this._ctx_tracks = {}; this.np_browse = null; this.np_off = null;
    this.np_stack = []; // what the side panel showed before each Go to album (null = the queue)
    this._last_queue = 0; this._last_devices = 0; this._polling = false;
    const pinKey = LS.pins + (b instanceof FakeBackend ? '.demo' : '');
    try { this.pins = JSON.parse(localStorage.getItem(pinKey) || 'null') || Array(8).fill(null); } catch (e) { this.pins = Array(8).fill(null); }
    this._pinKey = pinKey;
    this.jobs.add(() => this._loadLibrary());
    this._poll();
  }
  off(s) { return this.offsets[s] || 0; }
  selOf(s) { return this.sel[s] || 0; }
  saveCfg() { localStorage.setItem(LS.cfg, JSON.stringify(this.cfg)); }
  showToast(text, secs = 3) { this.toast = [text, now() + secs]; }
  /** An error that stays until it is fixed (no device), instead of a 3 s toast. */
  _jobError(text) {
    if (/no active (spotify )?device/i.test(text)) this.banner = ['device', 'No Spotify device. Open Spotify on this PC or your phone, then press Play.'];
    else this.showToast(text);
  }

  async _loadLibrary() {
    const g = this.gen;
    try { const a = await this.b.accountName(); if (g === this.gen) this.account = a; } catch (e) { /* ignore */ }
    const pl = await this.b.listPlaylists(); if (g !== this.gen) return; this.playlists = pl;
    const al = await this.b.listAlbums(); if (g !== this.gen) return; this.albums = al;
  }

  async _poll() {
    if (this._polling || this.message) return;
    this._polling = true;
    const g = this.gen, b = this.b;
    try {
      if (now() >= this._hold_poll_until) {
        const st = await b.playback();
        if (g !== this.gen) return;
        if (this.banner && (this.banner[0] === 'network' || (this.banner[0] === 'device' && st.device))) this.banner = null;
        if (now() >= this._hold_poll_until) {
          if (this.muted && st.volume) this.muted = false;
          this.state = st;
        }
      }
      const t = this.state.track, uri = t && t.uri, n = now();
      if (uri !== this._last_track_uri || n - this._last_queue > 8) {
        if (uri !== this._last_track_uri) this.np_off = null;
        this._last_track_uri = uri; this._last_queue = n;
        const q = await b.queue(); if (g !== this.gen) return; this.queue_items = q;
        const ctx = this.state.context_uri || '';
        if ((ctx.includes(':playlist:') || ctx.includes(':album:')) && !(ctx in this._ctx_tracks)) {
          this._ctx_tracks[ctx] = null;
          const tl = await b.contextTrackList(ctx, this.state.context_name || '', t && t.image);
          if (g === this.gen) this._ctx_tracks[ctx] = tl;
        }
      }
      if (this.screen === 'devices' && n - this._last_devices > 3) {
        this._last_devices = n;
        const d = await b.listDevices(); if (g === this.gen) this.devices = d;
      }
    } catch (e) {
      if (e instanceof BackendError && g === this.gen) this._pollError = e.message;
      else if (e instanceof TypeError && g === this.gen) this.banner = ['network', "Can't reach Spotify. Check the internet connection; this goes away by itself."];
      console.warn('poll', e);
    } finally { this._polling = false; }
  }

  act(fn, hold = 1.5, key) { this._hold_poll_until = now() + hold; this.jobs.add(fn, key); }

  // ---------------------------------------------------------------- helpers
  /** Items on the pad grid of the current page (Playlists, Albums, Artist, Add to playlist). */
  padItems() { return GRIDS.includes(this.screen) ? this.listItemsFor(this.screen) : []; }
  gridIndex(r, c) { return this.off(this.screen) + r * 8 + c; }
  itemColor(it) {
    if (!it) return [50, 50, 50];
    if (this.colors[it.uri]) return this.colors[it.uri];
    if (!it.image) return [50, 50, 50];
    const px = this.images.pixels(it.image, 16);
    if (px === null) return [50, 50, 50];
    const c = px === false ? [110, 110, 115] : avgColor(px);
    this.colors[it.uri] = c;
    return c;
  }
  listItemsFor(scr) {
    switch (scr) {
      case 'playlists': return this.playlists;
      case 'albums': return this.albums;
      case 'liked': return this.liked;
      case 'queue': { const t = this.state.track; return (t ? [t] : []).concat(this.queue_items); }
      case 'list': return this.list_items;
      case 'artist': return this.artist_items;
      case 'addto': return this.playlists.filter((p) => p.mine);
      default: return [];
    }
  }
  listView() { return [this.listItemsFor(this.screen), this.off(this.screen), this.selOf(this.screen)]; }

  /** What the Now Playing side panel (and the pads under it) show. */
  panel() {
    const st = this.state, t = st.track, uri = t && t.uri;
    let ctx = this.np_browse;
    const cu = st.context_uri;
    if (!ctx && cu && (cu.includes(':album:') || cu.includes(':playlist:'))) {
      ctx = { kind: cu.includes(':album:') ? 'album' : 'playlist', uri: cu, id: cu.split(':').pop(),
        name: st.context_name || (cu.includes(':album:') ? (t && t.album) || 'Album' : 'Playlist') };
    }
    const tracks = ctx ? this._ctx_tracks[ctx.uri] : null;
    if (ctx && tracks && tracks.length) {
      const cur = tracks.findIndex((x) => x.uri === uri);
      let start = this.np_off != null ? this.np_off : Math.floor(Math.max(0, cur) / PANEL_ROWS) * PANEL_ROWS;
      start = Math.min(start, panelLast(tracks.length));
      return { title: ctx.name, tracks, start, ctx, cur };
    }
    let q = this.queue_items;
    if (ctx && ctx.kind === 'album' && !this.np_browse) q = q.filter((x) => x.album_id === ctx.id);
    if (ctx && this.np_browse) q = [];
    return { title: ctx ? ctx.name : (st.context_name || 'Up next'), tracks: q, start: this.np_off || 0, ctx: null, cur: -1, loading: !!ctx };
  }
  /** [songs, first shown, playing index] for the screen whose pads are song pads. */
  songView() {
    if (this.screen === 'queue') return [this.listItemsFor('queue'), this.off('queue'), this.state.track ? 0 : -1];
    if (TRACKLISTS.includes(this.screen)) {
      const items = this.listItemsFor(this.screen), t = this.state.track;
      return [items, this.off(this.screen), t ? items.findIndex((x) => x.uri === t.uri) : -1];
    }
    const pn = this.panel();
    return [pn.tracks, pn.start, pn.cur];
  }
  songAtPad(r, c) {
    const cols = songPadCols(this.screen);
    if (!cols || !cols.includes(c) || r >= PANEL_ROWS) return null;
    return this.songView()[1] + cols.indexOf(c) * PANEL_ROWS + r;
  }
  scrollPanel(n) { const p = this.panel(); this.np_off = clamp(p.start + n, 0, panelLast(p.tracks.length)); }
  browseAlbum() {
    const t = this.state.track;
    if (!t || !t.album_id) return;
    const prefix = t.uri.startsWith('fake:') ? 'fake:album:' : 'spotify:album:';
    const ctx = { kind: 'album', uri: prefix + t.album_id, id: t.album_id, name: t.album, image: t.image };
    if ((this.np_browse ? this.np_browse.uri : this.state.context_uri) === ctx.uri) { this.showToast('Already showing this album'); return; }
    this.np_stack.push(this.panel().ctx);
    this.np_browse = ctx; this.np_off = null;
    if (!(ctx.uri in this._ctx_tracks)) {
      const g = this.gen;
      this.jobs.add(async () => { const l = await this.b.contextTrackList(ctx.uri, ctx.name, ctx.image); if (g === this.gen) this._ctx_tracks[ctx.uri] = l; });
    }
  }
  /** Back / Undo on Now Playing: the side panel shows again what it showed before Go to album. */
  panelBack() {
    const prev = this.np_stack.length ? this.np_stack.pop() : null;
    this.np_browse = prev && prev.uri === this.state.context_uri ? null : prev;
    this.np_off = null;
  }
  /** Something new was started from another page: the side panel follows it again. */
  resetPanel() { this.np_browse = null; this.np_stack = []; this.np_off = null; }
  playFromPanel(k) {
    const p = this.panel();
    if (k >= p.tracks.length) return;
    const it = p.tracks[k];
    if (this.select_held) { this._select_used = true; return this.enqueue(it); }
    if (p.ctx) {
      const ctx = p.ctx;
      this.act(() => this.b.playContext(ctx, it.uri));
      this.state = Object.assign({}, this.state, { track: it, progress_ms: 0, ts: now(), is_playing: true, context_name: ctx.name, context_uri: ctx.uri });
      this.np_off = null;
    } else {
      const j = this.queue_items.indexOf(it);
      if (j < 0) return;
      this.act(() => this.b.skipTo(j + 1));
      this.state = Object.assign({}, this.state, { track: it, progress_ms: 0, ts: now(), is_playing: true });
      this.queue_items = this.queue_items.slice(j + 1);
      this.np_off = null;
    }
  }
  songTag(k) {
    if (this.screen === 'queue') {
      if (k === 0) return [this.state.is_playing ? 'PLAYING' : 'PAUSED', GREEN];
      return ['NEXT ' + k, GREY];
    }
    return ['#' + (k + 1), GREY];
  }
  emptyText() {
    return { liked: 'Loading Liked Songs…', queue: 'The queue is empty', addto: 'No playlists of yours', list: 'Loading…' }[this.screen] || 'Loading your library…';
  }
  topLabels() {
    const st = this.state, scr = this.screen;
    if (scr === 'nowplaying') {
      const rep = { off: ['Repeat off', 'dim'], context: ['Repeat all', 'green'], track: ['Repeat one', 'green'] };
      return [st.liked ? ['Liked', 'red'] : ['Like', null], st.shuffle ? ['Shuffle on', 'green'] : ['Shuffle off', null],
        rep[st.repeat] || ['Repeat off', null], ['Add to…', null], ['Go to album', null],
        ['Go to artist', null], this.muted ? ['Muted', 'amber'] : ['Mute', null], ['', null]];
    }
    if (scr === 'search') {
      if (this.searchWide()) {
        const out = this.search_results.slice(this.search_offset, this.search_offset + 8).map((r) => [r.kind === 'artist' ? 'Open' : 'Play', null]);
        while (out.length < 8) out.push(['', null]);
        return out;
      }
      const f = this.FILTERS[this.search_filter][1], rec = (this.cfg.recent || []).slice(0, 4).map((q) => [q, null, 'search']);
      while (rec.length < 4) rec.push(['', null]);
      return [[f, this.search_filter ? 'on' : null, 'filter'], ['Clear', null], ['', null], ['', null]].concat(rec);
    }
    if (scr === 'devices') {
      const out = [];
      for (let i = 0; i < 4; i++) { const dv = this.devices[i]; out.push(dv ? (dv.active ? ['Playing here', 'on'] : ['Play here', null]) : ['', null], ['', null]); }
      return out;
    }
    return Array(8).fill(['', null]); // grids and song pages: the pads do the work, no repeated labels
  }
  pageTitle() {
    if (this.screen === 'nowplaying' && this.np_stack.length) return 'Back'; // Go to album was used
    return { artist: (this.artist || {}).name || 'Artist', list: this.list_title, addto: 'Add to playlist', setup: 'Setup' }[this.screen] || '';
  }

  step() {
    if (this._setup_down && !this.help && now() - this._setup_down > 0.45) this.help = true;
    if (this._search_due && now() >= this._search_due) { this._search_due = null; this._runSearch(); }
  }

  // ---------------------------------------------------------------- navigation
  _snapshot() { const s = this.screen; return [s, this.list_items, this.list_title, this.list_ctx, this.artist, this.artist_items, this.off(s), this.selOf(s)]; }
  back() {
    if (!this.history.length) return;
    const h = this.history.pop();
    [this.screen, this.list_items, this.list_title, this.list_ctx, this.artist, this.artist_items] = h;
    this.offsets[h[0]] = h[6]; this.sel[h[0]] = h[7];
  }
  /** A tab: top level, so there is nothing to go back to afterwards. */
  goTab(scr) { this.go(scr, false); this.history = []; }
  go(scr, remember = true) {
    if (remember && scr !== this.screen) this.history = this.history.concat([this._snapshot()]).slice(-20);
    this.screen = scr;
    if (scr === 'liked' && !this.liked.length) this.jobs.add(async () => { this.liked = await this.b.listLiked(); });
    if (scr === 'devices') { this._last_devices = 0; this.jobs.add(async () => { this.devices = await this.b.listDevices(); }); }
    if (scr === 'queue') { this.offsets.queue = 0; this.sel.queue = 0; }
  }

  // ---------------------------------------------------------------- input
  onButton(name, pressed) {
    if (this.message) { if (pressed) { this.message = null; this._poll(); } return; }
    if (name === 'shift') { this.shift = pressed; return; }
    if (name === 'select') { this.select_held = pressed; if (pressed) this._select_used = false; return; } // hold Select + pad = queue it
    if (name === 'setup') { // short press = Setup page, hold = help map of this page
      if (pressed) this._setup_down = now();
      else {
        if (this.help) this.help = false;
        else if (this.screen === 'setup') { if (this.history.length) this.back(); else this.goTab('nowplaying'); }
        else this.go('setup');
        this._setup_down = null;
      }
      return;
    }
    if (!pressed) return;
    const st = this.state;
    if (name === 'play') this.shift ? this.seekTo(0) : this.togglePlay();
    else if (name === 'record') this.toggleLike();
    else if (name === 'accent') this.toggleShuffle();
    else if (name === 'repeat') this.cycleRepeat();
    else if (name === 'mute') this.toggleMute();
    else if (name === 'aleft') this.shift ? this.seekBy(-10000) : this.prev();
    else if (name === 'aright') this.shift ? this.seekBy(10000) : this.next();
    else if ((name === 'aup' || name === 'adown') && this.screen === 'nowplaying') this.scrollPanel(name === 'aup' ? -PANEL_SIZE : PANEL_SIZE);
    else if (name === 'aup' || name === 'adown') this.scroll(name === 'aup' ? -1 : 1);
    else if (name === 'layout') this.pad_mode = this.pad_mode === 'cover' ? 'library' : 'cover';
    else if (name === 'note') { this.pad_mode = 'library'; this.goTab('playlists'); }
    else if (name === 'session') { this.pad_mode = 'library'; this.goTab('albums'); }
    else if (['octup', 'octdown', 'pagel', 'pager'].includes(name) && songPadCols(this.screen)) {
      const cols = { octup: -1, octdown: 1, pagel: -4, pager: 4 }[name];
      if (TRACKLISTS.includes(this.screen)) this.scroll(cols); else this.scrollPanel(clamp(cols, -2, 2) * PANEL_ROWS);
    }
    else if (['octup', 'octdown', 'pagel', 'pager'].includes(name) && GRIDS.includes(this.screen)) this.scroll({ octup: -1, octdown: 1, pagel: -GRID_ROWS, pager: GRID_ROWS }[name]);
    else if (name === 'delete') { if (this.screen === 'search') this.setQuery(this.query.slice(0, -1)); }
    else if (name === 'addtrack') { if (st.track) this.go('addto'); }
    else if (['clip', 'browse', 'mix', 'device'].includes(name)) this.goTab({ clip: 'nowplaying', browse: 'playlists', mix: 'queue', device: 'devices' }[name]);
    else if (name === 'user') this.message = ['Push handed back', 'On the real Push, Live (or nothing) gets it now. Press any button to come back.', GREY];
    else if (name === 'undo' && this.canUndoAction()) { const [label, fn] = this.undo_action; this.undo_action = null; fn(); this.showToast('Undone: ' + label); }
    else if ((name === 'undo' || name === 'low7') && this.screen === 'nowplaying' && this.np_stack.length) this.panelBack();
    else if (name === 'undo' || (name === 'low7' && this.history.length)) this.back();
    else if (/^low\d$/.test(name)) { const k = this.TABS[+name[3]][0]; if (k) this.goTab(k); }
    else if (/^up\d$/.test(name)) this.onUpper(+name[2]);
    else if (/^sc\d$/.test(name)) this.onScene(+name[2]);
  }

  onUpper(i) {
    const scr = this.screen, st = this.state, t = st.track;
    if (scr === 'nowplaying') {
      if (i === 0) this.toggleLike();
      else if (i === 1) this.toggleShuffle();
      else if (i === 2) this.cycleRepeat();
      else if (i === 3 && t) this.go('addto');
      else if (i === 4 && t) this.browseAlbum();
      else if (i === 5 && t) this.openArtist({ kind: 'artist', id: t.artist_id, name: t.artist });
      else if (i === 6) this.toggleMute();
      return;
    }
    if (scr === 'search') {
      if (this.searchWide()) { const k = this.search_offset + i; if (k < this.search_results.length) { this.rememberSearch(); this.activate(this.search_results[k]); } return; }
      if (i === 0) { this.search_filter = (this.search_filter + 1) % this.FILTERS.length; this._search_due = now(); }
      else if (i === 1) this.setQuery('');
      else if (i >= 4) { const rec = this.cfg.recent || []; if (i - 4 < rec.length) { this.setQuery(rec[i - 4]); this._search_due = now(); } }
      return;
    }
    if (scr === 'devices') {
      const k = i >> 1;
      if (i % 2 === 0 && k < this.devices.length) {
        const dv = this.devices[k];
        for (const d of this.devices) d.active = d === dv;
        this.act(() => this.b.transfer(dv.id));
        this.showToast('Playing on ' + dv.name);
      }
      return;
    }
  }
  /** Results take the whole screen once you typed 2 letters and something came back. */
  searchWide() { return this.query.length >= 2 && this.search_results.length > 0; }
  rememberSearch() {
    const q = this.query.trim();
    if (q.length < 2) return;
    this.cfg.recent = [q].concat((this.cfg.recent || []).filter((x) => x.toLowerCase() !== q.toLowerCase())).slice(0, 8);
    this.saveCfg();
  }
  canUndoAction() { return !!this.undo_action && now() - this.undo_action[2] < UNDO_SECS; }
  rememberUndo(label, fn) { this.undo_action = [label, fn, now()]; }

  activateListItem(k) {
    const scr = this.screen, items = this.listItemsFor(scr), it = items[k];
    if (this.select_held && scr !== 'addto') { this._select_used = true; return this.enqueue(it); }
    if (scr === 'addto') {
      const t = this.state.track;
      if (t) { this.act(() => this.b.addToPlaylist(it, t), 0); this.showToast('Added to ' + it.name); }
      if (this.history.length) this.back(); else this.goTab('nowplaying');
    } else if (scr === 'playlists' || scr === 'albums') this.playContext(it);
    else if (scr === 'artist') {
      if (it.kind === 'artist_songs') { const a = this.artist; this.openTracks(a.name, () => this.b.artistTracks({ artist: a.name })); }
      else if (this.shift) this.playContext(it);
      else this.openTracks(it.name, () => this.b.contextTracks(it), it);
    } else if (scr === 'list' && this.list_ctx) {
      this.resetPanel();
      const ctx = this.list_ctx;
      this.act(() => this.b.playContext(ctx, it.uri));
      this.state = Object.assign({}, this.state, { track: it, progress_ms: 0, ts: now(), is_playing: true, context_name: ctx.name, context_uri: ctx.uri });
    } else if (scr === 'queue') {
      if (k > 0) {
        this.act(() => this.b.skipTo(k));
        this.state = Object.assign({}, this.state, { track: it, progress_ms: 0, ts: now(), is_playing: true });
        this.queue_items = this.queue_items.slice(k);
      }
    } else if (scr === 'liked' || scr === 'list') {
      const name = scr === 'liked' ? 'Liked Songs' : this.list_title;
      this.resetPanel();
      this.act(() => this.b.playTracks(items, k, name));
      this.state = Object.assign({}, this.state, { track: it, progress_ms: 0, ts: now(), is_playing: true, context_name: name, context_uri: null });
    }
  }
  activate(it) {
    if (this.select_held) { this._select_used = true; return this.enqueue(it); }
    if (it.kind === 'artist') this.openArtist(it);
    else if (it.kind === 'track') {
      this.resetPanel();
      this.act(() => this.b.playTracks([it], 0, it.name));
      this.state = Object.assign({}, this.state, { track: it, progress_ms: 0, ts: now(), is_playing: true, context_uri: null, context_name: '' });
      this.go('nowplaying');
    } else this.playContext(it);
  }
  openTracks(title, loader, ctx = null) {
    this.go('list');
    this.list_items = []; this.list_title = title; this.list_ctx = ctx;
    this.offsets.list = 0; this.sel.list = 0;
    this.jobs.add(async () => { const items = await loader(); if (this.list_title === title) this.list_items = items; });
  }
  openArtist(artist) {
    this.go('artist');
    this.artist = artist;
    const songs = { kind: 'artist_songs', uri: 'songs:' + artist.name, name: 'Songs', sub: artist.name, image: artist.image };
    this.artist_items = [songs];
    this.offsets.artist = 0; this.sel.artist = 0;
    this.jobs.add(async () => {
      if (!artist.id) return;
      const items = await this.b.artistAlbums(artist);
      if (this.artist === artist) this.artist_items = [songs].concat(items);
    });
  }
  playContext(it) {
    this.act(() => this.b.playContext(it));
    this.state = Object.assign({}, this.state, { context_uri: it.uri, context_name: it.name, is_playing: true });
    this.resetPanel();
    this.go('nowplaying');
  }
  enqueue(it) {
    this.jobs.add(async () => {
      const n = await this.b.enqueue(it);
      this.showToast((n || 0) > 1 ? `Added ${n} songs to the queue` : 'Added to the queue');
      this._last_queue = 0;
    });
  }
  onScene(i) {
    if (this.shift) {
      const st = this.state;
      let pin = null;
      if (st.context_uri) {
        pin = this.playlists.concat(this.albums).find((x) => x.uri === st.context_uri) ||
          { kind: st.context_uri.includes(':playlist:') ? 'playlist' : 'album', uri: st.context_uri, id: st.context_uri.split(':').pop(),
            name: st.context_name || 'Pinned', image: (st.track || {}).image };
      } else if (st.track) pin = st.track;
      if (pin) {
        this.pins[i] = { kind: pin.kind, uri: pin.uri, id: pin.id, name: pin.name, image: pin.image, sub: pin.sub };
        localStorage.setItem(this._pinKey, JSON.stringify(this.pins));
        this.showToast(`Pinned ${pin.name} to scene ${i + 1}`);
      }
      return;
    }
    const pin = this.pins[i];
    if (pin) pin.kind === 'track' ? this.activate(pin) : this.playContext(pin);
    else this.showToast('Shift + this button pins what is playing');
  }
  onPad(r, c) {
    if (this.message) { this.message = null; return; }
    if (this.pad_mode === 'cover') { this.pad_mode = 'library'; return; }
    if (r < 6 && this.screen === 'search') {
      const k = KEY_LABELS[r * 8 + c];
      if (r < 5) this.setQuery(this.query + k);
      else if (k === 'Space') this.setQuery(this.query + ' ');
      else if (k === 'Erase') this.setQuery(this.query.slice(0, -1));
      else if (k === 'Clear') this.setQuery('');
      else { this.search_filter = c - 3; this._search_due = now(); }
      return;
    }
    if (songPadCols(this.screen)) {
      if (r < 6) {
        const k = this.songAtPad(r, c);
        if (k != null) {
          if (TRACKLISTS.includes(this.screen)) { if (k < this.listItemsFor(this.screen).length) { this.sel[this.screen] = k; this.activateListItem(k); } }
          else this.playFromPanel(k);
        }
        return;
      }
    }
    if (r < 6) {
      // grids: each pad is the item drawn at the same place on the screen
      if (GRIDS.includes(this.screen)) { const k = this.gridIndex(r, c); if (k < this.padItems().length) this.activateListItem(k); }
      return;
    }
    if (r === 6) { const t = this.state.track; if (t) this.seekTo(t.duration_ms * c / 8); return; }
    [() => this.prev(), () => this.togglePlay(), () => this.next(), () => this.toggleShuffle(), () => this.cycleRepeat(), () => this.toggleLike(),
      () => this.setVolume(this.state.volume - 5), () => this.setVolume(this.state.volume + 5)][c]();
  }
  _ticks(key, delta, per) {
    this._acc[key] = (this._acc[key] || 0) + delta;
    const s = Math.trunc(this._acc[key] / per);
    this._acc[key] -= s * per;
    return s;
  }
  onEncoder(name, delta) {
    if (this.message) return;
    const scr = this.screen;
    if (name === 'master') return this.setVolume(this.state.volume + delta);
    if (name === 'swing') return this.seekBy(delta * 500);
    if (scr === 'nowplaying') {
      if (name === 'e0') this.seekBy(delta * 2000);
      else if (name === 'e1') { const n = this._ticks('skip', delta, 6); for (let i = 0; i < Math.abs(n); i++) n > 0 ? this.next() : this.prev(); }
      else if (name === 'e7') this.setVolume(this.state.volume + delta);
      else if (['e4', 'e5', 'e6'].includes(name)) { const n = this._ticks('panel', delta, 4); if (n) this.scrollPanel(n * PANEL_ROWS); }
      return;
    }
    if (scr === 'devices') {
      if (['e0', 'e2', 'e4', 'e6'].includes(name)) {
        const k = +name[1] >> 1, dv = this.devices[k];
        if (dv && dv.supports_volume !== false) {
          dv.volume = clamp(dv.volume + delta, 0, 100);
          if (dv.active) this.state = Object.assign({}, this.state, { volume: dv.volume });
          const v = dv.volume, id = dv.id;
          this.act(() => this.b.setVolume(v, id), 1.5, 'devvol' + id);
        }
      }
      return;
    }
    if (scr === 'setup') {
      if (name === 'e0') { this.cfg.pad_brightness = clamp(this.cfg.pad_brightness + delta, 5, 127); this.saveCfg(); }
      else if (name === 'e1') { this.cfg.display_brightness = clamp(this.cfg.display_brightness + delta * 2, 10, 255); this.saveCfg(); }
      return;
    }
    if (scr === 'search') {
      const n = this._ticks('scroll', delta, 4);
      if (n) this.search_offset = clamp(this.search_offset + n, 0, Math.max(0, this.search_results.length - (this.searchWide() ? 8 : 4)));
      return;
    }
    if (TRACKLISTS.includes(scr) || GRIDS.includes(scr)) { const n = this._ticks('scroll', delta, 4); if (n) this.scroll(n); }
  }
  onTouch() { /* touching an encoder no longer selects: pads are the one way to choose */ }
  scroll(n) {
    const scr = this.screen, items = this.listItemsFor(scr);
    if (TRACKLISTS.includes(scr)) {
      const last = Math.max(0, Math.ceil((items.length - QUEUE_SIZE) / PANEL_ROWS) * PANEL_ROWS);
      this.offsets[scr] = clamp(this.off(scr) + n * PANEL_ROWS, 0, last);
      const off = this.off(scr);
      this.sel[scr] = clamp(this.selOf(scr), off, off + QUEUE_SIZE - 1);
      return;
    }
    if (GRIDS.includes(scr)) { // n rows of 8
      const rows = Math.ceil(items.length / 8);
      this.offsets[scr] = clamp(this.off(scr) / 8 + n, 0, Math.max(0, rows - GRID_ROWS)) * 8;
    } else if (scr === 'nowplaying') this.scrollPanel(n * PANEL_SIZE);
    else if (scr === 'search') this.search_offset = clamp(this.search_offset + n, 0, Math.max(0, this.search_results.length - (this.searchWide() ? 8 : 4)));
  }
  moveSel(n) {
    const scr = this.screen;
    if (scr === 'search') { this.search_offset = clamp(this.search_offset + n, 0, Math.max(0, this.search_results.length - 4)); return; }
    if (!LIST_SCREENS.includes(scr)) return;
    const items = this.listItemsFor(scr);
    if (!items.length) return;
    const s = clamp(this.selOf(scr) + n, 0, items.length - 1);
    this.sel[scr] = s;
    if (TRACKLISTS.includes(scr)) {
      if (s < this.off(scr)) this.offsets[scr] = Math.floor(s / PANEL_ROWS) * PANEL_ROWS;
      else if (s >= this.off(scr) + QUEUE_SIZE) this.offsets[scr] = (Math.floor(s / PANEL_ROWS) + 1) * PANEL_ROWS - QUEUE_SIZE;
      return;
    }
    if (s < this.off(scr)) this.offsets[scr] = s;
    else if (s > this.off(scr) + 7) this.offsets[scr] = s - 7;
  }

  // ---------------------------------------------------------------- actions
  togglePlay() {
    const on = !this.state.is_playing;
    this.state = Object.assign({}, this.state, { progress_ms: progressNow(this.state), ts: now(), is_playing: on });
    this.act(() => this.b.setPlaying(on));
  }
  next() {
    if (this.queue_items.length) {
      const nx = this.queue_items[0];
      this.state = Object.assign({}, this.state, { track: nx, progress_ms: 0, ts: now(), liked: this.b.likedCached(nx.uri) });
      this.queue_items = this.queue_items.slice(1);
    }
    this.act(() => this.b.next());
  }
  prev() { this.state = Object.assign({}, this.state, { progress_ms: 0, ts: now() }); this.act(() => this.b.previous()); }
  seekTo(ms) {
    const t = this.state.track;
    if (!t) return;
    ms = clamp(ms, 0, t.duration_ms - 1000);
    this.state = Object.assign({}, this.state, { progress_ms: ms, ts: now() });
    this.act(() => this.b.seek(ms), 1.5, 'seek');
  }
  seekBy(d) { this.seekTo(progressNow(this.state) + d); }
  setVolume(v) {
    v = clamp(Math.round(v), 0, 100);
    this.muted = false;
    this.state = Object.assign({}, this.state, { volume: v });
    this.act(() => this.b.setVolume(v), 1.5, 'volume');
  }
  toggleMute() { this.rememberUndo(this.muted ? 'mute' : 'unmute', () => this._toggleMute()); this._toggleMute(); }
  _toggleMute() {
    if (this.muted) this.setVolume(this.unmute_volume || 50);
    else {
      this.unmute_volume = this.state.volume || 50;
      this.state = Object.assign({}, this.state, { volume: 0 });
      this.act(() => this.b.setVolume(0), 1.5, 'volume');
      this.muted = true;
    }
  }
  toggleShuffle() { this.rememberUndo('shuffle ' + (this.state.shuffle ? 'on' : 'off'), () => this._toggleShuffle()); this._toggleShuffle(); }
  _toggleShuffle() { const on = !this.state.shuffle; this.state = Object.assign({}, this.state, { shuffle: on }); this.act(() => this.b.setShuffle(on)); }
  cycleRepeat() {
    const cur = this.state.repeat;
    const nx = REPEAT_CYCLE.includes(cur) ? REPEAT_CYCLE[(REPEAT_CYCLE.indexOf(cur) + 1) % 3] : 'context';
    this.rememberUndo('repeat ' + ({ off: 'off', context: 'all', track: 'one' }[cur] || cur), () => this._setRepeat(cur));
    this._setRepeat(nx);
  }
  _setRepeat(nx) {
    this.state = Object.assign({}, this.state, { repeat: nx });
    this.act(() => this.b.setRepeat(nx));
  }
  toggleLike(undoing = false) {
    const t = this.state.track;
    if (!t) return;
    const on = !this.state.liked;
    if (!undoing) this.rememberUndo((on ? 'unlike ' : 'like ') + t.name, () => this.toggleLike(true));
    this.state = Object.assign({}, this.state, { liked: on });
    this.act(() => this.b.setLiked(t.uri, on));
    this.liked = on ? [t].concat(this.liked.filter((x) => x.uri !== t.uri)) : this.liked.filter((x) => x.uri !== t.uri);
  }
  setQuery(q) {
    this.query = q.slice(0, 40);
    this.search_offset = 0;
    if (!this.query) { this.search_results = []; this._search_due = null; }
    else this._search_due = now() + 0.35;
  }
  _runSearch() {
    const q = this.query, kind = this.FILTERS[this.search_filter][0];
    this.search_busy = true;
    this.jobs.add(async () => {
      try {
        const res = await this.b.search(q, kind);
        if (q === this.query && kind === this.FILTERS[this.search_filter][0]) { this.search_results = res; this.search_offset = 0; }
      } finally { this.search_busy = false; }
    }, 'search');
  }

  // ---------------------------------------------------------------- LEDs
  /** name -> ['white', level] | ['rgb', paletteIndex]; plus pads[r][c] = [r,g,b]; plus strip level. */
  leds() {
    const st = this.state, scr = this.screen, L = {};
    const white = (n, on, used = true) => { L[n] = ['white', on ? 127 : (used ? 16 : 0)]; };
    const col = (n, idx) => { L[n] = ['rgb', idx]; };
    if (this.message) {
      for (const n of ['play', 'record', 'mute']) col(n, C_DIM);
      return { L, pads: Array.from({ length: 8 }, () => Array(8).fill([0, 0, 0])), strip: 0 };
    }
    col('play', st.is_playing ? C_GREEN : C_DIM);
    col('record', st.liked ? C_RED : C_DIM);
    col('mute', this.muted ? C_AMBER : C_DIM);
    white('accent', st.shuffle); white('repeat', st.repeat !== 'off');
    white('layout', this.pad_mode === 'cover');
    white('note', scr === 'playlists'); white('session', scr === 'albums');
    white('clip', scr === 'nowplaying'); white('browse', scr === 'playlists'); white('mix', scr === 'queue');
    white('device', scr === 'devices'); white('setup', scr === 'setup'); white('user', false);
    white('addtrack', scr === 'addto');
    white('duplicate', false, false);
    white('delete', false, scr === 'search');
    for (const n of ['aleft', 'aright', 'shift', 'select']) white(n, (n === 'shift' && this.shift) || (n === 'select' && this.select_held));
    const lst = LIST_SCREENS.includes(scr) || scr === 'search' || scr === 'nowplaying';
    white('aup', false, lst); white('adown', false, lst);
      const lib = this.pad_mode === 'library';
      let up = false, down = false;
      if (songPadCols(scr) && lib) {
        const [tracks, start] = this.songView(), size = TRACKLISTS.includes(scr) ? QUEUE_SIZE : PANEL_SIZE;
        up = start > 0; down = start + size < tracks.length;
      } else if (lib && GRIDS.includes(scr)) {
        const rows = Math.ceil(this.padItems().length / 8);
        up = this.off(scr) > 0; down = this.off(scr) / 8 < rows - GRID_ROWS;
      }
    white('octup', false, up); white('octdown', false, down);
    white('pagel', false, up); white('pager', false, down);
    white('undo', this.history.length > 0 || (scr === 'nowplaying' && this.np_stack.length > 0) || this.canUndoAction());
    for (const n of ['tap', 'metro', 'solo', 'stop', 'convert', 'double', 'quantize', 'new', 'fixed', 'automate', 'adddev', 'master', 'scale']) white(n, false, false);
    this.TABS.forEach(([k], i) => {
      if (!k) col('low' + i, this.pageTitle() ? C_WHITE : (this.history.length ? C_DIM : C_OFF));
      else col('low' + i, k === scr ? C_WHITE : C_DIM);
    });
    const styleIdx = { null: C_DIM, dim: C_DIM, on: C_WHITE, green: C_GREEN, red: C_RED, amber: C_AMBER };
    this.topLabels().forEach((lab, i) => col('up' + i, lab[0] ? styleIdx[lab[1]] : C_OFF));
    this.pins.forEach((pin, i) => col('sc' + i, !pin ? C_OFF : ([st.context_uri, (st.track || {}).uri].includes(pin.uri) ? C_GREEN : C_DIM)));
    return { L, pads: this.padColors(), strip: this.muted ? 0 : (st.volume || 0) / 100 };
  }
  padColors() {
    const st = this.state, P = Array.from({ length: 8 }, () => Array(8).fill([0, 0, 0]));
    if (this.pad_mode === 'cover') {
      const t = st.track, px = t && t.image ? this.images.pixels(t.image, 8) : null;
      for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) P[r][c] = px ? [px[(r * 8 + c) * 4], px[(r * 8 + c) * 4 + 1], px[(r * 8 + c) * 4 + 2]] : [20, 20, 20];
      return P;
    }
    if (songPadCols(this.screen)) {
      // pads in columns like the songs on screen: white = a song you can play, green = playing
      const [tracks, , cur] = this.songView();
      for (let r = 0; r < 6; r++) for (let c = 0; c < 8; c++) {
        const k = this.songAtPad(r, c);
        P[r][c] = k == null || k >= tracks.length ? [0, 0, 0] : k === cur ? PAD_GREEN : SONG_WHITE;
      }
    } else {
      for (let r = 0; r < 6; r++) for (let c = 0; c < 8; c++) {
        if (this.screen === 'search') { P[r][c] = keyColors(r, c, this.search_filter)[0]; continue; }
        const items = this.padItems(), k = this.gridIndex(r, c);
        if (k >= items.length) continue;
        // playing = green everywhere
        P[r][c] = items[k].uri === st.context_uri ? PAD_GREEN : items[k].kind === 'artist_songs' ? SONG_WHITE : this.itemColor(items[k]);
      }
    }
    const t = st.track, frac = t ? progressNow(st) / t.duration_ms : 0;
    for (let c = 0; c < 8; c++) { const part = frac * 8 - c; P[6][c] = part >= 1 ? [200, 200, 200] : part > 0 ? [70, 70, 70] : [12, 12, 12]; }
    const g = (on) => (on ? PAD_GREEN : [45, 45, 45]);
    P[7] = [[45, 45, 45], g(st.is_playing), [45, 45, 45], g(st.shuffle), g(st.repeat !== 'off'), st.liked ? PAD_RED : [45, 45, 45], [45, 45, 45], [45, 45, 45]];
    return P;
  }
  /** Tooltip name for pad r,c on the current screen. */
  padName(r, c) {
    if (this.pad_mode === 'cover') return 'Cover view: tap to go back';
    if (r === 7) return ['Previous', 'Play / pause', 'Next', 'Shuffle', 'Repeat', 'Like', 'Volume −', 'Volume +'][c];
    if (r === 6) return 'Progress: jump to ' + Math.round(c * 12.5) + '%';
    if (this.screen === 'search') return 'Key: ' + KEY_LABELS[r * 8 + c];
    if (songPadCols(this.screen)) { const k = this.songAtPad(r, c), t = k == null ? null : this.songView()[0][k]; return t ? 'Play ' + t.name : ''; }
    const it = this.padItems()[this.gridIndex(r, c)];
    if (!it) return '';
    if (this.screen === 'addto') return 'Add the song to ' + it.name;
    if (this.screen === 'artist') return (it.kind === 'artist_songs' ? 'Songs of ' : 'Open ') + it.name;
    return 'Play ' + it.name;
  }
}

// ------------------------------------------------------------------ screen (port of render.py)
const W = 960, H = 160, LABEL_H = 15, BODY_Y0 = LABEL_H + 1, BODY_Y1 = H - LABEL_H - 1;
const FONT = '"Segoe UI", "Segoe UI Variable Text", Inter, system-ui, sans-serif';
const WEIGHT = { regular: 400, semibold: 600, bold: 700 };
const ICONS = { play: 'play_arrow', shuffle: 'shuffle', rep_all: 'repeat', rep_one: 'repeat_one', heart: 'favorite_border', heart_f: 'favorite',
  add: 'add', album: 'album', artist: 'person_outline', vol: 'volume_up', mute: 'volume_off', search: 'search', back: 'arrow_back',
  speakers: 'speaker', note: 'music_note', settings: 'settings', check: 'check', filter: 'filter_list', clear: 'close', open: 'open_in_new',
  playlist: 'queue_music', queue: 'format_list_bulleted' };
const LABEL_ICONS = { liked: 'heart_f', like: 'heart', 'shuffle on': 'shuffle', 'shuffle off': 'shuffle', 'repeat off': 'rep_all', 'repeat all': 'rep_all',
  'repeat one': 'rep_one', 'add to…': 'add', 'go to album': 'album', 'go to artist': 'artist', mute: 'vol', muted: 'mute', play: 'play', open: 'open',
  songs: 'note', now: 'play', add: 'add', 'playing here': 'check', 'play here': 'speakers', clear: 'clear', 'all types': 'filter', artists: 'filter',
  albums: 'album', playlists: 'playlist', 'now playing': 'note', 'liked songs': 'heart_f', queue: 'queue', devices: 'speakers', search: 'search',
  back: 'back', setup: 'settings' };

const SHIFT_HINTS = "SHIFT +   Play: restart song   ·   ◀ ▶: ±10 s   ·   scene button: pin what's playing   ·   artist album: play it   ·   Search: show the keyboard map";
const HELP = {
  nowplaying: ['Pads (right): songs of the panel. White = play it, green = playing', 'Encoder 1 seek · 2 skip · 5-7 scroll the panel · 8 volume',
    'Above the screen: like, shuffle, repeat, add to playlist, album, artist, mute', 'Go to album shows it in the panel; Back / Undo returns'],
  queue: ['Pads: one column per song column. White = play from here, green = playing', 'Encoders, ▲ ▼, Octave and Page scroll', 'Select + pad: nothing (already queued)'],
  liked: ['Pads: one column per song column. Tap = play Liked Songs from that song', 'Encoders, ▲ ▼, Octave and Page scroll', 'Hold Select + pad: add the song to the queue'],
  list: ['Pads: one column per song column. Tap = play from that song', 'Encoders, ▲ ▼, Octave and Page scroll', 'Hold Select + pad: add the song to the queue', 'Undo or the 8th button: back'],
  playlists: ['Each pad is the playlist drawn at the same place on the screen. Tap = play', 'Green = playing. Octave / ▲ ▼ = one row, Page = 6 rows',
    'Hold Select + pad: add the playlist to the queue', 'Session: albums · Layout: cover on the pads'],
  albums: ['Each pad is the album drawn at the same place on the screen. Tap = play', 'Green = playing. Octave / ▲ ▼ = one row, Page = 6 rows',
    'Hold Select + pad: add the album to the queue', 'Note: playlists · Layout: cover on the pads'],
  artist: ['Pads: Songs (white), then albums and singles, newest first', 'Tap = open its songs · Shift + pad = play it', 'Undo or the 8th button: back'],
  addto: ['Tap a pad to add the playing song to that playlist (only yours are shown)', 'Undo: cancel'],
  search: ['Pads: keyboard (map on the left). Blue shades alternate by column', 'After 2 letters the results take the screen: the 8 buttons above play them',
    'Hold Shift to see the keyboard map again · Encoders scroll the results', 'Upper 5-8 with nothing typed: your recent searches'],
  devices: ['Button above a device: play there', 'Encoders: nothing here'],
  setup: ['Encoders 1 and 2: pad and screen brightness', 'User: hand the Push back to Live / User mode'],
};
const HELP_ALL = ['Bottom row: previous, play, next, shuffle, repeat, like, vol −, vol +   ·   row 7: song progress',
  'Undo: undo the last like / shuffle / repeat / mute (10 s), else go back',
  'Scene buttons: pins (Shift = pin)   ·   Add Track: add to playlist   ·   Master/strip: volume'];

class Screen {
  constructor(canvas, app) {
    this.cv = canvas; this.app = app;
    this.scale = 2;
    canvas.width = W * this.scale; canvas.height = H * this.scale;
    this.d = canvas.getContext('2d');
    this.iconsReady = false;
    if (document.fonts) document.fonts.load('11px "Material Icons Outlined"').then(() => document.fonts.load('11px "Material Icons"')).then(() => { this.iconsReady = true; }).catch(() => {});
  }
  font(size, w = 'regular') { return `${WEIGHT[w]} ${size}px ${FONT}`; }
  tl(t, f) { this.d.font = f; return this.d.measureText(t).width; }
  text(x, y, t, f, fill) { const d = this.d; d.font = f; d.fillStyle = Array.isArray(fill) ? rgb(fill) : fill; d.fillText(t, x, y + 1); }
  fit(t, f, w) {
    t = t || '';
    if (this.tl(t, f) <= w) return t;
    while (t && this.tl(t + '…', f) > w) t = t.slice(0, -1);
    return t.trimEnd() + '…';
  }
  ctext(cx, y, t, f, fill, width) { if (width) t = this.fit(t, f, width); this.text(cx - this.tl(t, f) / 2, y, t, f, fill); }
  rrect(x0, y0, x1, y1, r, fill, outline) {
    const d = this.d; d.beginPath(); d.roundRect(x0, y0, x1 - x0 + 1, y1 - y0 + 1, r);
    if (fill) { d.fillStyle = rgb(fill); d.fill(); }
    if (outline) { d.strokeStyle = rgb(outline); d.lineWidth = 1; d.stroke(); }
  }
  line(x0, y0, x1, y1, c) { const d = this.d; d.strokeStyle = rgb(c); d.lineWidth = 1; d.beginPath(); d.moveTo(x0 + 0.5, y0); d.lineTo(x1 + 0.5, y1 + 1); d.stroke(); }
  bar(x0, y, x1, frac, color, h = 4) {
    this.rrect(x0, y, x1, y + h - 1, 2, [51, 51, 51]);
    if (frac > 0) this.rrect(x0, y, x0 + Math.max(h, (x1 - x0) * Math.min(1, frac)), y + h - 1, 2, color);
  }
  wrap2(t, f, w) {
    const words = (t || '').split(/\s+/).filter(Boolean), lines = [];
    let cur = '';
    for (const wd of words) { const tr = (cur + ' ' + wd).trim(); if (this.tl(tr, f) <= w || !cur) cur = tr; else { lines.push(cur); cur = wd; } }
    lines.push(cur);
    const out = lines.length > 2 ? [lines[0], lines.slice(1).join(' ')] : lines;
    return out.slice(0, 2).map((l) => this.fit(l, f, w));
  }
  cover(url, x, y, size, radius = 3, round = false) {
    const img = url ? this.app.images.get(url) : null, d = this.d;
    if (!img) { round ? (d.fillStyle = rgb([60, 60, 64]), d.beginPath(), d.arc(x + size / 2, y + size / 2, size / 2, 0, 7), d.fill()) : this.rrect(x, y, x + size - 1, y + size - 1, radius, [40, 40, 42]); return; }
    d.save(); d.beginPath();
    if (round) d.arc(x + size / 2, y + size / 2, size / 2, 0, 7); else d.roundRect(x, y, size, size, radius);
    d.clip(); d.drawImage(img, x, y, size, size); d.restore();
  }
  labelRow(y, labels) {
    const cw = W / 8, f = this.font(10, 'semibold');
    labels.forEach((lab, i) => {
      let [t, style, icon] = lab;
      if (!t) return;
      icon = icon || LABEL_ICONS[t.toLowerCase()];
      const x0 = i * cw + 3, x1 = (i + 1) * cw - 3;
      t = t.toUpperCase();
      let fg = [208, 208, 208];
      if (['on', 'green', 'red', 'amber'].includes(style)) { this.rrect(x0, y, x1, y + LABEL_H - 1, 3, { on: WHITE, green: GREEN, red: RED, amber: AMBER }[style]); fg = [0, 0, 0]; }
      else if (style === 'dim') fg = DIM;
      const glyph = icon && this.iconsReady ? ICONS[icon] : '';
      const fi = `12px "${icon === 'heart_f' ? 'Material Icons' : 'Material Icons Outlined'}"`;
      const gw = glyph ? 15 : 0;
      t = this.fit(t, f, x1 - x0 - 6 - gw);
      const tw = this.tl(t, f), sx = (x0 + x1) / 2 - (gw + tw) / 2;
      if (glyph) this.text(sx, y + 1, glyph, fi, fg);
      this.text(sx + gw, y + 1, t, f, fg);
    });
  }

  draw() {
    const d = this.d, app = this.app;
    d.setTransform(this.scale, 0, 0, this.scale, 0, 0);
    d.textBaseline = 'top';
    d.fillStyle = '#000'; d.fillRect(0, 0, W, H);
    if (app.message) { const [t, b, c] = app.message; this.ctext(W / 2, 46, t, this.font(24, 'bold'), c); this.ctext(W / 2, 86, b, this.font(14), [168, 168, 168]); return; }
    if (app.shift && !app.help) this.shiftRow(); else this.labelRow(0, app.topLabels());
    const scr = app.screen;
    if (app.help) this.helpScr();
    else ({ nowplaying: this.now, playlists: this.grid, albums: this.grid, addto: this.grid, artist: this.grid, liked: this.queue, queue: this.queue,
      list: this.queue, devices: this.devicesScr, search: this.search, setup: this.setup })[scr].call(this);
    if (app.banner) {
      const [kind, text] = app.banner, y0 = BODY_Y1 - 26;
      this.rrect(8, y0, W - 8, BODY_Y1 - 2, 5, kind === 'device' ? AMBER : RED);
      this.ctext(W / 2, y0 + 4, text, this.font(13, 'semibold'), [0, 0, 0], W - 30);
    }
    const tabs = app.TABS.map(([k, n]) => (n ? [n, k === scr ? 'on' : 'dim'] : ['', null]));
    const title = app.pageTitle();
    tabs[7] = title ? [title, 'on', 'back'] : (app.history.length ? ['Back', 'dim'] : ['', null]);
    this.labelRow(H - LABEL_H, tabs);
    if (app.toast && app.toast[1] > now()) {
      const f = this.font(15, 'semibold'), tw = this.tl(app.toast[0], f), x0 = (W - tw) / 2 - 14;
      this.rrect(x0, 58, x0 + tw + 28, 98, 6, [30, 30, 32], [90, 90, 95]);
      this.text(x0 + 14, 66, app.toast[0], f, WHITE);
    }
  }

  /** While Shift is held, the top row explains what Shift does. */
  shiftRow() {
    this.d.fillStyle = rgb([40, 40, 44]); this.d.fillRect(0, 0, W, LABEL_H);
    this.ctext(W / 2, 0, SHIFT_HINTS, this.font(11, 'semibold'), WHITE, W - 10);
  }
  /** Hold Setup: what every control does on this page. */
  helpScr() {
    const app = this.app, name = (app.TABS.find(([k]) => k === app.screen) || [])[1] || app.pageTitle() || app.screen;
    this.text(10, BODY_Y0 + 1, 'HELP · ' + name.toUpperCase() + '   (release Setup to close)', this.font(11, 'semibold'), GREEN);
    let y = BODY_Y0 + 18;
    for (const ln of HELP[app.screen] || []) { this.text(10, y, '•  ' + ln, this.font(13), WHITE); y += 17; }
    y = Math.max(y + 4, BODY_Y1 - 3 * 15 - 2);
    for (const ln of HELP_ALL) { this.text(10, y, this.fit(ln, this.font(12), W - 20), this.font(12), SUB); y += 15; }
  }
  /** Playlists, Albums, Artist and Add to playlist: the 6x8 pad grid drawn on the screen, cell for cell. */
  grid() {
    const app = this.app, items = app.listItemsFor(app.screen), off = app.off(app.screen), playing = app.state.context_uri;
    const cw = W / 8, ch = (BODY_Y1 - BODY_Y0) / 6, f = this.font(12, 'semibold'), size = Math.floor(ch) - 3;
    for (let r = 0; r < 6; r++) for (let c = 0; c < 8; c++) {
      const k = off + r * 8 + c;
      if (k >= items.length) continue;
      const it = items[k], x0 = c * cw + 3, y0 = BODY_Y0 + r * ch + 1, isP = it.uri === playing;
      if (isP) this.rrect(x0 - 2, y0 - 1, x0 + cw - 4, y0 + size + 1, 3, [18, 60, 40]);
      if (it.kind === 'artist_songs') this.rrect(x0, y0, x0 + size, y0 + size, 2, [110, 110, 110]);
      else this.cover(it.image, x0, y0, size, 2);
      this.text(x0 + size + 4, y0 + (size - 14) / 2, this.fit(it.name, f, cw - size - 12), f, isP ? GREEN : WHITE);
    }
    const rows = Math.ceil(items.length / 8);
    if (rows > 6) {
      const h = (BODY_Y1 - BODY_Y0) * 6 / rows, y = BODY_Y0 + (BODY_Y1 - BODY_Y0) * (off / 8) / rows;
      this.d.fillStyle = rgb([120, 120, 120]); this.d.fillRect(W - 2, y, 2, h);
    }
    if (!items.length) this.ctext(W / 2, 68, app.emptyText(), this.font(15), GREY);
  }

  now() {
    const app = this.app, st = app.state, t = st.track, y0 = BODY_Y0;
    if (!t) {
      this.ctext(W / 2, 50, 'Nothing playing', this.font(24, 'bold'), WHITE);
      this.ctext(W / 2, 88, 'Pick something in Playlists, Albums or Search, or press Play', this.font(14), GREY);
      return;
    }
    this.cover(t.image, 10, y0 + 2, 124, 4);
    const x = 152, twm = 474 - 152 - 14;
    const src = st.context_name ? ' · from ' + st.context_name : '';
    const fs = this.font(11, 'semibold');
    this.text(x, y0 + 2, this.fit(((st.is_playing ? 'Playing' : 'Paused') + src).toUpperCase(), fs, twm), fs, st.is_playing ? GREEN : GREY);
    // status line under the progress bar: shuffle, repeat and device, always visible
    const ys = BODY_Y1 - 15;
    let sx = x;
    for (const [icon, on] of [['shuffle', st.shuffle], [st.repeat === 'track' ? 'rep_one' : 'rep_all', st.repeat !== 'off']]) {
      if (this.iconsReady) this.text(sx, ys, ICONS[icon], '13px "Material Icons Outlined"', on ? GREEN : [90, 90, 90]);
      sx += 18;
    }
    if (st.device) this.text(sx + 4, ys - 1, this.fit('On ' + st.device, this.font(11), twm - (sx - x) - 4), this.font(11), SUB);
    const ft = this.font(25, 'bold'), title = this.wrap2(t.name, ft, twm);
    title.forEach((ln, j) => this.text(x, y0 + 15 + j * 26, ln, ft, WHITE));
    const y = y0 + 15 + title.length * 26 + 4, fa = this.font(16, 'semibold');
    this.text(x, y, this.fit(t.sub, fa, twm), fa, [225, 225, 225]);
    if (y + 21 + 15 <= y0 + 94) this.text(x, y + 21, this.fit(t.album, this.font(13), twm), this.font(13), [160, 160, 160]);
    const p = progressNow(st), dur = t.duration_ms || 1, f = this.font(12), yb = BODY_Y1 - 27;
    const fmt = (ms) => { const s = Math.floor(ms / 1000); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
    const pt = fmt(p), dt = fmt(dur), dtw = this.tl(dt, f);
    this.text(x, yb - 5, pt, f, [189, 189, 189]);
    this.text(x + twm - dtw, yb - 5, dt, f, [189, 189, 189]);
    this.bar(x + this.tl(pt, f) + 8, yb + 1, x + twm - dtw - 8, p / dur, WHITE, 5);
    // side panel: the album or playlist as a numbered track list (2 columns of 5), like Spotify;
    // the pads below the screen show the same list
    const xr = 474;
    this.line(xr, y0, xr, BODY_Y1, LINE);
    const fh = this.font(11, 'semibold'), pn = app.panel(), tracks = pn.tracks, start = pn.start;
    const items = tracks.slice(start, start + PANEL_SIZE), n = tracks.length;
    const vol = st.volume || 0, muted = app.muted, vt = muted ? 'MUTED' : `VOL ${vol}%`, bx1 = W - 10;
    this.bar(bx1 - 70, y0 + 8, bx1, (muted ? app.unmute_volume : vol) / 100, muted ? [85, 85, 85] : GREEN);
    const vx = bx1 - 76 - this.tl(vt, fh);
    this.text(vx, y0 + 2, vt, fh, muted ? AMBER : GREY);
    let pos = n ? `  ${n} songs` : '';
    if (n > PANEL_SIZE) pos = `  ${start + 1}-${start + items.length} of ${n}`;
    const ttl = this.fit(pn.title.toUpperCase(), fh, vx - xr - 24 - this.tl(pos, fh));
    this.text(xr + 10, y0 + 2, ttl, fh, WHITE);
    this.text(xr + 10 + this.tl(ttl, fh), y0 + 2, pos, fh, MUTE_T);
    this.songColumns(xr, (W - xr) / 2, items, start, pn.cur);
    if (!items.length) {
      const msg = pn.loading ? 'Loading\u2026' : 'Nothing queued';
      this.ctext(xr + (W - xr) / 2, y0 + 58, msg, this.font(14), GREY);
    }
  }

  /** Numbered song rows in columns of 5, like Spotify's track list. The playing one is green. */
  songColumns(x, cw, items, start, cur, sel = null) {
    const y0 = BODY_Y0, fn = this.font(12), ftt = this.font(13, 'semibold'), far = this.font(12);
    items.forEach((q, i) => {
      const col = Math.floor(i / PANEL_ROWS), row = i % PANEL_ROWS;
      const x0 = x + col * cw + 6, y = y0 + 19 + row * 21, k = start + i, playing = k === cur;
      if (playing || k === sel) this.rrect(x0 - 2, y - 1, x0 + cw - 10, y + 19, 3, [34, 34, 36], k === sel ? [110, 110, 115] : null);
      if (playing) this.text(x0 + 7, y + 3, '\u25B6', this.font(10), GREEN);
      else { const num = String(k + 1); this.text(x0 + 18 - this.tl(num, fn), y + 2, num, fn, SUB); }
      const tx = x0 + 26, room = x0 + cw - 16 - tx, name = this.fit(q.name, ftt, room);
      this.text(tx, y + 1, name, ftt, playing ? GREEN : WHITE);
      const left = room - this.tl(name, ftt) - 8;
      if (left > 30 && q.sub) this.text(tx + room - left, y + 2, this.fit(q.sub, far, left), far, SUB);
    });
    for (let c = 1; c < Math.ceil(items.length / PANEL_ROWS); c++) this.line(x + c * cw, y0 + 20, x + c * cw, BODY_Y1 - 4, [26, 26, 26]);
  }

  /** Queue, Liked and album/artist song pages: the Now Playing track list across the whole width, 4 columns of 5. */
  queue() {
    const app = this.app, [items, off, sel] = app.listView(), st = app.state, y0 = BODY_Y0, fh = this.font(11, 'semibold');
    const n = items.length, shown = items.slice(off, off + QUEUE_SIZE);
    const isQ = app.screen === 'queue', cur = app.songView()[2];
    const src = isQ && st.context_name ? '  \u00b7  PLAYING FROM ' + st.context_name.toUpperCase() : '';
    const head = this.fit(isQ ? 'QUEUE' : app.screen === 'liked' ? 'LIKED SONGS' : (app.list_title || 'Songs').toUpperCase(), fh, 400);
    const pos = n > QUEUE_SIZE ? `  ${off + 1}-${off + shown.length} of ${n}` : (n ? `  ${n} songs` : '');
    this.text(10, y0 + 2, head, fh, WHITE);
    let x = 10 + this.tl(head, fh);
    this.text(x, y0 + 2, pos, fh, MUTE_T);
    x += this.tl(pos, fh);
    this.text(x, y0 + 2, this.fit(src, fh, W - x - 10), fh, GREY);
    this.songColumns(0, W / QUEUE_COLS, shown, off, cur, sel);
    if (!n) this.ctext(W / 2, 68, app.emptyText(), this.font(15), GREY);
  }

  tiles() {
    const app = this.app, [items, off, sel] = app.listView(), cw = W / 8, playing = app.state.context_uri, size = 80;
    for (let i = 0; i < 8; i++) {
      const k = off + i;
      if (k >= items.length) break;
      const it = items[k], cx = Math.floor(i * cw + cw / 2);
      if (k === sel) this.rrect(i * cw + 2, BODY_Y0 + 1, (i + 1) * cw - 2, BODY_Y1 - 1, 4, null, [110, 110, 115]);
      this.cover(it.image, cx - size / 2, BODY_Y0 + 5, size);
      this.ctext(cx, BODY_Y0 + 88, it.name, this.font(13, 'semibold'), it.uri === playing ? GREEN : WHITE, cw - 10);
      this.ctext(cx, BODY_Y0 + 106, it.sub || '', this.font(11), GREY, cw - 10);
    }
    if (!items.length) this.ctext(W / 2, 68, app.emptyText(), this.font(15), GREY);
  }

  songs() {
    const app = this.app, [items, off, sel] = app.listView(), cw = W / 8;
    for (let i = 0; i < 8; i++) {
      const k = off + i;
      if (k >= items.length) break;
      const it = items[k], x0 = i * cw;
      if (k === sel) this.rrect(x0 + 2, BODY_Y0 + 1, x0 + cw - 3, BODY_Y1 - 1, 4, null, [110, 110, 115]);
      const [num, nc] = app.songTag(k);
      this.text(x0 + 10, BODY_Y0 + 8, num, this.font(11, 'semibold'), nc);
      const f = this.font(16, 'bold');
      this.wrap2(it.name, f, cw - 20).forEach((ln, j) => this.text(x0 + 10, BODY_Y0 + 28 + j * 21, ln, f, WHITE));
      this.wrap2(it.sub || '', this.font(12), cw - 20).forEach((ln, j) => this.text(x0 + 10, BODY_Y0 + 80 + j * 16, ln, this.font(12), [168, 168, 168]));
      if (i < 7) this.line(x0 + cw - 1, BODY_Y0 + 4, x0 + cw - 1, BODY_Y1 - 4, [26, 26, 26]);
    }
    if (!items.length) this.ctext(W / 2, 68, app.emptyText(), this.font(15), GREY);
  }

  devicesScr() {
    const app = this.app, devs = app.devices.slice(0, 4), cw = W / 4;
    devs.forEach((dv, i) => {
      const x0 = i * cw + 16;
      this.text(x0, BODY_Y0 + 14, this.fit(dv.name, this.font(20, 'bold'), cw - 30), this.font(20, 'bold'), dv.active ? WHITE : [208, 208, 208]);
      this.text(x0, BODY_Y0 + 44, dv.type || '', this.font(13), [168, 168, 168]);
      const s = dv.active ? (app.state.is_playing ? 'PLAYING HERE' : 'PAUSED HERE') : 'AVAILABLE';
      this.text(x0, BODY_Y0 + 66, s, this.font(12, 'semibold'), dv.active ? GREEN : [140, 140, 140]);
      if (dv.supports_volume !== false) this.bar(x0, BODY_Y1 - 16, i * cw + cw - 16, dv.volume / 100, dv.active ? GREEN : [107, 107, 107], 5);
      if (i < 3) this.line(i * cw + cw - 1, BODY_Y0 + 4, i * cw + cw - 1, BODY_Y1 - 4, [26, 26, 26]);
    });
    if (!devs.length) {
      this.ctext(W / 2, 56, 'No Spotify devices found', this.font(18, 'bold'), WHITE);
      this.ctext(W / 2, 86, 'Open Spotify on this PC, your phone or a speaker', this.font(14), GREY);
    }
  }

  search() {
    if (this.app.searchWide() && !this.app.shift) return this.searchWide();
    const app = this.app, gx = 6, gy = BODY_Y0 + 2, gw = 466, gh = BODY_Y1 - BODY_Y0 - 4, gap = 2;
    const cw = (gw - 7 * gap) / 8, ch = (gh - 5 * gap) / 6;
    KEY_LABELS.forEach((k, i) => {
      const r = Math.floor(i / 8), c = i % 8, [bg, fg] = keyColors(r, c, app.search_filter);
      const x0 = gx + c * (cw + gap), y0 = gy + r * (ch + gap);
      this.rrect(x0, y0, x0 + cw, y0 + ch, 3, bg);
      const fs = r === 5 ? 10 : 14, f = this.font(fs, 'bold');
      this.text(x0 + (cw - this.tl(k, f)) / 2, y0 + (ch - fs) / 2 - 2, k, f, fg);
    });
    this.line(480, BODY_Y0 + 2, 480, BODY_Y1 - 2, LINE);
    this.rrect(490, BODY_Y0 + 3, 836, BODY_Y0 + 33, 6, [28, 28, 30], [58, 58, 61]);
    const q = app.query, f = this.font(19, 'bold'), shown = q ? this.fit(q, f, 320) : 'Search';
    this.text(500, BODY_Y0 + 5, shown, f, q ? WHITE : [111, 111, 111]);
    const cx = 500 + (q ? this.tl(shown, f) : 0) + 2;
    if (Math.floor(now() * 2) % 2 === 0) { this.d.fillStyle = rgb(GREEN); this.d.fillRect(cx, BODY_Y0 + 8, 2, 21); }
    this.text(846, BODY_Y0 + 11, app.FILTERS[app.search_filter][1].toUpperCase(), this.font(11, 'semibold'), GREY);
    const res = app.search_results, mid = 720;
    if (!q) {
      const rec = app.cfg.recent || [];
      if (rec.length) {
        this.text(496, BODY_Y0 + 44, 'RECENT SEARCHES · buttons 5-8 above', this.font(11, 'semibold'), GREY);
        rec.slice(0, 4).forEach((rq, i) => this.text(496 + (i % 2) * 230, BODY_Y0 + 64 + Math.floor(i / 2) * 24, this.fit(rq, this.font(15, 'semibold'), 220), this.font(15, 'semibold'), WHITE));
        return;
      }
      this.ctext(mid, 72, 'Type with the pads. The map on the', this.font(14), GREY); this.ctext(mid, 92, 'left shows what each pad types.', this.font(14), GREY); return;
    }
    if (app.search_busy && !res.length) { this.ctext(mid, 80, 'Searching…', this.font(14), GREY); return; }
    if (!res.length) { this.ctext(mid, 80, app._search_due ? 'Searching…' : 'No results', this.font(14), GREY); return; }
    const off = app.search_offset, col = 480 / 4, size = 54;
    for (let i = 0; i < 4; i++) {
      const k = off + i;
      if (k >= res.length) break;
      const it = res[k], cx = Math.floor(480 + i * col + col / 2), y = BODY_Y0 + 40;
      this.cover(it.image, cx - size / 2, y, size, 3, it.kind === 'artist');
      this.ctext(cx, y + size + 1, it.name, this.font(12, 'semibold'), WHITE, col - 8);
      this.ctext(cx, y + size + 17, it.sub || '', this.font(12), SUB, col - 8);
    }
  }
  /** Results across the whole screen, one per button above. The pads still type. */
  searchWide() {
    const app = this.app, q = app.query, f = this.font(13, 'bold'), head = q + '  ';
    this.text(10, BODY_Y0, head, f, WHITE);
    const hx = 10 + this.tl(head, f);
    if (Math.floor(now() * 2) % 2 === 0) { this.d.fillStyle = rgb(GREEN); this.d.fillRect(hx - 8, BODY_Y0 + 2, 2, 14); }
    this.text(hx + 6, BODY_Y0 + 2, app.FILTERS[app.search_filter][1].toUpperCase() + '  ·  hold Shift for the keyboard map', this.font(11, 'semibold'), GREY);
    const res = app.search_results, off = app.search_offset, cw = W / 8, size = 66;
    for (let i = 0; i < 8; i++) {
      const k = off + i;
      if (k >= res.length) break;
      const it = res[k], cx = Math.floor(i * cw + cw / 2), y = BODY_Y0 + 20;
      this.cover(it.image, cx - size / 2, y, size, 3, it.kind === 'artist');
      this.ctext(cx, y + size + 2, it.name, this.font(12, 'semibold'), WHITE, cw - 8);
      this.ctext(cx, y + size + 18, it.sub || '', this.font(12), SUB, cw - 8);
    }
  }

  setup() {
    const app = this.app, cw = W / 8;
    [['Pad brightness', app.cfg.pad_brightness, app.cfg.pad_brightness / 127], ['Screen brightness', app.cfg.display_brightness, app.cfg.display_brightness / 255]].forEach(([n, v, fr], i) => {
      const x0 = i * cw + 10;
      this.text(x0, BODY_Y0 + 12, n.toUpperCase(), this.font(11, 'semibold'), GREY);
      this.text(x0, BODY_Y0 + 32, String(v), this.font(26, 'bold'), WHITE);
      this.bar(x0, BODY_Y1 - 30, x0 + cw - 20, fr, GREEN, 5);
    });
    const x0 = 2 * cw + 20;
    this.text(x0, BODY_Y0 + 12, 'SPOTIFY ACCOUNT', this.font(11, 'semibold'), GREY);
    this.text(x0, BODY_Y0 + 30, this.fit(app.account, this.font(20, 'bold'), 420), this.font(20, 'bold'), WHITE);
    this.text(x0, BODY_Y0 + 68, 'Turn encoders 1 and 2 to change brightness.', this.font(13), [168, 168, 168]);
    this.text(x0, BODY_Y0 + 88, 'User hands the Push back. Ctrl+Alt+P on the PC brings Spotify mode back.', this.font(13), [168, 168, 168]);
  }
}

window.P2S = { App, Screen, ImageCache, FakeBackend, SpotifyBackend, SpotifyAuth, BackendError, redirectUri, PAD_GREEN };
