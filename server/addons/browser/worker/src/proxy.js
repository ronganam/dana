// The egress proxy every Chromium goes through (docs/browser.md, "The egress proxy"): each session has
// its own port on 127.0.0.1 and the proxy knows the session by the port (no proxy credentials: with
// them Playwright intercepts every request, and some sites never finish loading under that). It
// resolves the host itself, refuses loopback / link-local / multicast / (without LAN) private
// addresses, and connects to the very address it checked.
import { lookup as dnsLookup } from 'node:dns/promises';
import http from 'node:http';
import net from 'node:net';
import { refusal } from './ip.js';

/**
 * @typedef {{id: string, lan: boolean, blocked: number, lanSockets?: Set<net.Socket>}} ProxySession
 * @typedef {(host: string) => Promise<{address: string, family: number}[]>} Resolve
 */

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

/** The proxy: one HTTP server on 127.0.0.1 per session, tunnelling CONNECT and forwarding
 * absolute-URI requests; plus the base port, which refuses everything (the shared Chromium's launch
 * proxy: each of its contexts names its own session's port). */
export class EgressProxy {
  /**
   * @param {{resolve?: Resolve}} [options]
   */
  constructor(options = {}) {
    this.resolve = options.resolve ?? ((host) => dnsLookup(host, { all: true }));
    /** @type {Map<string, http.Server>} session id → its server */
    this.servers = new Map();
    this.base = this.serverFor(null);
    this.port = 0;
  }

  /**
   * An HTTP server whose requests are the session's (null: refused).
   * @param {ProxySession | null} session
   */
  serverFor(session) {
    const server = http.createServer((req, res) => this.forward(session, req, res));
    server.on('connect', (req, socket, head) => this.tunnel(session, req, socket, head));
    server.on('clientError', (_err, socket) => socket.destroy());
    return server;
  }

  /** @param {http.Server} server @returns {Promise<number>} */
  static async listenOn(server) {
    await new Promise((resolve, reject) => {
      server.once('error', reject);
      server.listen(0, '127.0.0.1', resolve);
    });
    return /** @type {net.AddressInfo} */ (server.address()).port;
  }

  /** Listen on the base port; returns it. */
  async listen() {
    this.port = await EgressProxy.listenOn(this.base);
    return this.port;
  }

  /**
   * Give a session its own port; returns it.
   * @param {ProxySession} session
   */
  async open(session) {
    this.release(session.id);
    const server = this.serverFor(session);
    this.servers.set(session.id, server);
    return EgressProxy.listenOn(server);
  }

  /** Close a session's port and its connections. @param {string} id */
  release(id) {
    const server = this.servers.get(id);
    if (!server) return;
    this.servers.delete(id);
    server.close();
    server.closeAllConnections?.();
  }

  /** Stop listening. */
  close() {
    for (const id of [...this.servers.keys()]) this.release(id);
    this.base.close();
    this.base.closeAllConnections?.();
  }

  /**
   * @param {ProxySession | null} session
   * @param {http.IncomingMessage} req @param {net.Socket} socket @param {Buffer} head
   */
  async tunnel(session, req, socket, head) {
    socket.on('error', () => {});
    if (!session) {
      socket.end('HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n');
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
    if (refusal(checked.address, false)) {            // the home network: cut when the session loses it
      session.lanSockets?.add(socket);
      socket.on('close', () => session.lanSockets?.delete(socket));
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

  /**
   * @param {ProxySession | null} session
   * @param {http.IncomingMessage} req @param {http.ServerResponse} res
   */
  async forward(session, req, res) {
    if (!session) {
      res.writeHead(403, { 'Content-Length': 0 }).end();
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
    });
    const fail = () => {
      if (!res.headersSent) res.writeHead(502, { 'Content-Length': 0 });
      res.end();
    };
    upstream.on('response', (up) => {
      try {                                          // a site may answer what Node will not pass on (status 099)
        res.writeHead(up.statusCode ?? 502, up.rawHeaders);
      } catch {
        up.destroy();
        fail();
        return;
      }
      up.pipe(res);
    });
    upstream.on('upgrade', (_up, socket) => {        // nobody asked for one: it would wait for ever
      socket.destroy();
      fail();
    });
    upstream.on('error', fail);
    req.pipe(upstream);
  }
}
