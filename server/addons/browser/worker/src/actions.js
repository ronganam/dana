// The browsing actions of `POST /sessions/{id}/act` and the snapshot / text / screenshot reads
// (docs/browser.md, "Actions"). Each action waits for the page to settle afterwards.
import { stat } from 'node:fs/promises';
import { actionProblem } from './messages.js';
import { resolveUpload } from './paths.js';
import { firstLine, sleep, within } from './sessions.js';

const ACTION_TIMEOUT = 10_000;
const NAVIGATION_TIMEOUT = 30_000;
const QUIET_MS = 500;                // the network counts as quiet after this long with nothing running
const SETTLE_MAX = 3_000;            // …waited for at most this long
const TEXT_LIMIT = 60_000;
const SECRET_FAILED = 'The browser could not fill that in. Take a new snapshot and look at the page.';
const STALE = 'That ref is not on the page any more: take a new snapshot.';

/**
 * Wait for a page to settle: its DOM loaded, then up to 3 s for the network to be quiet.
 * @param {import('./sessions.js').Session} session
 * @param {import('patchright-core').Page} page
 */
export async function settle(session, page) {
  await page.waitForLoadState('domcontentloaded', { timeout: 15_000 }).catch(() => {});
  const end = Date.now() + SETTLE_MAX;
  let quietSince = 0;
  while (Date.now() < end && !session.dialog) {
    if (session.inflight(page) === 0) {
      quietSince ||= Date.now();
      if (Date.now() - quietSince >= QUIET_MS) return;
    } else quietSince = 0;
    await sleep(100);
  }
}

/**
 * What a Playwright error means, in words the model can act on.
 * @param {unknown} e
 * @returns {string}
 */
export function explain(e) {
  const text = String(/** @type {any} */ (e)?.message ?? e);
  if (/aria-ref|getByRef|ref=|not found in the snapshot|stale/i.test(text) && /not found|no element|stale|resolve/i.test(text)) {
    return STALE;
  }
  if (/Timeout \d+ms exceeded/.test(text)) {
    if (/waiting for (locator|getByRef)/i.test(text) || /aria-ref/.test(text)) {
      return 'The element did not become ready in time (not visible, disabled, or covered by something). '
        + 'Take a new snapshot and try another way.';
    }
    return 'The page did not answer in time.';
  }
  if (/ERR_HTTP_RESPONSE_CODE_FAILURE/.test(text)) {
    return 'The site answered with an error and no page (for example 404 Not Found): check the address.';
  }
  if (/ERR_TUNNEL_CONNECTION_FAILED|ERR_PROXY_CONNECTION_FAILED/.test(text)) {
    return 'That address is not reachable from this browser (a local or private network address, or no such site).';
  }
  if (/net::ERR_NAME_NOT_RESOLVED/.test(text)) return 'No such site (the name does not resolve).';
  const line = firstLine(e).replace(/^\w+\.\w+:\s*/, '');
  return line || 'The action failed.';
}

/**
 * Run one action on the session's active tab and answer `{ok, error?, message?, page, download?}`.
 * Throws Invalid (400) only for a body that is no action at all.
 * @param {import('./sessions.js').Session} session
 * @param {any} body
 */
export async function act(session, body) {
  const problem = actionProblem(body);
  const fail = async (message) => ({ ok: false, error: message, message, page: await session.pageInfo() });
  if (problem) return fail(problem);
  if (session.dialog && !['dialog', 'wait', 'tab'].includes(body.action)) {
    return fail(`A ${session.dialog.type} dialog is open (“${session.dialog.message.slice(0, 200)}”): `
      + 'answer it with the dialog action first.');
  }
  const before = session.downloads.length;
  const blockedBefore = session.blocked;
  const page = session.activePage();
  if (typeof body.ref === 'string' && body.ref && (await page.getByRef(body.ref).count().catch(() => 0)) === 0) {
    return fail(STALE);
  }
  // An action that opens a dialog does not end until the dialog is answered: stop waiting for it then.
  let onDialog;
  const dialogOpened = new Promise((resolve) => {
    onDialog = () => resolve('dialog');
    session.once('dialog', onDialog);
  });
  const running = perform(session, page, body);
  running.catch(() => {});
  let outcome;
  try {
    outcome = await Promise.race([running, dialogOpened]);
  } catch (e) {
    if (body.action === 'login' || body.action === 'passkey') return fail(SECRET_FAILED);   // never an error naming the text
    if (session.blocked > blockedBefore) {
      return fail('This browser may not open that address (this machine or a local network).');
    }
    return fail(explain(e));
  } finally {
    session.off('dialog', onDialog);
  }
  if (typeof outcome === 'string' && outcome !== 'dialog') return fail(outcome);
  await sleep(100);                                  // a popup the action opened shows up meanwhile
  if (!session.dialog) await settle(session, session.activePage());
  const answer = { ok: true, page: await session.pageInfo() };
  if (session.downloads.length > before) {
    const download = await within(session.downloads[before], 60_000, null);
    if (download) answer.download = download;
  }
  return answer;
}

