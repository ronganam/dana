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
const STALE = 'That ref is not on the page any more: take a new snapshot.';

/**
 * Wait for a page to settle: its DOM loaded, then up to 3 s for the network to be quiet.
 * @param {import('./sessions.js').Session} session
 * @param {import('playwright-core').Page} page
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
 * @param {import('playwright-core').Page} page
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
  return { page: await session.pageInfo(), snapshot: text, dialog: session.dialogInfo() };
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
