/** The worker with a real Chromium against a small local site: sessions, snapshot, click / type by ref,
 * tabs, a dialog, a download, the live view (frames, input), the egress proxy, persistent profiles.
 * Skips without patchright-core and its Chromium (npm ci; npx patchright-core install chromium).
 * Run: npm test */
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { generateKeyPairSync } from 'node:crypto';
import { lookup } from 'node:dns/promises';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { after, before, test } from 'node:test';
import { refusal } from '../src/ip.js';

const pw = await import('patchright-core').catch(() => null);
const ws = await import('ws').catch(() => null);
const chromiumPath = pw?.chromium.executablePath();
const extension = process.env.BROWSER_TEST_EXTENSION || '';
// The site is served on this machine's own network address (the proxy refuses loopback): a session
// with LAN on reaches it, one with LAN off is refused when it is private.
const siteHost = Object.values(os.networkInterfaces()).flat()
  .find((i) => i && i.family === 'IPv4' && !i.internal && !refusal(i.address, true))?.address;
const why = !pw || !ws ? 'no node_modules (npm ci)' : !existsSync(chromiumPath) ? 'no Chromium (npx patchright-core install chromium)'
  : !siteHost ? 'no network address to serve the test site on' : '';
const opts = why ? { skip: why } : {};

const PAGES = {
  '/': `<!doctype html><title>Home</title><h1>Test site</h1>
    <form action="/hello"><label>Name <input name="name"></label><button>Send</button></form>
    <a href="/other" target="_blank">Open other</a>
    <button onclick="document.title = confirm('Sure?') ? 'yes' : 'no'">Ask</button>
    <a href="/file" download="report.txt">Get report</a>`,
  '/other': '<!doctype html><title>Other</title><p>The other page</p>',
  '/login': `<!doctype html><title>Login</title>
    <form action="/hello" method="get"><label>Email <input name="user" type="email"></label>
    <label>Password <input id="pw" name="pw" type="password"></label><label>Again <input id="again" type="password" placeholder="Once more"></label><label>Search <input name="q"></label>
    <label>Code <input name="code" autocomplete="one-time-code"></label><button>Sign in</button>
    <button type="button" onclick="pw.type = pw.type === 'text' ? 'password' : 'text'">Show</button></form>
    <iframe src="http://other.localhost:PORT/login-frame" title="ad"></iframe>`,
  '/login-frame': '<!doctype html><label>Frame password <input type="password"></label>',
  '/passkey': `<!doctype html><title>Passkey</title><p id="out">waiting</p><button onclick="signIn()">Use a passkey</button>
    <button onclick="save()">Save a passkey</button><script>
    const challenge = new Uint8Array(32), show = (t) => { out.textContent = t; };
    const signIn = () => navigator.credentials.get({ publicKey: { challenge, rpId: 'app.localhost', timeout: 50000 } })
      .then((c) => show('signed in ' + new TextDecoder().decode(c.response.userHandle)
        + ', count ' + new DataView(c.response.authenticatorData).getUint32(33)), (e) => show('refused ' + e.name));
    const save = () => navigator.credentials.create({ publicKey: { challenge, rp: { id: 'app.localhost', name: 'App' },
      user: { id: new Uint8Array(4), name: 'robin', displayName: 'Robin' }, pubKeyCredParams: [{ type: 'public-key', alg: -7 }] } })
      .then((c) => show('present ' + (new Uint8Array(c.response.getAuthenticatorData())[32] & 1)), (e) => show('refused ' + e.name));
    </script>`,
  '/typing': `<!doctype html><title>Typing</title>
    <input id="f" style="position:absolute;left:10px;top:10px;width:300px;height:40px" aria-label="Field">
    <p id="out"></p>
    <script>f.addEventListener('keydown', e => { if (e.key === 'Enter') out.textContent = 'Got: ' + f.value; });</script>`,
};

// A slider in a frame of another site, as captchas have them: it says how far the held button dragged it.
PAGES['/slider'] = `<!doctype html><title>Slider</title><body style="margin:0">
  <iframe src="http://other.localhost:PORT/slider-frame" style="position:absolute;left:100px;top:100px;width:400px;height:100px;border:0"></iframe>`;
