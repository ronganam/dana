// Start the worker: its folders, the egress proxy, the sessions and the API (used by main.js and the tests).
import { mkdir, readFile, readdir, rm } from 'node:fs/promises';
import path from 'node:path';
import { KeyStore } from './key.js';
import { EgressProxy } from './proxy.js';
import { createServer } from './server.js';
import { SessionManager } from './sessions.js';

/**
 * Start a worker.
 * @param {{dataDir: string, port?: number, host?: string, maxSessions?: number, version?: string,
 *          idleMs?: number, resolve?: import('./proxy.js').Resolve, headless?: boolean, extensions?: string[]}} options
 * @returns {Promise<{port: number, proxyPort: number, manager: SessionManager, close: (reason?: string) => Promise<void>}>}
 */
export async function startWorker(options) {
  const dataDir = path.resolve(options.dataDir);
  // Fresh sessions' folders left by a worker that stopped without closing them.
  await rm(path.join(dataDir, 'tmp'), { recursive: true, force: true });
  await removeOldDownloads(path.join(dataDir, 'downloads'));
  for (const dir of ['profiles', 'tmp', 'downloads']) await mkdir(path.join(dataDir, dir), { recursive: true });

  const proxy = new EgressProxy({ resolve: options.resolve });
  const proxyPort = await proxy.listen();
  const manager = new SessionManager({
    dataDir, maxSessions: options.maxSessions ?? 6, proxy, idleMs: options.idleMs, headless: options.headless,
    extensions: options.extensions,
  });
  const version = options.version ?? await packageVersion();
  const server = createServer({ manager, keys: new KeyStore(path.join(dataDir, 'worker.key')), version });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(options.port ?? 0, options.host ?? '127.0.0.1', resolve);
  });
  const port = /** @type {import('node:net').AddressInfo} */ (server.address()).port;
  return {
    port,
    proxyPort,
    manager,
    async close(reason = 'The worker stopped') {
      server.close();
      server.closeAllConnections();
      await manager.closeAll(reason);
      proxy.close();
    },
  };
}

/**
 * Remove what sessions of a worker that stopped downloaded: the folders named after one of Dana's
 * sessions, nothing else there.
 * No session is open yet.
 * @param {string} downloads
 */
async function removeOldDownloads(downloads) {
  for (const entry of await readdir(downloads, { withFileTypes: true }).catch(() => [])) {
    if (entry.isDirectory() && /^s[0-9a-f]{16}$/.test(entry.name)) {
      await rm(path.join(downloads, entry.name), { recursive: true, force: true }).catch(() => {});
    }
  }
}

/** The worker's version: its package.json's. */
async function packageVersion() {
  const pkg = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8'));
  return pkg.version;
}
