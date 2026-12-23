// The shapes the worker accepts: a new session, an action, a viewer's message (docs/browser.md,
// "The worker"). Pure: each returns the cleaned value or throws an Invalid with a readable message.
import { SESSION_ID } from './paths.js';

/** A request that is not what the contract says. */
export class Invalid extends Error {}

const isObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, Math.round(n)));

/**
 * A viewport within the limits a viewer may ask for (320–1920 × 320–1600), clamped.
 * @param {unknown} v
 * @returns {{width: number, height: number}}
 */
export function viewport(v) {
  if (!isObject(v) || !Number.isFinite(v.width) || !Number.isFinite(v.height)) {
    throw new Invalid('viewport needs a numeric width and height');
  }
  return { width: clamp(v.width, 320, 1920), height: clamp(v.height, 320, 1600) };
}

/**
 * Whether a URL is one the browser may be sent to (http or https).
 * @param {unknown} url
 * @returns {boolean}
 */
export function webUrl(url) {
  if (typeof url !== 'string' || url.length > 8192) return false;
  try {
    const u = new URL(url);
    return u.protocol === 'http:' || u.protocol === 'https:';
  } catch {
    return false;
  }
}

/**
 * The body of `POST /sessions`, cleaned (profile_dir is checked against the folder by the caller).
 * @param {unknown} body
 * @returns {{id: string, owner: object, profile_dir: string | null, viewport: {width: number, height: number},
 *            lan: boolean, locale: string, timezone: string}}
 */
export function newSession(body) {
  if (!isObject(body)) throw new Invalid('a JSON object is needed');
  if (typeof body.id !== 'string' || !SESSION_ID.test(body.id)) throw new Invalid('id: 1–64 letters, digits, _ or -');
  const owner = body.owner ?? {};
  if (!isObject(owner)) throw new Invalid('owner must be an object');
  if (JSON.stringify(owner).length > 4096) throw new Invalid('owner is too large');
  const profileDir = body.profile_dir ?? null;
  if (profileDir !== null && typeof profileDir !== 'string') throw new Invalid('profile_dir must be a string or null');
  const locale = body.locale ?? 'en-US';
  const timezone = body.timezone ?? 'UTC';
  if (typeof locale !== 'string' || !/^[A-Za-z0-9-]{2,35}$/.test(locale)) throw new Invalid('locale: a language tag');
  if (typeof timezone !== 'string' || !/^[A-Za-z0-9_+\-/]{1,64}$/.test(timezone)) throw new Invalid('timezone: an IANA zone');
  if (body.lan !== undefined && typeof body.lan !== 'boolean') throw new Invalid('lan must be true or false');
  return {
    id: body.id,
    owner,
    profile_dir: profileDir,
    viewport: body.viewport === undefined ? { width: 1280, height: 800 } : viewport(body.viewport),
    lan: body.lan === true,
    locale,
    timezone,
  };
}

/** The actions of `POST /sessions/{id}/act`. */
export const ACTIONS = new Set(['navigate', 'click', 'type', 'select', 'check', 'hover', 'press', 'scroll',
  'back', 'forward', 'reload', 'tab', 'dialog', 'upload', 'wait', 'login', 'passkey']);

export const LOGIN_FIELDS = new Set(['username', 'password', 'code']);

/**
 * Check an action's fields. Returns null when it is fine, else what is wrong in words (answered as
 * `ok: false`: the model reads it). Throws Invalid only for a body that is no action at all.
 * @param {unknown} body
 * @returns {string | null}
 */
