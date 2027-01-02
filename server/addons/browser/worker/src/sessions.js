// Open browsers: every session is its own Chromium on a profile folder (a persistent session's under
// profiles/, a fresh one's under tmp/, removed when it closes), so extensions (the ad blocker) run in
// both and both look the same to sites. Each session tracks its tabs, the dialog it waits on, its
// downloads and how busy its pages' network is (docs/browser.md, "The worker").
import { createHash } from 'node:crypto';
import { EventEmitter } from 'node:events';
import { access, mkdir, rm, stat } from 'node:fs/promises';
import path from 'node:path';
// Patchright: Playwright with the page-visible automation leaks (Runtime.enable, console hooks) removed.
import { chromium } from 'patchright-core';
import { restoreCookies, saveCookies } from './cookies.js';
import { log, logError } from './log.js';
import { Invalid } from './messages.js';
import { Passkeys } from './passkeys.js';
import { resolveProfileDir, safeFileName } from './paths.js';
import { View } from './view.js';

/** A refusal with its HTTP status and error code. */
export class HttpError extends Error {
  /** @param {number} status @param {string} code @param {string} message */
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const ARGS = ['--disable-quic', '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
  // A normal browser to sites: no navigator.webdriver (with it Google's reCAPTCHA never lets the user through).
  '--disable-blink-features=AutomationControlled',
  // WebGL in software: the server has no GPU, and Chromium no longer falls back by itself. Without it pages
  // that draw with WebGL (maps) stay empty, and a browser with no WebGL at all looks wrong to sites.
  '--enable-unsafe-swiftshader'];
// Playwright's --enable-automation sets navigator.webdriver and the "controlled by automated software"
// bar; its --disable-extensions would turn the ad blocker off.
const IGNORE_ARGS = ['--enable-automation', '--disable-extensions'];
// The payment sheet and the site sign-in sheet (FedCM) are windows of the browser itself: the live view cannot
// show them and they swallow the page's clicks (docs/browser.md, "Passkeys and other windows of the browser").
// Without them sites use their own pages. Added to Playwright's own list: Chromium reads only the last switch.
// BackForwardCache: a page brought back from it never loads again, so every step after "back" waited 15 s.
const NO_FEATURES = ['WebPayments', 'FedCm', 'BackForwardCache'];
const PLAYWRIGHT_NO_FEATURES = ['AvoidUnnecessaryBeforeUnloadCheckSync', 'DestroyProfileOnBrowserClose',
  'DialMediaRouteProvider', 'GlobalMediaControls', 'HttpsUpgrades', 'LensOverlay', 'PaintHolding',
  'ThirdPartyStoragePartitioning', 'BlockOriginHeaderModificationOnRedirect', 'AvoidCorsURLLoaderRestartOnRedirect',
  'Translate', 'AutoDeElevate', 'OptimizationHints', 'NetworkTimeServiceQuerying', 'AimEnabled'];
const COOKIES_EVERY = 60_000;

/**
 * The languages a browser of `locale` sends, as a real one does: he-IL → he-IL,he,en-US,en.
 * @param {string} locale
 */
export function acceptLanguages(locale) {
  const base = locale.split('-')[0];
  return [...new Set([locale, base, 'en-US', 'en'])].join(',');
}

/**
 * The id Chromium gives an unpacked extension: from its folder's path (policies/dana.json names the ad blocker by it).
 * @param {string} dir
 */
export function extensionId(dir) {
  return createHash('sha256').update(dir).digest('hex').slice(0, 32)
    .replace(/./g, (c) => String.fromCharCode(97 + parseInt(c, 16)));
}

/**
 * Chromium's switches for a session.
 * @param {{locale: string}} spec
 * @param {string[]} extensions unpacked extension folders to load
 */
export function launchArgs(spec, extensions) {
  const args = [...ARGS, `--disable-features=${[...PLAYWRIGHT_NO_FEATURES, ...NO_FEATURES].join(',')}`,
    `--lang=${spec.locale}`, `--accept-lang=${acceptLanguages(spec.locale)}`];
  if (extensions.length) {
    args.push(`--disable-extensions-except=${extensions.join(',')}`, `--load-extension=${extensions.join(',')}`);
  } else {
    args.push('--disable-extensions');
  }
  return args;
}
const DIALOG_TIMEOUT = 60_000;

/** @param {number} ms */
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * A promise that gives up after `ms` with `fallback`.
 * @template T
 * @param {Promise<T>} promise
 * @param {number} ms
 * @param {T} fallback
 * @returns {Promise<T>}
 */
export function within(promise, ms, fallback) {
  let timer;
  return Promise.race([
    promise.catch(() => fallback),
    new Promise((r) => { timer = setTimeout(() => r(fallback), ms); }),
  ]).finally(() => clearTimeout(timer));
}

/**
 * Wait until an extension follows its policy's `noFiltering` list (the ad blocker needs 2–3 s after the browser
 * opens; a page loaded before that is still filtered). At most 6 s; at once without such a policy.
 * @param {import('patchright-core').BrowserContext} context
 * @param {string} id the extension's
 */
async function policyApplied(context, id) {
  for (const end = Date.now() + 6_000; Date.now() < end; await sleep(100)) {
    const worker = context.serviceWorkers().find((w) => w.url().startsWith(`chrome-extension://${id}/`));
    const done = worker && await within(worker.evaluate(async () => {
      const { chrome } = /** @type {any} */ (globalThis);
      const sites = (await chrome.storage.managed.get('noFiltering')).noFiltering;
      if (!sites?.length) return true;
      // Its storage was cleared before the start: once it holds the list, the rules are this start's.
      if (!(await chrome.storage.local.get('admin.noFiltering'))['admin.noFiltering']) return false;
      const rules = await chrome.declarativeNetRequest.getDynamicRules();
      const free = rules.filter((r) => r.action.type === 'allowAllRequests').flatMap((r) => r.condition.requestDomains ?? []);
      return sites.every((s) => free.includes(s));
    }), 1_000, false);
    if (done) return;
  }
  log('extension policy not applied', { id });
}

/** One open browser. Emits `page` (url / title / tabs / loading may have changed), `active` (another
 * tab is shown), `viewport`, `dialog`, `closed` (reason). */
export class Session extends EventEmitter {
  /**
   * @param {{id: string, owner: object, profile_dir: string | null, viewport: {width: number, height: number},
   *          lan: boolean, locale: string, timezone: string}} spec
   * @param {{profileAbs: string | null, tmpDir: string | null, downloadsDir: string}} dirs
   */
  constructor(spec, dirs) {
    super();
    this.id = spec.id;
    this.owner = spec.owner;
    this.profileDir = spec.profile_dir;
    this.profileAbs = dirs.profileAbs;
    this.tmpDir = dirs.tmpDir;
    this.downloadsDir = dirs.downloadsDir;
    this.lan = spec.lan;
    /** @type {Set<import('node:net').Socket>} open connections to the home network */
    this.lanSockets = new Set();
    /** What stood in password fields: no snapshot tells it (actions.js, notePasswords). @type {Set<string>} */
    this.passwords = new Set();
    this.viewport = spec.viewport;
    this.locale = spec.locale;
    this.timezone = spec.timezone;
    this.createdAt = new Date().toISOString();
    this.blocked = 0;
    this.lastUsed = Date.now();
    /** @type {import('patchright-core').BrowserContext | null} */
    this.context = null;
    /** @type {Map<string, import('patchright-core').Page>} */
    this.tabs = new Map();
    /** @type {Map<import('patchright-core').Page, {id: string, inflight: number, loading: boolean, title: string, passkeys: Passkeys, ready: Promise<void>}>} */
    this.pages = new Map();
    /** @type {string[]} tab ids, the most recently shown last */
    this.order = [];
    this.activeId = '';
    this.nextTab = 1;
    /** @type {{dialog: import('patchright-core').Dialog, type: string, message: string, default: string, timer: NodeJS.Timeout} | null} */
    this.dialog = null;
    /** @type {Promise<{name: string, size: number} | null>[]} */
    this.downloads = [];
    this.closing = false;
    this.cookieTimer = null;
    this.queue = Promise.resolve();
    this.view = new View(this);
    this.setMaxListeners(50);
  }

