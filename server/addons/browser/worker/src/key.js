// The worker trusts only Dana: every request carries X-Browser-Key, the contents of <data>/worker.key.
import { createHash, timingSafeEqual } from 'node:crypto';
import { readFile } from 'node:fs/promises';

/**
 * Compare two strings in constant time (over their SHA-256, so lengths do not leak either).
 * @param {string} a
 * @param {string} b
 * @returns {boolean}
 */
export function sameKey(a, b) {
  const ha = createHash('sha256').update(String(a)).digest();
  const hb = createHash('sha256').update(String(b)).digest();
  return timingSafeEqual(ha, hb);
}

/** The key file, read at the first request and again whenever a given key does not match it. */
export class KeyStore {
  /** @param {string} file the key file's path */
  constructor(file) {
    this.file = file;
    /** @type {string | null} */
    this.key = null;
  }

  /** Read the file again; an empty or missing file means no key. */
  async reload() {
    try {
      const text = (await readFile(this.file, 'utf8')).trim();
      this.key = text || null;
    } catch {
      this.key = null;
    }
  }

  /**
   * Check a request's key.
   * @param {string | undefined} given the X-Browser-Key header
   * @returns {Promise<'ok' | 'bad' | 'no_key'>}
   */
  async check(given) {
    if (this.key && given && sameKey(given, this.key)) return 'ok';
    await this.reload();                       // Dana may have written (or replaced) it since
    if (!this.key) return 'no_key';
    return given && sameKey(given, this.key) ? 'ok' : 'bad';
  }
}