export function actionProblem(body) {
  if (!isObject(body) || typeof body.action !== 'string' || !ACTIONS.has(body.action)) {
    throw new Invalid(`action must be one of ${[...ACTIONS].join(', ')}`);
  }
  const str = (k) => typeof body[k] === 'string' && body[k] !== '';
  const needsRef = ['click', 'type', 'select', 'check', 'hover', 'upload', 'login'];
  if (needsRef.includes(body.action) && !str('ref')) return `${body.action} needs a ref from the snapshot`;
  switch (body.action) {
    case 'navigate':
      return webUrl(body.url) ? null : 'navigate needs an http or https url';
    case 'click':
      if (body.button !== undefined && !['left', 'right', 'middle'].includes(body.button)) return 'button: left or right';
      return null;
    case 'type':
      return typeof body.text === 'string' ? null : 'type needs the text';
    case 'select': {
      const values = typeof body.values === 'string' ? [body.values] : body.values;
      return Array.isArray(values) && values.length && values.every((v) => typeof v === 'string')
        ? null : 'select needs values (labels or values)';
    }
    case 'check':
      return body.checked === undefined || typeof body.checked === 'boolean' ? null : 'checked: true or false';
    case 'press':
      return str('key') && body.key.length <= 64 ? null : 'press needs a key (Enter, Escape, Control+A…)';
    case 'scroll':
      return body.direction === undefined || ['up', 'down'].includes(body.direction) || str('ref')
        ? null : 'direction: up or down';
    case 'tab':
      if (str('id') || str('close')) return null;
      if (body.new !== undefined) return webUrl(body.new) || body.new === '' || body.new === true ? null : 'new: an http or https url';
      return 'tab needs id, new or close';
    case 'dialog':
      return body.text === undefined || typeof body.text === 'string' ? null : 'text must be a string';
    case 'upload':
      return Array.isArray(body.files) && body.files.length && body.files.every((f) => typeof f === 'string')
        ? null : 'upload needs files (names in the session\'s downloads)';
    case 'login':
      if (!LOGIN_FIELDS.has(body.field)) return 'field: username, password or code';
      if (!str('origin')) return 'login needs the origin it is for';
      return str('text') ? null : 'login needs the text';
    case 'passkey': {
      const c = body.credential;
      return isObject(c) && ['id', 'rp_id', 'key'].every((k) => typeof c[k] === 'string' && c[k] !== '')
        && typeof (c.user_handle ?? '') === 'string' ? null : 'passkey needs a credential';
    }
    case 'wait':
      if (body.seconds !== undefined && !(Number.isFinite(body.seconds) && body.seconds >= 0)) return 'seconds: 0–10';
      if (body.text !== undefined && typeof body.text !== 'string') return 'text must be a string';
      return body.seconds === undefined && !str('text') ? 'wait needs seconds or text' : null;
    default:
      return null;
  }
}

const MOUSE_ACTIONS = new Set(['down', 'up', 'move', 'wheel']);
const BUTTONS = new Set(['left', 'right', 'middle', 'none']);

/**
 * A viewer's message, parsed and checked; null for anything that is not one (it is dropped).
 * @param {string} raw the WebSocket text
 * @returns {object | null}
 */
export function viewMessage(raw) {
  let m;
  try {
    m = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isObject(m) || typeof m.type !== 'string') return null;
  const num = (v, d = 0) => (Number.isFinite(v) ? v : d);
  const mods = (v) => (Number.isInteger(v) && v >= 0 && v <= 15 ? v : 0);
  switch (m.type) {
    case 'mouse':
      if (!MOUSE_ACTIONS.has(m.action) || !Number.isFinite(m.x) || !Number.isFinite(m.y)) return null;
      return {
        type: 'mouse', action: m.action, x: m.x, y: m.y,
        button: BUTTONS.has(m.button) ? m.button : 'left',
        clicks: Number.isInteger(m.clicks) ? clamp(m.clicks, 0, 3) : 1,
        dx: clamp(num(m.dx), -10000, 10000), dy: clamp(num(m.dy), -10000, 10000), modifiers: mods(m.modifiers),
      };
    case 'key':
      if (!['down', 'up'].includes(m.action) || typeof m.key !== 'string' || !m.key || m.key.length > 32) return null;
      return {
        type: 'key', action: m.action, key: m.key,
        code: typeof m.code === 'string' && m.code.length <= 32 ? m.code : '',
        text: typeof m.text === 'string' && m.text.length <= 8 ? m.text : undefined,
        modifiers: mods(m.modifiers),
      };
    case 'text':
      return typeof m.text === 'string' && m.text && m.text.length <= 10000 ? { type: 'text', text: m.text } : null;
    case 'navigate':
      return webUrl(m.url) ? { type: 'navigate', url: m.url } : null;
    case 'back': case 'forward': case 'reload':
      return { type: m.type };
    case 'tab':
      return typeof m.id === 'string' && m.id ? { type: 'tab', id: m.id } : null;
    case 'resize':
      try {
        return { type: 'resize', ...viewport(m) };
      } catch {
        return null;
      }
    default:
      return null;
  }
}
