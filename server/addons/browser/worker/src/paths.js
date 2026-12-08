// Where a session's files may be: checks of the paths Dana and the pages give (pure but for `path`).
import path from 'node:path';

/** A session id is used in folder names: letters, digits, `_` and `-` only. */
export const SESSION_ID = /^[A-Za-z0-9_-]{1,64}$/;

/**
 * Resolve a persistent session's `profile_dir` ("profiles/<user>/<profile>") under the data folder.
 * @param {string} dataDir BROWSER_DATA
 * @param {unknown} profileDir as Dana sent it
 * @returns {string | null} the absolute folder, or null when it is not a folder strictly inside `profiles/`
 */
export function resolveProfileDir(dataDir, profileDir) {
  if (typeof profileDir !== 'string' || !profileDir || profileDir.length > 512) return null;
  if (path.isAbsolute(profileDir) || profileDir.includes('\0') || profileDir.includes('\\')) return null;
  const parts = profileDir.split('/');
  if (parts[0] !== 'profiles' || parts.length < 2) return null;
  if (parts.some((p) => p === '' || p === '.' || p === '..')) return null;
  const root = path.resolve(dataDir, 'profiles');
  const full = path.resolve(dataDir, profileDir);
  return full.startsWith(root + path.sep) ? full : null;
}

/**
 * A downloaded file's name made safe to save: no folders, no control characters, no leading dots,
 * at most 120 characters (the extension kept).
 * @param {unknown} name the name the site suggested
 * @returns {string}
 */
export function safeFileName(name) {
  let s = String(name ?? '').split(/[/\\]/).pop() ?? '';
  s = s.replace(/[\u0000-\u001f\u007f<>:"|?*]/g, '_').replace(/^[.\s]+/, '').replace(/[.\s]+$/, '');
  if (!s) s = 'download';
  if (s.length > 120) {
    const ext = path.extname(s).slice(0, 16);
    s = s.slice(0, 120 - ext.length) + ext;
  }
  return s;
}

/**
 * Resolve a file to upload: a name or path under the session's downloads folder
 * (`report.pdf`, `downloads/<session>/report.pdf`).
 * @param {string} downloadsDir the session's folder (absolute)
 * @param {string} sessionId
 * @param {unknown} file
 * @returns {string | null} the absolute path, or null when it would leave the folder
 */
export function resolveUpload(downloadsDir, sessionId, file) {
  if (typeof file !== 'string' || !file || file.includes('\0') || path.isAbsolute(file)) return null;
  const prefix = `downloads/${sessionId}/`;
  const rel = file.startsWith(prefix) ? file.slice(prefix.length) : file;
  const full = path.resolve(downloadsDir, rel);
  return full.startsWith(path.resolve(downloadsDir) + path.sep) ? full : null;
}