PAGES['/slider-frame'] = `<!doctype html><body style="margin:0"><div id="h" style="position:absolute;left:0;top:0;width:40px;height:40px;background:#888"></div>
  <p id="out" style="margin-top:50px">waiting</p><script>let x0 = null; const gl = document.createElement('canvas').getContext('webgl');
  h.onmousedown = (e) => { x0 = e.clientX; };
  onmousemove = (e) => { if (x0 !== null && e.buttons === 1) h.style.left = e.clientX - x0 + 'px'; };
  onmouseup = () => { if (x0 !== null) out.textContent = 'slid ' + h.style.left + (gl ? ' webgl' : ' no webgl'); x0 = null; };</script>`;

let site;
let siteUrl;
let worker;
let base;
let key;
let dataDir;

before(async () => {
  if (why) return;
  site = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://x');
    if (url.pathname === '/hello') {
      res.writeHead(200, { 'Content-Type': 'text/html' });
      return res.end(`<!doctype html><title>Hello</title><p>Hello ${url.searchParams.get('name')?.replace(/[<&]/g, '')}</p>`);
    }
    if (url.pathname === '/file') {
      res.writeHead(200, { 'Content-Type': 'text/plain', 'Content-Disposition': 'attachment; filename="report.txt"' });
      return res.end('the report\n');
    }
    if (url.pathname === '/visit') {               // a site that keeps its sign-in in a session cookie
      const known = /sid=robin/.test(req.headers.cookie ?? '');
      res.writeHead(200, { 'Content-Type': 'text/html', 'Set-Cookie': 'sid=robin; HttpOnly' });
      return res.end(`<!doctype html><title>${known ? 'Signed in' : 'First visit'}</title>`);
    }
    res.writeHead(PAGES[url.pathname] ? 200 : 404, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end((PAGES[url.pathname] ?? 'not found').replace('PORT', String(site.address().port)));
  });
  await new Promise((r) => site.listen(0, siteHost, r));
  siteUrl = `http://${siteHost}:${site.address().port}`;
  dataDir = await mkdtemp(path.join(os.tmpdir(), 'browser-worker-'));
  key = 'k'.repeat(64);
  await writeFile(path.join(dataDir, 'worker.key'), key);
  const { startWorker } = await import('../src/worker.js');
  // BROWSER_TEST_EXTENSION: an unpacked extension folder (the image's ad blocker) to load in every session.
  worker = await startWorker({ dataDir, maxSessions: 3, version: 'test', extensions: extension ? [extension] : [],
    // *.localhost is a secure context (passkeys need one) and here the test site.
    resolve: async (host) => (host.endsWith('.localhost') ? [{ address: siteHost, family: 4 }] : lookup(host, { all: true })) });
  base = `http://127.0.0.1:${worker.port}`;
});

after(async () => {
  await worker?.close();
  site?.close();
  if (dataDir) await rm(dataDir, { recursive: true, force: true });
});

/** A call to the worker's API. */
async function call(method, route, body, headers = { 'X-Browser-Key': key }) {
  const res = await fetch(base + route, {
    method, headers: { 'Content-Type': 'application/json', ...headers }, body: body && JSON.stringify(body),
  });
  const type = res.headers.get('content-type') ?? '';
  return { status: res.status, body: type.includes('json') ? await res.json() : Buffer.from(await res.arrayBuffer()) };
}

const act = async (id, body) => (await call('POST', `/sessions/${id}/act`, body)).body;
const snap = async (id) => (await call('GET', `/sessions/${id}/snapshot`)).body;
/** The ref of the first line of a snapshot that matches. */
const refOf = (snapshot, pattern) => {
  const line = snapshot.split('\n').find((l) => pattern.test(l));
  assert.ok(line, `nothing like ${pattern} in\n${snapshot}`);
  return /\[ref=(\w+)\]/.exec(line)[1];
};
const fresh = (id, extra = {}) => call('POST', '/sessions', {
  id, owner: { user: 'u1', profile: null }, profile_dir: null, viewport: { width: 800, height: 600 },
  lan: true, locale: 'en-US', timezone: 'UTC', ...extra,
});

test('the key guards everything but /health', opts, async () => {
  const health = await call('GET', '/health', undefined, {});
  assert.deepEqual(health.body, { ok: true, version: 'test', sessions: 0 });
  assert.equal((await call('GET', '/sessions', undefined, {})).status, 401);
  assert.equal((await call('GET', '/sessions', undefined, { 'X-Browser-Key': 'wrong' })).status, 401);
  assert.deepEqual((await call('GET', '/sessions')).body, { sessions: [] });
});