  get kind() {
    return this.profileDir ? 'persistent' : 'fresh';
  }

  /** Mark the session used now (the idle safety net counts from here). */
  touch() {
    this.lastUsed = Date.now();
  }

  /**
   * Run `fn` after everything queued before it (actions and snapshots never interleave).
   * @template T
   * @param {() => Promise<T>} fn
   * @returns {Promise<T>}
   */
  run(fn) {
    const p = this.queue.then(fn);
    this.queue = p.catch(() => {});
    return p;
  }

  /**
   * Take over a context: its pages become tabs, and every page opened later becomes the active tab.
   * @param {import('patchright-core').BrowserContext} context
   */
  async adopt(context) {
    this.context = context;
    context.on('page', (page) => this.activate(this.attach(page)));
    context.on('close', () => {
      if (!this.closing) this.emit('crashed');
    });
    for (const page of context.pages()) this.activate(this.attach(page));
    if (!this.tabs.size) await context.newPage();
    await Promise.all([...this.pages.values()].map((p) => p.ready));
    if (this.profileAbs) {
      const folder = this.profileAbs;
      this.cookieTimer = setInterval(() => { saveCookies(context, folder); }, COOKIES_EVERY);
      this.cookieTimer.unref();
    }
  }

  /**
   * Start tracking a page as a tab.
   * @param {import('patchright-core').Page} page
   * @returns {string} its tab id
   */
  attach(page) {
    const known = this.pages.get(page);
    if (known) return known.id;
    const passkeys = new Passkeys();
    const state = { id: `t${this.nextTab++}`, inflight: 0, loading: false, title: '', passkeys,
      ready: passkeys.attach(/** @type {any} */ (this.context), page) };
    this.tabs.set(state.id, page);
    this.pages.set(page, state);
    const done = () => { state.inflight = Math.max(0, state.inflight - 1); };
    page.on('request', () => { state.inflight++; });
    page.on('requestfinished', done);
    page.on('requestfailed', done);
    page.on('framenavigated', (frame) => {
      if (frame === page.mainFrame()) {
        state.loading = true;
        this.emit('page');
      }
    });
    page.on('domcontentloaded', () => this.emit('page'));
    page.on('load', () => {
      state.loading = false;
      this.emit('page');
    });
    page.on('dialog', (dialog) => this.onDialog(dialog));
    page.on('download', (download) => this.downloads.push(this.saveDownload(download)));
    page.on('close', () => this.detach(page));
    page.setViewportSize(this.viewport).catch(() => {});
    return state.id;
  }

