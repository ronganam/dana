// A profile's session cookies (docs/browser.md, "Staying signed in"). Chromium forgets cookies without an end
// date when it closes, which signs the user out of many sites each time their browser is put away. They are kept
// next to the profile and put back when it opens, as a browser that continues where it left off does.
import { readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { log, logError } from './log.js';

export const FILE = 'session-cookies.json';
const KEEP_MS = 30 * 24 * 3600_000;

/**
 * The cookies without an end date, as they are put back.
 * @param {object[]} cookies
 */
export function sessionOnly(cookies) {
  return cookies.filter((c) => c.expires === -1 || c.expires === undefined);
}

/**
 * Write the context's session cookies next to its profile (never throws).
 * @param {import('patchright-core').BrowserContext} context
 * @param {string} folder the profile's folder
 */
export async function saveCookies(context, folder) {
  try {
    const cookies = sessionOnly(await context.cookies());
    const file = path.join(folder, FILE);
    await writeFile(`${file}.tmp`, JSON.stringify({ at: Date.now(), cookies }), { mode: 0o600 });
    await rename(`${file}.tmp`, file);
  } catch (e) {
    log('session cookies not saved', { error: logError(e) });
  }
}

/**
 * Put a profile's session cookies back (none, or a month old: nothing).
 * @param {import('patchright-core').BrowserContext} context
 * @param {string} folder
 */
export async function restoreCookies(context, folder) {
  let saved;
  try {
    saved = JSON.parse(await readFile(path.join(folder, FILE), 'utf8'));
  } catch {
    return;
  }
  if (!Array.isArray(saved?.cookies) || !(Date.now() - saved.at < KEEP_MS)) return;
  // One at a time: a cookie Chromium refuses must not lose the others.
  await context.addCookies(saved.cookies).catch(async () => {
    for (const c of saved.cookies) await context.addCookies([c]).catch(() => {});
  });
}