test('a fresh session: snapshot, type and submit by ref, a link to a new tab, a dialog, a download', opts, async () => {
  const created = await fresh('s1', { owner: { user: 'u1', profile: null, extra: 1 } });
  assert.equal(created.status, 200);
  assert.deepEqual(created.body.owner, { user: 'u1', profile: null, extra: 1 });
  assert.deepEqual(created.body.viewport, { width: 800, height: 600 });
  assert.equal(created.body.page.tabs[0].id, 't1');
  assert.equal((await fresh('s1')).body.error, 'exists');
  assert.equal((await call('POST', '/sessions', { id: 's9', profile_dir: '../etc' })).status, 400);

  let r = await act('s1', { action: 'navigate', url: `${siteUrl}/` });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.equal(r.page.title, 'Home');
  // A normal browser to sites: no automation flag (reCAPTCHA never let the user through with it).
  const looks = await worker.manager.get('s1').activePage()
    .evaluate(() => ({ webdriver: navigator.webdriver, languages: navigator.languages }));
  assert.equal(looks.webdriver, false);
  // A real browser's languages (Chromium's --accept-lang), not the single one of locale emulation.
  assert.deepEqual(looks.languages, ['en-US', 'en'], JSON.stringify(looks));
  let s = await snap('s1');
  assert.match(s.snapshot, /heading "Test site"/);
  r = await act('s1', { action: 'type', ref: refOf(s.snapshot, /textbox "Name"/), text: 'Robin', submit: true });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.equal(r.page.title, 'Hello');
  const text = (await call('GET', '/sessions/s1/text')).body;
  assert.match(text.text, /Hello Robin/);
  r = await act('s1', { action: 'click', ref: 'e2' });             // from the old page: stale
  assert.equal(r.ok, false);
  assert.match(r.error, /new snapshot/);

  await act('s1', { action: 'back' });
  s = await snap('s1');
  r = await act('s1', { action: 'click', ref: refOf(s.snapshot, /link "Open other"/) });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.equal(r.page.tabs.length, 2);
  assert.deepEqual(r.page.tabs.find((t) => t.active)?.id, 't2');
  assert.equal(r.page.title, 'Other');
  r = await act('s1', { action: 'tab', close: 't2' });
  assert.deepEqual(r.page.tabs.map((t) => [t.id, t.active]), [['t1', true]]);

  s = await snap('s1');
  r = await act('s1', { action: 'click', ref: refOf(s.snapshot, /button "Ask"/) });
  assert.equal(r.ok, true, JSON.stringify(r));
  s = await snap('s1');
  assert.deepEqual(s.dialog, { type: 'confirm', message: 'Sure?', default: '' });
  r = await act('s1', { action: 'click', ref: 'e1' });
  assert.match(r.error, /dialog/);
  r = await act('s1', { action: 'dialog', accept: true });
  assert.equal(r.ok, true);
  assert.equal(r.page.title, 'yes');
  assert.equal((await snap('s1')).dialog, null);

  s = await snap('s1');
  r = await act('s1', { action: 'click', ref: refOf(s.snapshot, /link "Get report"/) });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(r.download, { name: 'report.txt', size: 11 });
  assert.equal(await readFile(path.join(dataDir, 'downloads', 's1', 'report.txt'), 'utf8'), 'the report\n');

  const shot = await call('GET', '/sessions/s1/screenshot');
  assert.equal(shot.body[0], 0xff);
  assert.equal(shot.body[1], 0xd8);
  r = await act('s1', { action: 'navigate', url: 'file:///etc/passwd' });
  assert.equal(r.ok, false);
  assert.equal((await act('s1', { action: 'explode' })).ok, undefined);
});

