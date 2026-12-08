// The browser worker (docs/browser.md, "The worker"): `node src/main.js`.
//   BROWSER_DATA          its folder (profiles/, tmp/, downloads/, worker.key); default /data
//   PORT                  the API's port on 127.0.0.1; default 8093
//   HOST                  where the API listens; default 127.0.0.1 (the pod's loopback)
//   BROWSER_MAX_SESSIONS  open sessions at most; default 6 (each its own Chromium, ~400–500 MB)
//   BROWSER_WORKER_VERSION  what /health reports (the image sets Dana's version)
//   BROWSER_HEADLESS      1: no virtual screen (Chromium headless); default: headful on Xvfb when it is installed
//   BROWSER_EXTENSIONS    unpacked extension folders to load, ':'-separated; default: the image's ad blocker
//                         (uBlock Origin Lite in /opt/extensions/ublock); '' for none
import { existsSync } from 'node:fs';
import { startDisplay } from './display.js';
import { log } from './log.js';
import { startWorker } from './worker.js';

const extensions = (process.env.BROWSER_EXTENSIONS ?? '/opt/extensions/ublock').split(':')
  .filter((dir) => dir && existsSync(dir));
const screen = process.env.BROWSER_HEADLESS === '1' ? null : await startDisplay();
const worker = await startWorker({
  headless: !screen,
  extensions,
  dataDir: process.env.BROWSER_DATA || '/data',
  port: Number(process.env.PORT || 8093),
  host: process.env.HOST || '127.0.0.1',
  maxSessions: Number(process.env.BROWSER_MAX_SESSIONS || 6),
  version: process.env.BROWSER_WORKER_VERSION || undefined,
});
log('worker listening', { port: worker.port, max_sessions: worker.manager.maxSessions, display: screen?.display ?? 'headless',
  extensions: extensions.length });

let stopping = false;
for (const signal of ['SIGTERM', 'SIGINT']) {
  process.on(signal, async () => {
    if (stopping) process.exit(1);
    stopping = true;
    log('worker stopping', { signal });
    await worker.close('The worker stopped');
    screen?.stop();
    process.exit(0);
  });
}