/**
 * Do the action. Returns a message for an action that could not be done (answered as ok: false).
 * @param {import('./sessions.js').Session} session
 * @param {import('patchright-core').Page} page
 * @param {any} b
 * @returns {Promise<string | void>}
 */
async function perform(session, page, b) {
  const timeout = ACTION_TIMEOUT;
  const ref = () => page.getByRef(b.ref);
  switch (b.action) {
    case 'navigate':
      await page.goto(b.url, { waitUntil: 'domcontentloaded', timeout: NAVIGATION_TIMEOUT });
      return;
    case 'click':
      if (b.double) await ref().dblclick({ button: b.button ?? 'left', timeout });
      else await ref().click({ button: b.button ?? 'left', timeout });
      return;
    case 'type':
      if (b.clear === false) await ref().pressSequentially(b.text, { timeout });
      else await ref().fill(b.text, { timeout });
      if (b.submit) await ref().press('Enter', { timeout });
      return;
    case 'select':
      await ref().selectOption(typeof b.values === 'string' ? [b.values] : b.values, { timeout });
      return;
    case 'check':
      await ref().setChecked(b.checked ?? true, { timeout });
      return;
    case 'hover':
      await ref().hover({ timeout });
      return;
    case 'press':
      await page.keyboard.press(b.key);
      return;
    case 'scroll': {
      if (b.ref) {
        await ref().scrollIntoViewIfNeeded({ timeout });
        return;
      }
      const { width, height } = session.viewport;
      await page.mouse.move(width / 2, height / 2);
      await page.mouse.wheel(0, (b.direction === 'up' ? -1 : 1) * Math.round(height * 0.8));
      await sleep(300);
      return;
    }
    case 'back':
      if (!(await page.goBack({ waitUntil: 'domcontentloaded', timeout: NAVIGATION_TIMEOUT }))) return 'There is no page to go back to.';
      return;
    case 'forward':
      if (!(await page.goForward({ waitUntil: 'domcontentloaded', timeout: NAVIGATION_TIMEOUT }))) return 'There is no page to go forward to.';
      return;
    case 'reload':
      await page.reload({ waitUntil: 'domcontentloaded', timeout: NAVIGATION_TIMEOUT });
      return;
    case 'tab':
      return tab(session, b);
    case 'dialog':
      if (!(await session.answerDialog(b.accept !== false, b.text))) return 'No dialog is open.';
      return;
    case 'upload': {
      const files = [];
      for (const f of b.files) {
        const full = resolveUpload(session.downloadsDir, session.id, f);
        if (!full || !(await stat(full).then((s) => s.isFile(), () => false))) {
          return `No file “${f}” in this session's downloads.`;
        }
        files.push(full);
      }
      await ref().setInputFiles(files, { timeout });
      return;
    }
    case 'login':
      if (b.field === 'password') session.passwords.add(b.text);
      return login(ref(), b);
    case 'passkey': {
      const site = hostOf(page.url());
      const rp = b.credential.rp_id;
      if (!site || (site !== rp && !site.endsWith(`.${rp}`))) return `This page is not ${rp}.`;
      const ok = await session.passkeys()?.offer({ user_handle: '', ...b.credential });
      return ok ? undefined : 'This tab cannot use a passkey.';
    }
    case 'wait':
      if (typeof b.text === 'string' && b.text) {
        const seen = await page.getByText(b.text).first().waitFor({ state: 'visible', timeout: 10_000 })
          .then(() => true, () => false);
        return seen ? undefined : `“${b.text}” did not appear within 10 seconds.`;
      }
      await sleep(Math.min(10, b.seconds) * 1000);
      return;
    default:
      return `Unknown action ${b.action}`;
  }
}

/** @param {string} url */
function hostOf(url) {
  try {
    return new URL(url).hostname;
  } catch {
    return '';
  }
}

/** @param {string} url */
function originOf(url) {
  try {
    return new URL(url).origin;
  } catch {
    return '';
  }
}

/**
 * What a field is and whose: the address of the document that holds it (a frame's own, not the page's).
 * @param {import('patchright-core').Locator} locator
 */
async function describeField(locator) {
  const handle = await locator.elementHandle({ timeout: ACTION_TIMEOUT });
  const frame = await handle.ownerFrame();
  const { tag, type, max } = await handle.evaluate((/** @type {any} */ el) => ({
    tag: el.tagName.toLowerCase(), type: String(el.type ?? '').toLowerCase(), max: Number(el.maxLength ?? -1) }));
  return { handle, url: frame?.url() ?? '', tag, type, max };
}

/**
 * The `login` action: a username, password or code from the user's password manager into one field, only while
 * that field belongs to `origin` (checked on the very element that is filled) and, for a password, only into a
 * password field: never into one that shows it.
 * @param {import('patchright-core').Locator} locator
 * @param {any} b
 * @returns {Promise<string | void>}
 */