test('the live view: frames, page messages, and input reaching the page', opts, async () => {
  await act('s1', { action: 'navigate', url: `${siteUrl}/typing` });
  assert.equal((await new Promise((resolve) => {
    const bad = new ws.WebSocket(`${base.replace('http', 'ws')}/sessions/s1/view`, { headers: { 'X-Browser-Key': 'x' } });
    bad.on('unexpected-response', (_req, res) => resolve(res.statusCode));
    bad.on('error', () => {});
  })), 401);
  const view = new ws.WebSocket(`${base.replace('http', 'ws')}/sessions/s1/view`, { headers: { 'X-Browser-Key': key } });
  const messages = [];
  const frames = [];
  view.on('message', (data, binary) => (binary ? frames.push(data) : messages.push(JSON.parse(String(data)))));
  await new Promise((resolve, reject) => { view.on('open', resolve); view.on('error', reject); });
  const until = async (cond, what) => {
    for (let i = 0; i < 100 && !cond(); i++) await new Promise((r) => setTimeout(r, 100));
    assert.ok(cond(), what);
  };
  await until(() => frames.length > 0, 'a frame');
  assert.equal(frames[0][0], 0xff);
  assert.deepEqual(messages.find((m) => m.type === 'viewport'), { type: 'viewport', width: 800, height: 600 });
  assert.equal(messages.find((m) => m.type === 'page')?.page.title, 'Typing');

  const send = (m) => view.send(JSON.stringify(m));
  send({ type: 'mouse', action: 'down', x: 50, y: 30, button: 'left', clicks: 1, modifiers: 0 });
  send({ type: 'mouse', action: 'up', x: 50, y: 30, button: 'left', clicks: 1, modifiers: 0 });
  send({ type: 'text', text: 'שלום' });
  send({ type: 'key', action: 'down', key: 'Backspace', code: 'Backspace', modifiers: 0 });
  send({ type: 'key', action: 'up', key: 'Backspace', code: 'Backspace', modifiers: 0 });
  send({ type: 'key', action: 'down', key: 'a', code: 'KeyA', text: 'a', modifiers: 0 });
  send({ type: 'key', action: 'up', key: 'a', code: 'KeyA', modifiers: 0 });
  send({ type: 'key', action: 'down', key: 'Enter', code: 'Enter', text: '\r', modifiers: 0 });
  send({ type: 'key', action: 'up', key: 'Enter', code: 'Enter', modifiers: 0 });
  let seen = '';
  for (let i = 0; i < 30 && !/Got:/.test(seen); i++) {
    seen = (await call('GET', '/sessions/s1/text')).body.text;
    await new Promise((r) => setTimeout(r, 100));
  }
  assert.match(seen, /Got: שלוa/);

  await act('s1', { action: 'navigate', url: `${siteUrl}/slider` });
  await new Promise((r) => setTimeout(r, 500));
  const mouse = (action, x) => send({ type: 'mouse', action, x, y: 120, button: 'left', clicks: action === 'move' ? 0 : 1, modifiers: 0 });
  mouse('down', 120);
  for (let x = 140; x <= 320; x += 20) mouse('move', x);
  mouse('up', 320);
  for (let i = 0; i < 30 && !/slid/.test(seen); i++) {
    seen = JSON.stringify((await call('GET', '/sessions/s1/snapshot')).body);
    await new Promise((r) => setTimeout(r, 100));
  }
  assert.match(seen, /slid 200px webgl/);

  send({ type: 'resize', width: 412, height: 700 });
  await until(() => messages.some((m) => m.type === 'viewport' && m.width === 412), 'the new viewport');
  const before = frames.length;
  send({ type: 'navigate', url: `${siteUrl}/other` });
  await until(() => messages.some((m) => m.type === 'page' && m.page.title === 'Other'), 'the page message');
  await until(() => frames.length > before, 'frames of the new page');

  const closed = new Promise((resolve) => view.on('close', resolve));
  assert.deepEqual((await call('DELETE', '/sessions/s1')).body, { ok: true });
  assert.equal(existsSync(path.join(dataDir, 'downloads', 's1')), false, 'what it downloaded goes with it');
  await closed;
  assert.deepEqual(messages.at(-1), { type: 'closed', reason: 'Closed' });
  assert.equal((await call('GET', '/sessions/s1/snapshot')).status, 404);
  assert.ok(!existsSync(path.join(dataDir, 'tmp', 's1')));
});

