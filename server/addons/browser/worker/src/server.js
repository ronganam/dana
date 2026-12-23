// The worker's HTTP API and the live view WebSocket (docs/browser.md, "HTTP").
import http from 'node:http';
import { WebSocketServer } from 'ws';
import { act, field, screenshot, snapshot, text } from './actions.js';
import { log, logError } from './log.js';
import { Invalid, newSession, viewport } from './messages.js';
import { HttpError, firstLine } from './sessions.js';

const MAX_BODY = 1024 * 1024;

/**
 * @param {http.ServerResponse} res
 * @param {number} status
 * @param {object} body
 */
function json(res, status, body) {
  const data = Buffer.from(JSON.stringify(body));
  res.writeHead(status, { 'Content-Type': 'application/json', 'Content-Length': data.length }).end(data);
}

/** @param {http.IncomingMessage} req @returns {Promise<any>} */
async function readJson(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY) throw new Invalid('The body is too large');
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString('utf8');
  if (!raw.trim()) return {};
  try {
    return JSON.parse(raw);
  } catch {
    throw new Invalid('The body is not JSON');
  }
}

/**
 * The worker's server: the API and the WebSocket upgrade of `/sessions/{id}/view`.
 * @param {{manager: import('./sessions.js').SessionManager, keys: import('./key.js').KeyStore, version: string}} deps
 * @returns {http.Server}
 */
export function createServer({ manager, keys, version }) {
  const wss = new WebSocketServer({ noServer: true, maxPayload: 256 * 1024 });

  /** Check the key; answers the refusal itself and returns false when it does not match. */
  async function authorized(req, refuse) {
    const verdict = await keys.check(/** @type {string | undefined} */ (req.headers['x-browser-key']));
    if (verdict === 'ok') return true;
    if (verdict === 'no_key') refuse(503, { error: 'no_key', message: 'The worker has no key file yet' });
    else refuse(401, { error: 'unauthorized', message: 'The key does not match' });
    return false;
  }

  /** @param {http.IncomingMessage} req @param {http.ServerResponse} res */
  async function handle(req, res) {
    const url = new URL(req.url ?? '/', 'http://worker');
    const parts = url.pathname.split('/').filter(Boolean);
    const method = req.method ?? 'GET';
    if (url.pathname === '/health') {
      return json(res, 200, { ok: true, version, sessions: manager.list().length });
    }
    if (!(await authorized(req, (status, body) => json(res, status, body)))) return;
    if (parts[0] !== 'sessions' || parts.length > 3) throw new HttpError(404, 'not_found', 'No such route');
    if (parts.length === 1) {
      if (method === 'GET') {
        return json(res, 200, { sessions: await Promise.all(manager.list().map((s) => s.info())) });
      }
      if (method === 'POST') {
        const session = await manager.create(newSession(await readJson(req)));
        return json(res, 200, await session.info());
      }
      throw new HttpError(405, 'method', 'GET or POST');
    }
    const session = manager.get(parts[1]);
    if (!session) throw new HttpError(404, 'not_found', 'No such session');
    session.touch();
    const route = `${method} ${parts[2] ?? ''}`;
    switch (route) {
      case 'DELETE ':
        await manager.close(session.id, 'Closed');
        return json(res, 200, { ok: true });
      case 'GET ':
        return json(res, 200, await session.info());
      case 'GET snapshot':
        return json(res, 200, await session.run(() => snapshot(session)));
      case 'GET text':
        return json(res, 200, await session.run(() => text(session)));
      case 'GET screenshot': {
        const jpeg = await session.run(() => screenshot(session));
        res.writeHead(200, { 'Content-Type': 'image/jpeg', 'Content-Length': jpeg.length }).end(jpeg);
        return;
      }
      case 'GET field':
        return json(res, 200, await session.run(() => field(session, url.searchParams.get('ref') ?? '')));
      case 'POST lan': {
        const { lan } = await readJson(req);
        if (typeof lan !== 'boolean') throw new Invalid('lan must be true or false');
        session.setLan(lan);
        return json(res, 200, await session.info());
      }
      case 'POST act': {
        const body = await readJson(req);
        return json(res, 200, await session.run(() => act(session, body)));
      }
      case 'POST viewport': {
        const size = viewport(await readJson(req));
        await session.setViewport(size);
        return json(res, 200, await session.info());
      }
      default:
        throw new HttpError(404, 'not_found', 'No such route');
    }
  }

  const server = http.createServer((req, res) => {
    handle(req, res).catch((e) => {
      if (res.headersSent) return res.destroy();
      if (e instanceof Invalid) return json(res, 400, { error: 'invalid', message: e.message });
      if (e instanceof HttpError) return json(res, e.status, { error: e.code, message: e.message });
      const id = new URL(req.url ?? '/', 'http://worker').pathname.split('/')[2];
      if (id && !manager.get(id)) return json(res, 404, { error: 'not_found', message: 'The session closed' });
      log('request error', { route: `${req.method} ${req.url?.replace(/\?.*/, '')}`, error: logError(e) });
      return json(res, 500, { error: 'failed', message: firstLine(e) });
    });
  });

  server.on('upgrade', async (req, socket, head) => {
    socket.on('error', () => {});
    const refuse = (status, body) => {
      const data = JSON.stringify(body);
      socket.end(`HTTP/1.1 ${status} ${http.STATUS_CODES[status]}\r\nContent-Type: application/json\r\n`
        + `Content-Length: ${Buffer.byteLength(data)}\r\nConnection: close\r\n\r\n${data}`);
    };
    const parts = new URL(req.url ?? '/', 'http://worker').pathname.split('/').filter(Boolean);
    if (!(await authorized(req, refuse))) return;
    const session = parts.length === 3 && parts[0] === 'sessions' && parts[2] === 'view' ? manager.get(parts[1]) : null;
    if (!session || session.closing) return refuse(404, { error: 'not_found', message: 'No such session' });
    wss.handleUpgrade(req, socket, head, (ws) => {
      ws.isAlive = true;
      ws.on('pong', () => { ws.isAlive = true; });
      session.view.add(ws).catch(() => {});
    });
  });

  // Viewers that went away without closing are let go.
  const heartbeat = setInterval(() => {
    for (const ws of wss.clients) {
      if (!ws.isAlive) ws.terminate();
      else {
        ws.isAlive = false;
        ws.ping();
      }
    }
  }, 30_000);
  heartbeat.unref();
  server.on('close', () => clearInterval(heartbeat));
  return server;
}
