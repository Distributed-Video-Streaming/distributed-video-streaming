/* App: connects the page, the signaling client and the WebRTC client.
   Status states: idle, connecting, waiting-for-source, playing, ended, error. */

const ICONS = {
  play: '<polygon points="6 4 20 12 6 20"/>',
  stop: '<rect x="6" y="6" width="12" height="12"/>',
  vol: '<path d="M3 9v6h4l5 4V5L7 9zM16 9a4 4 0 0 1 0 6"/>',
  off: '<path d="M3 9v6h4l5 4V5L7 9zM17 9l5 6M22 9l-5 6"/>',
  pip: '<rect x="3" y="5" width="18" height="14" rx="2"/><rect x="12" y="11" width="7" height="5"/>',
  full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>'
};

const svgIcon = (name) =>
  `<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;

const STATUS_TEXT = {
  idle: 'Ready',
  connecting: 'Connecting…',
  'waiting-for-source': 'Waiting for source',
  playing: 'Playing',
  ended: 'Stream ended',
  error: 'Error'
};

const DEFAULT_DETAIL = {
  idle: 'Press Play to start watching.',
  connecting: 'Opening a connection to the streaming server…',
  'waiting-for-source': 'Connected. The video starts as soon as the source begins sending.'
};

/* stream-ended reasons sent by the proxy */
const ENDED = {
  finished: ['ended', 'The video has finished.'],
  'source-disconnected': ['ended', 'The video source disconnected.'],
  error: ['error', 'The server reported an error while streaming.']
};

/* WebSocket close codes used by the proxy */
const CLOSE_TEXT = {
  1001: 'The streaming server is shutting down.',
  1003: 'The server rejected the request.',
  1008: 'The server rejected the request.',
  1013: 'Another browser is already watching. Close it and try again.'
};

class App {
  /* deps (for tests): { Signaling, RTC, config, win } */
  constructor(doc = document, deps = {}) {
    this.doc = doc;
    this.win = deps.win || (typeof window !== 'undefined' ? window : null);
    this.Signaling = deps.Signaling || SignalingClient;
    this.RTC = deps.RTC || WebRTCClient;
    this.config = deps.config || CONFIG;

    this.session = null;   // { signaling, rtc } while a stream is active
    this.state = 'idle';
    this.timer = null;
    this.toastTimer = null;

    const $ = (id) => doc.getElementById(id);
    this.el = {
      video: $('video'), player: $('player'), status: $('status'), statusText: $('statusText'),
      overlay: $('overlay'), label: $('overlayLabel'), msg: $('overlayMsg'),
      play: $('play'), stop: $('stop'), mute: $('mute'), vol: $('vol'), pip: $('pip'), fs: $('fs'), toast: $('toast')
    };

    doc.querySelectorAll('[data-i]').forEach((el) => el.insertAdjacentHTML('afterbegin', svgIcon(el.dataset.i)));
    this._bindControls();
    this._bindVideo();
    if (this.win) this.win.addEventListener('offline', () => this.session && this._fail('You are offline. Reconnect and try again.'));
    this._render('idle');
  }

  /* ---------- session ---------- */

  async play() {
    if (this.session) return;
    const session = { signaling: null, rtc: null };
    this.session = session;
    this._render('connecting');
    this.timer = setTimeout(() => {
      if (this.session === session && this.state === 'connecting') this._fail('Could not connect in time. Check your connection and try again.');
    }, this.config.CONNECT_TIMEOUT_MS);

    try {
      const signaling = new this.Signaling(this.config.SIGNALING_URL);
      session.signaling = signaling;
      signaling.onMessage = (msg) => this.session === session && this._onMessage(session, msg);
      signaling.onClose = (code) => this.session === session && this._fail(CLOSE_TEXT[code] || 'Lost connection to the streaming server.');
      await signaling.connect();
      if (this.session !== session) return;

      session.rtc = new this.RTC(signaling, {
        onStream: (stream) => {
          if (this.session !== session) return;
          if (this.el.video.srcObject !== stream) this.el.video.srcObject = stream;
          this.el.video.play().catch(() => { });
        },
        onState: (state) => {
          if (this.session !== session) return;
          if (state === 'connected' && this.state === 'connecting') this._render('waiting-for-source');
          else if (state === 'failed' || state === 'disconnected') this._fail('The video connection was lost. Try again.');
        }
      });
      await session.rtc.start();
    } catch (err) {
      if (this.session === session) this._fail(err.message || 'Could not connect to the streaming server.');
    }
  }

  stop() {
    this._teardown();
    this._render('idle', 'Stopped. Press Play to watch again.');
  }

  _onMessage(session, msg) {
    if (msg.type === 'answer') {
      session.rtc.handleAnswer(msg.sdp).catch(() => this._fail('Could not set up the video connection.'));
    } else if (msg.type === 'stream-ended') {
      const [state, text] = ENDED[msg.reason] || ENDED.error;
      this._teardown();
      this._render(state, text, msg.reason);
    } else {
      console.warn('Ignored unknown signaling message', msg.type);
    }
  }

  _fail(message) {
    this._teardown();
    this._render('error', message);
  }

  _teardown() {
    clearTimeout(this.timer);
    const s = this.session;
    this.session = null;
    if (s) {
      if (s.rtc) s.rtc.close();
      if (s.signaling) s.signaling.close();
    }
    this.el.video.srcObject = null;
    this.el.player.classList.remove('buffering');
  }

  /* ---------- display ---------- */

  _render(state, detail, reason) {
    this.state = state;
    const { status, statusText, overlay, label, msg, play, stop, player } = this.el;
    status.dataset.state = state;
    if (reason) status.dataset.reason = reason; else delete status.dataset.reason;
    statusText.textContent = STATUS_TEXT[state];
    label.textContent = STATUS_TEXT[state];
    msg.textContent = detail || DEFAULT_DETAIL[state] || '';
    overlay.hidden = state === 'playing';
    player.dataset.state = state;
    play.disabled = !!this.session;
    stop.disabled = !this.session;
  }

  _toast(text) {
    const t = this.el.toast;
    if (!t) return;
    t.textContent = text;
    t.classList.add('show');
    clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => t.classList.remove('show'), 2200);
  }

  /* ---------- video and controls ---------- */

  _bindVideo() {
    const { video, player } = this.el;
    video.addEventListener('playing', () => {
      player.classList.remove('buffering');
      if (this.session && (this.state === 'connecting' || this.state === 'waiting-for-source')) this._render('playing');
    });
    video.addEventListener('waiting', () => this.state === 'playing' && player.classList.add('buffering'));
    video.addEventListener('volumechange', () => {
      const silent = video.muted || video.volume === 0;
      this.el.mute.querySelector('svg').outerHTML = svgIcon(silent ? 'off' : 'vol');
      this.el.vol.value = silent ? 0 : Math.round(video.volume * 100);
    });
  }

  _bindControls() {
    const { video, player, play, stop, mute, vol, pip, fs } = this.el;
    play.onclick = () => this.play();
    stop.onclick = () => this.stop();

    video.volume = 0.6;
    vol.value = 60;
    vol.oninput = () => { video.volume = vol.value / 100; video.muted = video.volume === 0; };
    mute.onclick = () => { video.muted = !video.muted; };

    fs.onclick = () => {
      if (this.doc.fullscreenElement) return this.doc.exitFullscreen();
      if (!player.requestFullscreen) return this._toast('Fullscreen is not supported in this browser.');
      player.requestFullscreen().catch(() => this._toast('Could not enter fullscreen.'));
    };

    if (!this.doc.pictureInPictureEnabled) {
      pip.disabled = true;
      pip.title = 'Picture-in-picture is not supported in this browser';
    }
    pip.onclick = () => {
      const action = this.doc.pictureInPictureElement ? this.doc.exitPictureInPicture() : video.requestPictureInPicture();
      action.catch(() => this._toast('Picture-in-picture is not available right now.'));
    };
  }
}

if (typeof module !== 'undefined' && module.exports) module.exports = App;
else document.addEventListener('DOMContentLoaded', () => { window.app = new App(document); });
