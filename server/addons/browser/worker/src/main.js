// The browser worker (docs/browser.md, "The worker"): `node src/main.js`.
//   BROWSER_DATA          its folder (profiles/, tmp/, downloads/, worker.key); default /data
//   PORT                  the API's port on 127.0.0.1; default 8093
//   HOST                  where the API listens; default 127.0.0.1 (the pod's loopback)
//   BROWSER_MAX_SESSIONS  open sessions at most; default 4
//   BROWSER_WORKER_VERSION  what /health reports (the image sets Dana's version)
import { log } from './log.js';
import { startWorker } from './worker.js';

const worker = await startWorker({
  dataDir: process.env.BROWSER_DATA || '/data',
  port: Number(process.env.PORT || 8093),
  host: process.env.HOST || '127.0.0.1',
  maxSessions: Number(process.env.BROWSER_MAX_SESSIONS || 4),
  version: process.env.BROWSER_WORKER_VERSION || undefined,
});
log('worker listening', { port: worker.port, max_sessions: worker.manager.maxSessions });

let stopping = false;
for (const signal of ['SIGTERM', 'SIGINT']) {
  process.on(signal, async () => {
    if (stopping) process.exit(1);
    stopping = true;
    log('worker stopping', { signal });
    await worker.close('The worker stopped');
    process.exit(0);
  });
}