  /** @param {import('patchright-core').Page} page */
  detach(page) {
    const state = this.pages.get(page);
    if (!state) return;
    this.pages.delete(page);
    this.tabs.delete(state.id);
    this.order = this.order.filter((id) => id !== state.id);
    if (this.dialog && !this.tabs.size) this.clearDialog();
    if (this.closing) return;
    if (this.activeId === state.id) {
      const next = this.order.at(-1);
      if (next) this.activate(next);
      else {
        this.activeId = '';
        this.context?.newPage().catch(() => {});      // a session always has a tab
      }
    }
    this.emit('page');
  }

  /**
   * Show a tab: actions, snapshots and the live view follow it.
   * @param {string} id
   * @returns {boolean} whether there is such a tab
   */
  activate(id) {
    const page = this.tabs.get(id);
    if (!page) return false;
    this.order = [...this.order.filter((t) => t !== id), id];
    const changed = this.activeId !== id;
    this.activeId = id;
    page.bringToFront().catch(() => {});
    if (changed) this.emit('active');
    this.emit('page');
    return true;
  }

  /** @returns {import('patchright-core').Page} the active tab's page */
  activePage() {
    const page = this.tabs.get(this.activeId) ?? [...this.tabs.values()].at(-1);
    if (!page) throw new HttpError(409, 'no_page', 'The session has no open tab');
    return page;
  }