async function login(locator, b) {
  const { handle, url, tag, type, max } = await describeField(locator);
  if (originOf(url) !== b.origin) return 'That field belongs to another site now: take a new snapshot.';
  if (tag !== 'input') return 'That is not a field to type in.';
  if (b.field === 'password' ? type !== 'password' : ['hidden', 'checkbox', 'radio', 'submit', 'button', 'file'].includes(type)) {
    return b.field === 'password' ? 'That is not a password field.' : `That is not a field for a ${b.field}.`;
  }
  if (b.field === 'code' && max === 1) await handle.type(b.text, { timeout: ACTION_TIMEOUT });   // a box per digit
  else await handle.fill(b.text, { timeout: ACTION_TIMEOUT });
  if (b.submit) await handle.press('Enter', { timeout: ACTION_TIMEOUT });
}

/**
 * `{page, field}`: what the element of a ref is and whose document it is in (Dana picks the login by it).
 * @param {import('./sessions.js').Session} session
 * @param {string} ref
 */
export async function field(session, ref) {
  const locator = session.activePage().getByRef(ref);
  if (!ref || (await locator.count().catch(() => 0)) === 0) return { page: await session.pageInfo(), field: null };
  const { url, tag, type } = await describeField(locator);
  return { page: await session.pageInfo(), field: { origin: originOf(url), tag, type } };
}

/**
 * The `tab` action: switch to a tab, open one, or close one.
 * @param {import('./sessions.js').Session} session
 * @param {any} b
 * @returns {Promise<string | void>}
 */
async function tab(session, b) {
  const known = () => [...session.tabs.keys()].join(', ');
  if (b.close) {
    const page = session.tabs.get(b.close);
    if (!page) return `There is no tab ${b.close} (tabs: ${known()}).`;
    await page.close({ runBeforeUnload: false });
    return;
  }
  if (b.id) {
    return session.activate(b.id) ? undefined : `There is no tab ${b.id} (tabs: ${known()}).`;
  }
  const page = await session.context.newPage();       // becomes the active tab
  session.activate(session.attach(page));
  if (typeof b.new === 'string' && b.new) await page.goto(b.new, { waitUntil: 'domcontentloaded', timeout: NAVIGATION_TIMEOUT });
}

/**
 * `{page, snapshot, dialog}` of the active tab.
 * @param {import('./sessions.js').Session} session
 */
export async function snapshot(session) {
  const page = session.activePage();
  let text = '';
  if (session.dialog) {
    text = await within(page.ariaSnapshot({ mode: 'ai', timeout: 1500 }), 2000, '');
  } else {
    // At most ~17 s in all (Dana waits 30 s): a page that never loads answers with what it has.
    try {
      text = await page.ariaSnapshot({ mode: 'ai', timeout: 5_000 });
    } catch {
      await within(settle(session, page), 6_000, undefined);   // navigating right now: once more when loaded
      text = await within(page.ariaSnapshot({ mode: 'ai', timeout: 5_000 }), 6_000, '');
    }
  }
  await notePasswords(session, page);
  return { page: await session.pageInfo(), snapshot: hidePasswords(text, session.passwords), dialog: session.dialogInfo() };
}

/**
 * Remember what stands in the page's password fields (typed by the user or from a saved login), so no snapshot
 * tells it, also after the page's own "show password" turned the field into a plain one.
 * @param {import('./sessions.js').Session} session
 * @param {import('patchright-core').Page} page
 */
async function notePasswords(session, page) {
  const read = Promise.all(page.frames().map((f) => f.locator('input[type=password]')
    .evaluateAll((els) => els.map((/** @type {any} */ el) => String(el.value))).catch(() => [])));
  for (const value of (await within(read, session.dialog ? 500 : 3_000, [])).flat()) {
    if (!value) continue;
    session.passwords.delete(value);
    session.passwords.add(value);
    if (session.passwords.size > 50) session.passwords.delete(session.passwords.values().next().value);
  }
}

/**
 * A snapshot with every field's value that is one of `passwords` replaced. Whole values only: a short password
 * never eats into the page's other text.
 * @param {string} text
 * @param {Set<string>} passwords
 */
export function hidePasswords(text, passwords) {
  if (!passwords.size) return text;
  const known = new Set([...passwords].map((p) => p.replace(/\s+/g, ' ').trim()));
  // A field's value stands after its ref, or on a line of its own under a field that has a placeholder.
  return text.replace(/^(\s*- (?:textbox\b.*?\]|text): )(.*)$/gm, (line, head, value) => {
    let plain = value;
    if (/^["']/.test(value)) {
      try { plain = JSON.parse(value); } catch { plain = value.slice(1, -1).replace(/''/g, "'"); }
    }
    return known.has(String(plain).replace(/\s+/g, ' ').trim()) ? `${head}(hidden)` : line;
  });
}

/**
 * `{page, text}`: the active tab's visible text.
 * @param {import('./sessions.js').Session} session
 */
export async function text(session) {
  const page = session.activePage();
  const body = await within(page.evaluate(() => document.body?.innerText ?? ''), 10_000, '');
  return { page: await session.pageInfo(), text: String(body).slice(0, TEXT_LIMIT) };
}

/**
 * A JPEG of the active tab's viewport.
 * @param {import('./sessions.js').Session} session
 * @returns {Promise<Buffer>}
 */
export function screenshot(session) {
  return session.activePage().screenshot({ type: 'jpeg', quality: 70, timeout: 15_000 });
}
