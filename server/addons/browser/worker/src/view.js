// The live view of a session (docs/browser.md, "Live view WebSocket"): a CDP screencast of the active
// tab while anyone watches, JPEG frames to every viewer, the viewers' input into the page.
import { keyEvent } from './keys.js';
import { viewMessage } from './messages.js';

const SCREENCAST = { format: 'jpeg', quality: 60, maxWidth: 1280, maxHeight: 1600, everyNthFrame: 1 };
const MOUSE_TYPES = { down: 'mousePressed', up: 'mouseReleased', move: 'mouseMoved' };
const BUTTON_BITS = { left: 1, right: 2, middle: 4, none: 0 };
const MAX_BUFFERED = 4 * 1024 * 1024;               // a viewer this far behind skips frames
const OPEN = 1;                                     // WebSocket.OPEN

/** The viewers of one session and its screencast. */
export class View {
  /** @param {import('./sessions.js').Session} session */
  constructor(session) {
    this.session = session;
    /** @type {Set<import('ws').WebSocket>} */
    this.viewers = new Set();
    /** @type {import('playwright-core').CDPSession | null} */
    this.cdp = null;
    /** @type {import('playwright-core').Page | null} */
    this.cdpPage = null;
    /** @type {Buffer | null} */
    this.lastFrame = null;
    this.buttons = 0;
    this.chain = Promise.resolve();
    this.lastPage = '';
    this.pageTimer = null;
    this.closed = false;
    session.on('active', () => this.sync());
    session.on('page', () => this.schedulePage());
    session.on('viewport', () => this.broadcast({ type: 'viewport', ...session.viewport }));
  }

  /**
   * A viewer joins: it gets the viewport, the page and the latest frame at once.
   * @param {import('ws').WebSocket} ws
   */
  async add(ws) {
    if (this.closed) {
      ws.close(1000);
      return;
    }
    this.viewers.add(ws);
    this.session.touch();
    ws.on('message', (data, isBinary) => {
      if (!isBinary) this.input(String(data)).catch(() => {});
    });
    ws.on('close', () => {
      this.viewers.delete(ws);
      this.session.touch();
      if (!this.viewers.size) this.sync();
    });
    ws.on('error', () => {});
    send(ws, { type: 'viewport', ...this.session.viewport });
    send(ws, { type: 'page', page: await this.session.pageInfo() });
    if (this.lastFrame && ws.readyState === OPEN) ws.send(this.lastFrame, { binary: true });
    await this.sync();
  }

  /** Make the screencast match: on the active tab while anyone watches, else off. */
  sync() {
    this.chain = this.chain.then(() => this.syncNow()).catch(() => {});
    return this.chain;
  }

  async syncNow() {
    let want = null;
    if (this.viewers.size && !this.closed) {
      try {
        want = this.session.activePage();
      } catch {
        want = null;
      }
    }
    if (want === this.cdpPage) return;
    await this.stop();
    if (!want) return;
    const cdp = await this.session.context.newCDPSession(want);
    this.cdp = cdp;
    this.cdpPage = want;
    this.buttons = 0;
    cdp.on('Page.screencastFrame', ({ data, sessionId }) => {
      cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
      if (this.cdp !== cdp) return;
      const frame = Buffer.from(data, 'base64');
      this.lastFrame = frame;
      for (const ws of this.viewers) {
        if (ws.readyState === OPEN && ws.bufferedAmount < MAX_BUFFERED) ws.send(frame, { binary: true });
      }
    });
    await cdp.send('Page.startScreencast', SCREENCAST);
    this.broadcast({ type: 'viewport', ...this.session.viewport });
  }

  async stop() {
    const cdp = this.cdp;
    this.cdp = null;
    this.cdpPage = null;
    if (!cdp) return;
    await cdp.send('Page.stopScreencast').catch(() => {});
    await cdp.detach().catch(() => {});
  }

  /** Send `{type: "page"}` soon, once, when it changed. */
  schedulePage() {
    if (this.pageTimer || !this.viewers.size) return;
    this.pageTimer = setTimeout(async () => {
      this.pageTimer = null;
      if (!this.viewers.size || this.closed) return;
      const page = await this.session.pageInfo().catch(() => null);
      const text = JSON.stringify(page);
      if (page && text !== this.lastPage) {
        this.lastPage = text;
        this.broadcast({ type: 'page', page });
      }
    }, 100);
  }

  /** @param {object} message */
  broadcast(message) {
    for (const ws of this.viewers) send(ws, message);
  }

  /**
   * A viewer's message into the browser.
   * @param {string} raw
   */
  async input(raw) {
    const m = viewMessage(raw);
    if (!m || this.closed) return;
    this.session.touch();
    const s = this.session;
    const page = s.activePage();
    switch (m.type) {
      case 'navigate': page.goto(m.url, { waitUntil: 'commit' }).catch(() => {}); return;
      case 'back': page.goBack({ waitUntil: 'commit' }).catch(() => {}); return;
      case 'forward': page.goForward({ waitUntil: 'commit' }).catch(() => {}); return;
      case 'reload': page.reload({ waitUntil: 'commit' }).catch(() => {}); return;
      case 'tab': s.activate(m.id); return;
      case 'resize': await s.setViewport({ width: m.width, height: m.height }); return;
      default:
    }
    await this.chain;
    const cdp = this.cdp;
    if (!cdp) return;
    if (m.type === 'mouse') await cdp.send('Input.dispatchMouseEvent', this.mouseEvent(m));
    else if (m.type === 'key') await cdp.send('Input.dispatchKeyEvent', keyEvent(m));
    else if (m.type === 'text') await cdp.send('Input.insertText', { text: m.text });
  }

  /**
   * The CDP mouse event of a viewer's mouse message (tracking which buttons are held, for drags).
   * @param {{action: string, x: number, y: number, button: string, clicks: number, dx: number, dy: number, modifiers: number}} m
   */
  mouseEvent(m) {
    if (m.action === 'wheel') {
      return { type: 'mouseWheel', x: m.x, y: m.y, deltaX: m.dx, deltaY: m.dy, modifiers: m.modifiers };
    }
    const bit = BUTTON_BITS[m.button] ?? 0;
    if (m.action === 'down') this.buttons |= bit;
    if (m.action === 'up') this.buttons &= ~bit;
    const held = Object.keys(BUTTON_BITS).find((b) => BUTTON_BITS[b] & this.buttons) ?? 'none';
    return {
      type: MOUSE_TYPES[m.action],
      x: m.x,
      y: m.y,
      modifiers: m.modifiers,
      button: m.action === 'move' ? held : m.button,
      buttons: this.buttons,
      clickCount: m.action === 'move' ? 0 : Math.max(1, m.clicks),
    };
  }

  /**
   * The session closed: tell every viewer why and let them go.
   * @param {string} reason
   */
  close(reason) {
    if (this.closed) return;
    this.closed = true;
    clearTimeout(this.pageTimer);
    for (const ws of this.viewers) {
      send(ws, { type: 'closed', reason });
      ws.close(1000);
    }
    this.viewers.clear();
    this.stop().catch(() => {});
  }
}

/** @param {import('ws').WebSocket} ws @param {object} message */
function send(ws, message) {
  if (ws.readyState === OPEN) ws.send(JSON.stringify(message));
}