  /**
   * Let the browser reach the home network, or not any more (its open connections there are cut).
   * @param {boolean} on
   */
  setLan(on) {
    this.lan = on;                                   // the proxy asks the session for every connection
    if (!on) for (const socket of this.lanSockets) socket.destroy();
  }

  /** The virtual security keys of the active tab. */
  passkeys() {
    return this.pages.get(this.activePage())?.passkeys;
  }

  /**
   * How many requests of a page are still running.
   * @param {import('patchright-core').Page} page
   */
  inflight(page) {
    return this.pages.get(page)?.inflight ?? 0;
  }

  /** @param {import('patchright-core').Dialog} dialog */
  onDialog(dialog) {
    if (this.dialog) {                               // one at a time: a second one is dismissed
      dialog.dismiss().catch(() => {});
      return;
    }
    const timer = setTimeout(() => {
      if (this.dialog?.dialog === dialog) {
        dialog.dismiss().catch(() => {});
        this.clearDialog();
      }
    }, DIALOG_TIMEOUT);
    timer.unref();
    this.dialog = {
      dialog, timer, type: dialog.type(), message: dialog.message().slice(0, 4000), default: dialog.defaultValue(),
    };
    this.emit('dialog');
    this.emit('page');
  }

  clearDialog() {
    if (this.dialog) clearTimeout(this.dialog.timer);
    this.dialog = null;
    this.emit('page');
  }

  /** The open dialog as the snapshot shows it, or null. */
  dialogInfo() {
    return this.dialog ? { type: this.dialog.type, message: this.dialog.message, default: this.dialog.default } : null;
  }

  /**
   * Answer the open dialog.
   * @param {boolean} accept
   * @param {string | undefined} text a prompt's answer
   */
  async answerDialog(accept, text) {
    const d = this.dialog;
    if (!d) return false;
    this.clearDialog();
    await (accept ? d.dialog.accept(text) : d.dialog.dismiss()).catch(() => {});
    return true;
  }

  /**
   * Save a download to downloads/<session>/<name> (a free name); the folder goes with the session.
   * @param {import('patchright-core').Download} download
   * @returns {Promise<{name: string, size: number} | null>}
   */
  async saveDownload(download) {
    try {
      await mkdir(this.downloadsDir, { recursive: true });
      const wanted = safeFileName(download.suggestedFilename());
      const ext = path.extname(wanted);
      const stem = wanted.slice(0, wanted.length - ext.length);
      let name = wanted;
      for (let n = 2; await access(path.join(this.downloadsDir, name)).then(() => true, () => false); n++) {
        name = `${stem} (${n})${ext}`;
      }
      const file = path.join(this.downloadsDir, name);
      await download.saveAs(file);
      const { size } = await stat(file);
      log('session download', { id: this.id, size });
      return { name, size };
    } catch (e) {
      log('session download failed', { id: this.id, error: logError(e) });
      return null;
    } finally {
      if (this.closing) await this.removeDownloads();     // one that was still being saved
    }
  }

  async removeDownloads() {
    await rm(this.downloadsDir, { recursive: true, force: true }).catch(() => {});
  }

  /**
   * A tab's title, without waiting long (a page behind a dialog does not answer).
   * @param {import('patchright-core').Page} page
   */
  async titleOf(page) {
    const state = this.pages.get(page);
    const title = await within(page.title(), 500, state?.title ?? '');
    if (state) state.title = title;
    return title;
  }

