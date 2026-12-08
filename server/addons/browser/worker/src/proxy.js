// The egress proxy every Chromium goes through (docs/browser.md, "The egress proxy"): it knows the
// session by the proxy credentials, resolves the host itself, refuses loopback / link-local /
// multicast / (without LAN) private addresses, and connects to the very address it checked.
import { lookup as dnsLookup } from 'node:dns/promises';
import http from 'node:http';
import net from 'node:net';
import { sameKey } from './key.js';
import { refusal } from './ip.js';

/**
 * @typedef {{id: string, proxyPassword: string, lan: boolean, blocked: number}} ProxySession
 * @typedef {(id: string) => ProxySession | undefined} FindSession
 * @typedef {(host: string) => Promise<{address: string, family: number}[]>} Resolve
 */

/**
 * Parse a Proxy-Authorization Basic header.
 * @param {string | undefined} header
 * @returns {{user: string, password: string} | null}
 */
export function basicAuth(header) {
  const m = /^Basic\s+([A-Za-z0-9+/=]+)\s*$/i.exec(header ?? '');
  if (!m) return null;
  const text = Buffer.from(m[1], 'base64').toString('utf8');
  const colon = text.indexOf(':');
  return colon < 0 ? null : { user: text.slice(0, colon), password: text.slice(colon + 1) };
}

/**
 * Split a CONNECT target (`host:443`, `[::1]:443`) into host and port.
 * @param {string} target
 * @returns {{host: string, port: number} | null}
 */
export function splitHostPort(target) {
  const m = /^(?:\[([^\]]+)\]|([^:[\]]+)):(\d{1,5})$/.exec(target ?? '');
  if (!m) return null;
  const port = Number(m[3]);
  return port >= 1 && port <= 65535 ? { host: m[1] ?? m[2], port } : null;
}

/**
 * Resolve a host and check every address.
 * @param {string} host
 * @param {boolean} lan
 * @param {Resolve} resolve
 * @returns {Promise<{address?: string, refused?: string}>} the address to connect to, or why not
 */
export async function checkHost(host, lan, resolve) {
  const bare = host.replace(/^\[|\]$/g, '');
  let addresses;
  if (net.isIP(bare)) addresses = [{ address: bare }];
  else {
    try {
      addresses = await resolve(bare);
    } catch {
      return { refused: 'unresolved' };
    }
  }
  if (!addresses.length) return { refused: 'unresolved' };
  for (const a of addresses) {
    const why = refusal(a.address, lan);
    if (why) return { refused: why };
  }
  return { address: addresses[0].address };
}

/** The proxy: an HTTP server on 127.0.0.1 that tunnels CONNECT and forwards absolute-URI requests. */
export class EgressProxy {
  /**
   * @param {FindSession} findSession
   * @param {{resolve?: Resolve, log?: (line: string) => void}} [options]
   */
  constructor(findSession, options = {}) {
    this.findSession = findSession;
    this.resolve = options.resolve ?? ((host) => dnsLookup(host, { all: true }));
    this.server = http.createServer((req, res) => this.forward(req, res));
    this.server.on('connect', (req, socket, head) => this.tunnel(req, socket, head));
    this.server.on('clientError', (_err, socket) => socket.destroy());
    this.port = 0;
  }

  /** Listen on a random loopback port; returns the port. */
  async listen() {
    await new Promise((resolve, reject) => {
      this.server.once('error', reject);
      this.server.listen(0, '127.0.0.1', resolve);
    });
    this.port = /** @type {net.AddressInfo} */ (this.server.address()).port;
    return this.port;
  }

  /** Stop listening. */
  close() {
    this.server.close();
    this.server.closeAllConnections?.();
  }

  /**
   * The session a request belongs to, by its proxy credentials.
   * @param {http.IncomingMessage} req
   * @returns {ProxySession | null}
   */
  sessionOf(req) {
    const auth = basicAuth(req.headers['proxy-authorization']);
    if (!auth) return null;
    const session = this.findSession(auth.user);
    return session && sameKey(auth.password, session.proxyPassword) ? session : null;
  }

  /** @param {http.IncomingMessage} req @param {net.Socket} socket @param {Buffer} head */
  async tunnel(req, socket, head) {
    socket.on('error', () => {});
    const session = this.sessionOf(req);
    if (!session) {
      socket.end('HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="dana"\r\n'
        + 'Content-Length: 0\r\nConnection: close\r\n\r\n');
      return;
    }
    const target = splitHostPort(req.url ?? '');
    if (!target) {
      socket.end('HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n');
      return;
    }
    const checked = await checkHost(target.host, session.lan, this.resolve);
    if (!checked.address) {
      if (checked.refused !== 'unresolved') session.blocked++;
      const status = checked.refused === 'unresolved' ? '502 Bad Gateway' : '403 Forbidden';
      socket.end(`HTTP/1.1 ${status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n`);
      return;
    }
    const upstream = net.connect({ host: checked.address, port: target.port });
    let connected = false;
    upstream.on('error', () => {
      if (connected) socket.destroy();
      else socket.end('HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n');
    });
    socket.on('close', () => upstream.destroy());
    upstream.on('connect', () => {
      connected = true;
      socket.write('HTTP/1.1 200 Connection Established\r\n\r\n');
      if (head?.length) upstream.write(head);
      upstream.pipe(socket);
      socket.pipe(upstream);
    });
  }

  /** @param {http.IncomingMessage} req @param {http.ServerResponse} res */
  async forward(req, res) {
    const session = this.sessionOf(req);
    if (!session) {
      res.writeHead(407, { 'Proxy-Authenticate': 'Basic realm="dana"', 'Content-Length': 0 }).end();
      return;
    }
    let url;
    try {
      url = new URL(req.url ?? '');
    } catch {
      url = null;
    }
    if (!url || url.protocol !== 'http:') {
      res.writeHead(400, { 'Content-Length': 0 }).end();
      return;
    }
    const checked = await checkHost(url.hostname, session.lan, this.resolve);
    if (!checked.address) {
      if (checked.refused !== 'unresolved') session.blocked++;
      res.writeHead(checked.refused === 'unresolved' ? 502 : 403, { 'Content-Length': 0 }).end();
      return;
    }
    const headers = { ...req.headers };
    delete headers['proxy-authorization'];
    delete headers['proxy-connection'];
    const upstream = http.request({
      host: checked.address,
      port: url.port || 80,
      method: req.method,
      path: url.pathname + url.search,
      headers,
      setHost: false,
    }, (up) => {
      res.writeHead(up.statusCode ?? 502, up.rawHeaders);
      up.pipe(res);
    });
    upstream.on('error', () => {
      if (!res.headersSent) res.writeHead(502, { 'Content-Length': 0 });
      res.end();
    });
    req.pipe(upstream);
  }
}