test('the proxy: loopback refused always, a private address refused with LAN off', opts, async () => {
  assert.equal((await fresh('s2', { lan: false })).status, 200);
  let r = await act('s2', { action: 'navigate', url: `http://127.0.0.1:${worker.port}/health` });
  assert.equal(r.ok, false);
  assert.match(r.error, /may not open/);
  r = await act('s2', { action: 'navigate', url: `http://localhost:${worker.port}/sessions` });
  assert.equal(r.ok, false);
  const isPrivate = refusal(siteHost, false) === 'private';
  if (isPrivate) {
    r = await act('s2', { action: 'navigate', url: `${siteUrl}/` });
    assert.equal(r.ok, false);
  }
  const info = (await call('GET', '/sessions')).body.sessions.find((s) => s.id === 's2');
  assert.ok(info.blocked >= (isPrivate ? 3 : 2), JSON.stringify(info));
  await call('DELETE', '/sessions/s2');
});

test('persistent profiles: one session each, kept on disk; the session limit', opts, async () => {
  const persistent = (id, dir) => call('POST', '/sessions', {
    id, owner: { user: 'u1', profile: 'p1' }, profile_dir: dir, viewport: { width: 800, height: 600 }, lan: true,
  });
  assert.equal((await persistent('p1', 'profiles/u1/p1')).status, 200);
  const busy = await persistent('p2', 'profiles/u1/p1');
  assert.deepEqual([busy.status, busy.body.error], [409, 'profile_busy']);
  assert.equal((await persistent('p3', 'profiles/../p1')).status, 400);
  await act('p1', { action: 'navigate', url: `${siteUrl}/` });
  assert.equal((await fresh('f1')).status, 200);
  assert.equal((await fresh('f2')).status, 200);
  const many = await fresh('f3');
  assert.deepEqual([many.status, many.body.error], [429, 'too_many']);
  const list = (await call('GET', '/sessions')).body.sessions;
  assert.deepEqual(list.map((s) => s.id).sort(), ['f1', 'f2', 'p1']);
  assert.equal(list.find((s) => s.id === 'p1').profile_dir, 'profiles/u1/p1');
  for (const id of ['p1', 'f1', 'f2']) await call('DELETE', `/sessions/${id}`);
  assert.ok(existsSync(path.join(dataDir, 'profiles', 'u1', 'p1', 'Default')));
  assert.equal((await persistent('p2', 'profiles/u1/p1')).status, 200);   // free again
  await call('DELETE', '/sessions/p2');
});