  /** `{url, title, loading, tabs}` of the session. */
  async pageInfo() {
    const tabs = [];
    for (const [id, page] of this.tabs) {
      tabs.push({ id, url: page.url(), title: await this.titleOf(page), active: id === this.activeId });
    }
    const active = tabs.find((t) => t.active) ?? tabs.at(-1);
    const page = this.tabs.get(active?.id ?? '');
    return {
      url: active?.url ?? 'about:blank',
      title: active?.title ?? '',
      loading: page ? (this.pages.get(page)?.loading ?? false) : false,
      tabs,
    };
  }

  /** The session as Dana sees it (`<info>`). */
  async info() {
    return {
      id: this.id,
      owner: this.owner,
      profile_dir: this.profileDir,
      lan: this.lan,
      viewport: this.viewport,
      page: await this.pageInfo(),
      created_at: this.createdAt,
      blocked: this.blocked,
    };
  }

  /**
   * Resize every tab.
   * @param {{width: number, height: number}} size
   */
  async setViewport(size) {
    this.viewport = size;
    await Promise.all([...this.tabs.values()].map((p) => p.setViewportSize(size).catch(() => {})));
    this.emit('viewport');
  }

  /**
   * Close the browser (a fresh session's folder is removed, and what any session downloaded).
   * @param {string} reason what viewers are told
   */
  async close(reason) {
    if (this.closing) return;
    this.closing = true;
    if (this.dialog) clearTimeout(this.dialog.timer);
    this.view.close(reason);
    clearInterval(this.cookieTimer);
    if (this.profileAbs && this.context) await within(saveCookies(this.context, this.profileAbs), 5_000, undefined);
    await within(this.context?.close() ?? Promise.resolve(), 15_000, undefined);
    if (this.tmpDir) await rm(this.tmpDir, { recursive: true, force: true }).catch(() => {});
    await this.removeDownloads();
    this.emit('closed', reason);
  }
}

/** All sessions of the worker, and the Chromium they run in. */
export class SessionManager {
  /**
   * @param {{dataDir: string, maxSessions: number, proxy: import('./proxy.js').EgressProxy, idleMs?: number,
   *          headless?: boolean, extensions?: string[]}} options
   */
  constructor(options) {
    this.dataDir = options.dataDir;
    this.maxSessions = options.maxSessions;
    this.proxy = options.proxy;
    this.headless = options.headless ?? true;   // false on a virtual screen (display.js)
    this.extensions = options.extensions ?? [];  // unpacked extension folders (the ad blocker)
    this.idleMs = options.idleMs ?? 60 * 60_000;
    /** @type {Map<string, Session>} */
    this.sessions = new Map();
    /** @type {Map<string, string | null>} sessions being opened: id → profile folder */
    this.opening = new Map();
    this.sweeper = setInterval(() => this.sweep(), 60_000);
    this.sweeper.unref();
  }

  /** @param {string} id */
  get(id) {
    return this.sessions.get(id);
  }

  list() {
    return [...this.sessions.values()];
  }

  /** A context's proxy: the session's own port on the egress proxy. @param {number} port */
  static proxyAt(port) {
    return { server: `http://127.0.0.1:${port}`, bypass: '<-loopback>' };
  }

