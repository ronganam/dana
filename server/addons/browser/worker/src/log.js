// One line per event to stdout. Never page content, typed text, URLs of pages or keys.

/**
 * Log an event.
 * @param {string} event e.g. "session open"
 * @param {Record<string, string | number | boolean | null | undefined>} [fields]
 */
export function log(event, fields = {}) {
  const parts = Object.entries(fields).filter(([, v]) => v !== undefined).map(([k, v]) => `${k}=${v}`);
  console.log(`${new Date().toISOString()} ${event}${parts.length ? ' ' + parts.join(' ') : ''}`);
}

/**
 * An error's first line made fit for the log: short, with addresses (which say what the user browses) cut out.
 * @param {unknown} e
 * @returns {string}
 */
export function logError(e) {
  const line = String(/** @type {any} */ (e)?.message ?? e).split('\n')[0];
  return JSON.stringify(line.replace(/\b[a-z][a-z0-9+.-]*:\/\/\S+/gi, '<url>').slice(0, 160));
}