test('a passkey request is answered at once and never takes the page over; a released one signs in', opts, async () => {
  assert.equal((await fresh('k1')).status, 200);
  const at = `http://app.localhost:${site.address().port}`;
  const press = async (name) => act('k1', { action: 'click', ref: refOf((await snap('k1')).snapshot, name) });
  const says = async (pattern) => {
    for (let i = 0; i < 30; i++) {
      const { text } = (await call('GET', '/sessions/k1/text')).body;
      if (pattern.test(text)) return;
      await new Promise((r) => setTimeout(r, 100));
    }
    assert.match((await call('GET', '/sessions/k1/text')).body.text, pattern);
  };
  await act('k1', { action: 'navigate', url: `${at}/passkey` });
  await press(/button "Use a passkey"/);
  await says(/refused NotAllowedError/);
  await press(/button "Save a passkey"/);          // a key that is thrown away must not pass for a real one
  await says(/refused|present 0/);

  const { privateKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
  const credential = { id: Buffer.from('robin-passkey-01').toString('base64'), rp_id: 'app.localhost',
    key: privateKey.export({ type: 'pkcs8', format: 'der' }).toString('base64'), user_handle: Buffer.from('robin').toString('base64') };
  let r = await act('k1', { action: 'passkey', credential: { ...credential, rp_id: 'bank.example' } });
  assert.match(r.error, /not bank\.example/);
  r = await act('k1', { action: 'passkey', credential });
  assert.equal(r.ok, true, JSON.stringify(r));
  await press(/button "Use a passkey"/);
  await says(/signed in robin, count 0/);   // a count that moved would lock the passkey's real owner out
  await call('DELETE', '/sessions/k1');
});

test('a login goes only into a field of its own site, a password only into a password field', opts, async () => {
  assert.equal((await fresh('l1')).status, 200);
  const at = `http://app.localhost:${site.address().port}`;
  await act('l1', { action: 'navigate', url: `${at}/login` });
  const { snapshot } = await snap('l1');
  const ref = (name) => refOf(snapshot, name);
  const fieldOf = async (r) => (await call('GET', `/sessions/l1/field?ref=${r}`)).body.field;
  assert.deepEqual(await fieldOf(ref(/textbox "Password"/)), { origin: at, tag: 'input', type: 'password' });
  assert.equal((await fieldOf(ref(/textbox "Frame password"/))).origin, at.replace('app.', 'other.'));
  assert.equal(await fieldOf('e999'), null);
  const login = (r, field, text, extra = {}) => act('l1', { action: 'login', ref: r, field, text, origin: at, ...extra });
  assert.match((await login(ref(/textbox "Frame password"/), 'password', 'pw-made-up')).error, /another site/);
  const wrong = await login(ref(/textbox "Search"/), 'password', 'pw-made-up');
  assert.match(wrong.error, /not a password field/);
  assert.ok(!JSON.stringify(wrong).includes('pw-made-up'));
  assert.equal((await login(ref(/textbox "Email"/), 'username', 'robin@example.com')).ok, true);
  await login(ref(/textbox "Password"/), 'password', 'pw-made: "up"');
  assert.match((await snap('l1')).snapshot, /textbox "Password".*: \(hidden\)/);
  assert.equal((await login(ref(/textbox "Again"/), 'password', 'pw-made: "up"')).ok, true);   // its value is on a line of its own
  assert.ok(!(await snap('l1')).snapshot.includes('pw-made'), (await snap('l1')).snapshot);
  await act('l1', { action: 'click', ref: ref(/button "Show"/) });   // the page's own "show password"
  const shown = (await snap('l1')).snapshot;
  assert.match(shown, /textbox "Password".*: \(hidden\)/);
  assert.ok(!shown.includes('pw-made'), shown);
  assert.match(shown, /robin@example\.com/);
  await act('l1', { action: 'click', ref: ref(/button "Show"/) });
  const r = await login(ref(/textbox "Password"/), 'password', 'pw-made-up', { submit: true });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.equal(r.page.title, 'Hello');
  assert.match(r.page.url, /user=robin%40example.com&pw=pw-made-up&q=&/);
  await call('DELETE', '/sessions/l1');
});

test('a profile stays signed in after it closes, on sites that use session cookies too', opts, async () => {
  const open = (id) => call('POST', '/sessions', { id, owner: { user: 'u1', profile: 'p9' }, profile_dir: 'profiles/u1/p9', lan: true });
  assert.equal((await open('c1')).status, 200);
  assert.equal((await act('c1', { action: 'navigate', url: `${siteUrl}/visit` })).page.title, 'First visit');
  await call('DELETE', '/sessions/c1');
  assert.equal((await open('c2')).status, 200);
  assert.equal((await act('c2', { action: 'navigate', url: `${siteUrl}/visit` })).page.title, 'Signed in');
  if (refusal(siteHost, false) === 'private') {    // the home network can be taken away from an open browser
    assert.equal((await call('POST', '/sessions/c2/lan', { lan: false })).body.lan, false);
    assert.equal((await act('c2', { action: 'navigate', url: `${siteUrl}/other` })).ok, false);
    await call('POST', '/sessions/c2/lan', { lan: true });
    assert.equal((await act('c2', { action: 'navigate', url: `${siteUrl}/other` })).ok, true);
  }
  await call('DELETE', '/sessions/c2');
});

test('an extension (the ad blocker) runs in fresh sessions too', { ...opts, skip: opts.skip || (!extension && 'no BROWSER_TEST_EXTENSION') }, async () => {
  assert.equal((await fresh('x1')).status, 200);
  const context = worker.manager.get('x1').context;
  const worker_ = context.serviceWorkers().find((w) => w.url().startsWith('chrome-extension://'))
    ?? await context.waitForEvent('serviceworker', { timeout: 10_000 });
  assert.match(worker_.url(), /^chrome-extension:\/\//);
  assert.equal(worker.manager.get('x1').tabs.size, 1, 'no first-run tab of the extension');
  // In the image (which has the policy) the sites it leaves alone are free from the first page on.
  const [sites, free] = await worker_.evaluate(async () => [(await chrome.storage.managed.get('noFiltering')).noFiltering ?? [],
    (await chrome.declarativeNetRequest.getDynamicRules()).flatMap((r) => r.condition.requestDomains ?? [])]);
  assert.deepEqual(sites.filter((s) => !free.includes(s)), []);
  await call('DELETE', '/sessions/x1');
});