  /**
   * Open a session.
   * @param {ReturnType<typeof import('./messages.js').newSession>} spec
   * @returns {Promise<Session>}
   */
  async create(spec) {
    let profileAbs = null;
    if (spec.profile_dir !== null) {
      profileAbs = resolveProfileDir(this.dataDir, spec.profile_dir);
      if (!profileAbs) throw new Invalid('profile_dir must be a folder under profiles/');
    }
    if (this.sessions.has(spec.id) || this.opening.has(spec.id)) {
      throw new HttpError(409, 'exists', 'A session with this id is open');
    }
    if (profileAbs && [...this.sessions.values()].map((s) => s.profileAbs).concat([...this.opening.values()])
      .includes(profileAbs)) {
      throw new HttpError(409, 'profile_busy', 'This profile is open in another session');
    }
    if (this.sessions.size + this.opening.size >= this.maxSessions) {
      throw new HttpError(429, 'too_many', `At most ${this.maxSessions} sessions can be open`);
    }
    this.opening.set(spec.id, profileAbs);
    const tmpDir = profileAbs ? null : path.join(this.dataDir, 'tmp', spec.id);
    const session = new Session(spec, {
      profileAbs, tmpDir, downloadsDir: path.join(this.dataDir, 'downloads', spec.id),
    });
    session.once('closed', () => this.proxy.release(session.id));
    try {
      const folder = profileAbs ?? path.join(/** @type {string} */ (tmpDir), 'profile');
      await mkdir(folder, { recursive: true });
      // Only this worker opens a profile (one session each): a lock left by a crash is stale.
      await Promise.all(['SingletonLock', 'SingletonSocket', 'SingletonCookie']
        .map((f) => rm(path.join(folder, f), { force: true }).catch(() => {})));
      // The ad blocker reads its policy (policies/dana.json: the sites it leaves alone) only on its first run in
      // a profile. It keeps nothing of the user's: start it anew, so every profile follows the policy.
      await Promise.all(this.extensions.map((dir) => rm(
        path.join(folder, 'Default', 'Local Extension Settings', extensionId(dir)), { recursive: true, force: true })));
      // The language comes from Chromium's own switches (launchArgs), not Playwright's locale emulation,
      // which reports a single language.
      const context = await chromium.launchPersistentContext(folder, {
        viewport: spec.viewport,
        timezoneId: spec.timezone,
        acceptDownloads: true,
        proxy: SessionManager.proxyAt(await this.proxy.open(session)),
        headless: this.headless,
        channel: 'chromium',
        chromiumSandbox: false,
        args: launchArgs(spec, this.extensions),
        ignoreDefaultArgs: IGNORE_ARGS,
      });
      if (profileAbs) await restoreCookies(context, profileAbs);
      await Promise.all(this.extensions.map((dir) => policyApplied(context, extensionId(dir))));
      this.sessions.set(spec.id, session);
      await session.adopt(context);
    } catch (e) {
      this.sessions.delete(spec.id);
      this.opening.delete(spec.id);
      await session.close('Could not open').catch(() => {});
      log('session error', { id: spec.id, kind: session.kind, error: logError(e) });
      if (/timezone|locale/i.test(String(e?.message))) throw new Invalid(firstLine(e));
      throw e;
    }
    this.opening.delete(spec.id);
    session.on('crashed', () => {
      log('session error', { id: session.id, error: 'the browser stopped' });
      this.close(session.id, 'The browser stopped');
    });
    log('session open', { id: session.id, kind: session.kind, sessions: this.sessions.size });
    return session;
  }

  /**
   * Close a session.
   * @param {string} id
   * @param {string} reason
   * @returns {Promise<boolean>} whether it was open
   */
  async close(id, reason) {
    const session = this.sessions.get(id);
    if (!session) return false;
    this.sessions.delete(id);
    await session.close(reason);
    log('session close', { id, kind: session.kind, reason: JSON.stringify(reason), sessions: this.sessions.size });
    return true;
  }

  /** Close the sessions nobody watched or used for an hour (Dana closes them much sooner). */
  sweep() {
    const now = Date.now();
    for (const s of this.sessions.values()) {
      if (s.view.viewers.size) s.touch();
      else if (now - s.lastUsed > this.idleMs) this.close(s.id, 'Closed after an hour unused').catch(() => {});
    }
  }

  /** Close everything (the worker stops). */
  async closeAll(reason) {
    clearInterval(this.sweeper);
    await Promise.all([...this.sessions.keys()].map((id) => this.close(id, reason)));
  }
}

/** The first line of an error's message, short. */
export function firstLine(e) {
  return String(e?.message ?? e).split('\n')[0].slice(0, 300);
}
