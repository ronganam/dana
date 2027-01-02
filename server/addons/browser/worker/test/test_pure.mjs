/** The worker's pure parts: the key, paths, key mapping, message checks, the proxy's parsing and host
 * check, and the proxy refusing without a browser. Run: npm test */
import assert from 'node:assert/strict';
import { mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import http from 'node:http';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { after, test } from 'node:test';
import { KeyStore, sameKey } from '../src/key.js';
import { keyEvent } from '../src/keys.js';
import { Invalid, actionProblem, newSession, viewMessage, viewport, webUrl } from '../src/messages.js';
import { resolveProfileDir, resolveUpload, safeFileName } from '../src/paths.js';
import { EgressProxy, checkHost, splitHostPort } from '../src/proxy.js';

const tmp = await mkdtemp(path.join(os.tmpdir(), 'browser-worker-'));
after(() => rm(tmp, { recursive: true, force: true }));

test('keys compare in constant time, any length', () => {
  assert.ok(sameKey('abc', 'abc'));
  assert.ok(!sameKey('abc', 'abd'));
  assert.ok(!sameKey('abc', 'abcd'));
  assert.ok(!sameKey('', 'x'));
});

test('the key file: none → no_key; written later → read again; replaced → read again', async () => {
  const file = path.join(tmp, 'worker.key');
  const keys = new KeyStore(file);
  assert.equal(await keys.check('k1'), 'no_key');
  await writeFile(file, 'k1\n');
  assert.equal(await keys.check('k1'), 'ok');
  assert.equal(await keys.check('nope'), 'bad');
  assert.equal(await keys.check(undefined), 'bad');
  await writeFile(file, 'k2');
  assert.equal(await keys.check('k2'), 'ok');
  assert.equal(await keys.check('k1'), 'bad');
  await writeFile(file, '  \n');
  assert.equal(await keys.check('other'), 'no_key');   // a key that does not match reads the file again
});

test('profile folders stay under profiles/', () => {
  const data = '/data';
  assert.equal(resolveProfileDir(data, 'profiles/u1/p1'), '/data/profiles/u1/p1');
  for (const bad of ['profiles', 'profiles/', '/data/profiles/u1', '../profiles/u1', 'profiles/../tmp',
    'profiles/u1/../../x', 'profiles//u1', 'tmp/u1', 'profiles/./u1', 'profiles\\u1', '', null, 5, 'profiles/u1\0']) {
    assert.equal(resolveProfileDir(data, bad), null, String(bad));
  }
});

test('download names are made safe; uploads stay in the session folder', () => {
  assert.equal(safeFileName('report.pdf'), 'report.pdf');
  assert.equal(safeFileName('../../etc/passwd'), 'passwd');
  assert.equal(safeFileName('..\\evil.exe'), 'evil.exe');
  assert.equal(safeFileName('.hidden'), 'hidden');
  assert.equal(safeFileName('a\u0000b<c>.txt'), 'a_b_c_.txt');
  assert.equal(safeFileName(''), 'download');
  assert.equal(safeFileName('..'), 'download');
  assert.equal(safeFileName('קובץ.pdf'), 'קובץ.pdf');
  const long = safeFileName(`${'x'.repeat(300)}.pdf`);
  assert.equal(long.length, 120);
  assert.ok(long.endsWith('.pdf'));
  const dir = '/data/downloads/s1';
  assert.equal(resolveUpload(dir, 's1', 'a.pdf'), '/data/downloads/s1/a.pdf');
  assert.equal(resolveUpload(dir, 's1', 'downloads/s1/a.pdf'), '/data/downloads/s1/a.pdf');
  for (const bad of ['../s2/a.pdf', '/etc/passwd', 'downloads/s1/../../x', '', '..', null]) {
    assert.equal(resolveUpload(dir, 's1', bad), null, String(bad));
  }
});

test('keys map to CDP events with virtual key codes', () => {
  const enter = keyEvent({ action: 'down', key: 'Enter', code: 'Enter', text: '\r', modifiers: 0 });
  assert.deepEqual([enter.type, enter.windowsVirtualKeyCode, enter.text], ['keyDown', 13, '\r']);
  const bs = keyEvent({ action: 'down', key: 'Backspace' });
  assert.deepEqual([bs.type, bs.windowsVirtualKeyCode, bs.code, bs.text], ['rawKeyDown', 8, 'Backspace', undefined]);
  assert.equal(keyEvent({ action: 'up', key: 'Backspace' }).type, 'keyUp');
  for (const [key, vk] of [['Tab', 9], ['Escape', 27], ['ArrowLeft', 37], ['ArrowUp', 38], ['ArrowRight', 39],
    ['ArrowDown', 40], ['Delete', 46], ['Home', 36], ['End', 35], ['PageDown', 34], ['F5', 116], ['Shift', 16]]) {
    assert.equal(keyEvent({ action: 'down', key }).windowsVirtualKeyCode, vk, key);
  }
  const a = keyEvent({ action: 'down', key: 'a' });
  assert.deepEqual([a.type, a.windowsVirtualKeyCode, a.code, a.text], ['keyDown', 65, 'KeyA', 'a']);
  const ctrlA = keyEvent({ action: 'down', key: 'a', code: 'KeyA', modifiers: 2 });
  assert.deepEqual([ctrlA.type, ctrlA.windowsVirtualKeyCode, ctrlA.text], ['rawKeyDown', 65, undefined]);
  const hebrew = keyEvent({ action: 'down', key: 'ש', code: 'KeyA' });
  assert.deepEqual([hebrew.windowsVirtualKeyCode, hebrew.text], [65, 'ש']);
  assert.equal(keyEvent({ action: 'down', key: '7' }).windowsVirtualKeyCode, 55);
  assert.equal(keyEvent({ action: 'down', key: '/' }).windowsVirtualKeyCode, 191);
  const space = keyEvent({ action: 'down', key: ' ' });
  assert.deepEqual([space.windowsVirtualKeyCode, space.code, space.text], [32, 'Space', ' ']);
});

test('a new session: defaults, limits, bad shapes refused', () => {
  const s = newSession({ id: 's1', owner: { user: 'u1', profile: 'p1' }, profile_dir: 'profiles/u1/p1',
    viewport: { width: 5000, height: 100 }, lan: true, locale: 'he-IL', timezone: 'Asia/Jerusalem' });
  assert.deepEqual(s.viewport, { width: 1920, height: 320 });
  assert.equal(s.lan, true);
  const d = newSession({ id: 's2' });
  assert.deepEqual([d.profile_dir, d.lan, d.locale, d.timezone, d.viewport.width], [null, false, 'en-US', 'UTC', 1280]);
  for (const bad of [null, [], { id: '../x' }, { id: '' }, { id: 's', owner: 'x' }, { id: 's', lan: 'yes' },
    { id: 's', profile_dir: 5 }, { id: 's', timezone: '$(x)' }, { id: 's', viewport: { width: 'a' } }]) {
    assert.throws(() => newSession(bad), Invalid, JSON.stringify(bad));
  }
  assert.deepEqual(viewport({ width: 412.4, height: 800 }), { width: 412, height: 800 });
});

test('actions: unknown ones are invalid; missing fields are told in words', () => {
  assert.throws(() => actionProblem({ action: 'explode' }), Invalid);
  assert.throws(() => actionProblem(null), Invalid);
  assert.equal(actionProblem({ action: 'navigate', url: 'https://example.com' }), null);
  assert.match(actionProblem({ action: 'navigate', url: 'file:///etc/passwd' }), /http/);
  assert.match(actionProblem({ action: 'navigate', url: 'javascript:alert(1)' }), /http/);
  assert.match(actionProblem({ action: 'click' }), /ref/);
  assert.equal(actionProblem({ action: 'click', ref: 'e2', button: 'right', double: true }), null);
  assert.match(actionProblem({ action: 'type', ref: 'e2' }), /text/);
  assert.equal(actionProblem({ action: 'type', ref: 'e2', text: '', submit: true }), null);
  assert.equal(actionProblem({ action: 'select', ref: 'e2', values: ['Red'] }), null);
  assert.match(actionProblem({ action: 'select', ref: 'e2', values: [] }), /values/);
  assert.equal(actionProblem({ action: 'press', key: 'Control+A' }), null);
  assert.equal(actionProblem({ action: 'scroll', direction: 'down' }), null);
  assert.equal(actionProblem({ action: 'scroll', ref: 'e5' }), null);
  assert.equal(actionProblem({ action: 'tab', new: 'https://example.com' }), null);
  assert.match(actionProblem({ action: 'tab', new: 'chrome://settings' }), /url/);
  assert.match(actionProblem({ action: 'tab' }), /id, new or close/);
  assert.equal(actionProblem({ action: 'dialog', accept: true, text: 'yes' }), null);
  assert.equal(actionProblem({ action: 'upload', ref: 'e3', files: ['a.pdf'] }), null);
  assert.match(actionProblem({ action: 'wait' }), /seconds or text/);
  assert.equal(actionProblem({ action: 'wait', seconds: 2 }), null);
  assert.equal(actionProblem({ action: 'back' }), null);
  assert.ok(webUrl('http://x.example/a?b'));
  assert.ok(!webUrl('ftp://x.example'));
});

test("a viewer's messages: the fixture's shapes pass, anything else is dropped", async () => {
  const fixture = JSON.parse(await import('node:fs/promises').then((fs) =>
    fs.readFile(new URL('../../../../tests/fixtures/browser_web.json', import.meta.url), 'utf8')));
  for (const m of fixture.input_messages) assert.ok(viewMessage(JSON.stringify(m)), JSON.stringify(m));
  assert.deepEqual(viewMessage('{"type":"resize","width":100,"height":5000}'), { type: 'resize', width: 320, height: 1600 });
  const mouse = viewMessage('{"type":"mouse","action":"down","x":1,"y":2}');
  assert.deepEqual([mouse.button, mouse.clicks, mouse.modifiers], ['left', 1, 0]);
  for (const bad of ['nope', '[]', '{}', '{"type":"mouse","action":"fly","x":1,"y":1}', '{"type":"mouse","action":"down"}',
    '{"type":"key","action":"down"}', '{"type":"text","text":""}', '{"type":"navigate","url":"file:///x"}',
    '{"type":"tab"}', '{"type":"resize"}', '{"type":"eval","code":"1"}']) {
    assert.equal(viewMessage(bad), null, bad);
  }
});

test('proxy parsing: CONNECT targets', () => {
  assert.deepEqual(splitHostPort('example.com:443'), { host: 'example.com', port: 443 });
  assert.deepEqual(splitHostPort('[::1]:8080'), { host: '::1', port: 8080 });
  for (const bad of ['example.com', 'example.com:0', 'example.com:70000', '::1:443', '']) {
    assert.equal(splitHostPort(bad), null, bad);
  }
});

test('the host check: every address must pass, and the checked one is used', async () => {
  const dns = { 'mixed.test': ['93.184.215.14', '127.0.0.1'], 'pub.test': ['93.184.215.14', '2606:2800::1'],
    'lan.test': ['192.168.1.20'], 'meta.test': ['169.254.169.254'] };
  const resolve = async (h) => {
    if (!dns[h]) throw new Error('ENOTFOUND');
    return dns[h].map((address) => ({ address, family: address.includes(':') ? 6 : 4 }));
  };
  assert.deepEqual(await checkHost('pub.test', false, resolve), { address: '93.184.215.14' });
  assert.deepEqual(await checkHost('mixed.test', true, resolve), { refused: 'loopback' });
  assert.deepEqual(await checkHost('lan.test', false, resolve), { refused: 'private' });
  assert.deepEqual(await checkHost('lan.test', true, resolve), { address: '192.168.1.20' });
  assert.deepEqual(await checkHost('meta.test', true, resolve), { refused: 'link-local' });
  assert.deepEqual(await checkHost('[::1]', true, resolve), { refused: 'loopback' });
  assert.deepEqual(await checkHost('nowhere.test', true, resolve), { refused: 'unresolved' });
});

test("the proxy: each session's own port; the base port refuses; 403 (counted) for refused addresses", async () => {
  const session = { id: 's1', lan: false, blocked: 0 };
  const proxy = new EgressProxy({
    resolve: async (h) => (h === 'lan.test' ? [{ address: '10.1.2.3', family: 4 }] : [{ address: '127.0.0.1', family: 4 }]),
  });
  const base = await proxy.listen();
  const port = await proxy.open(session);
  after(() => proxy.close());
  assert.notEqual(port, base);
  const get = (target, p = port) => new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port: p, path: target }, (res) => { res.resume(); resolve(res); }).on('error', reject);
  });
  const connect = (target, p = port) => new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port: p, method: 'CONNECT', path: target });
    req.on('connect', (res, socket) => { socket.destroy(); resolve(res); });
    req.on('response', (res) => { res.resume(); resolve(res); });
    req.on('error', reject);
    req.end();
  });
  let res = await get('http://example.test/', base);
  assert.equal(res.statusCode, 403);
  res = await connect('example.test:443', base);
  assert.equal(res.statusCode, 403);
  assert.equal(session.blocked, 0, 'the base port counts on no session');
  res = await get('http://localhost.test/');
  assert.equal(res.statusCode, 403);
  res = await get('http://127.0.0.1:1/');
  assert.equal(res.statusCode, 403);
  res = await connect('lan.test:443');
  assert.equal(res.statusCode, 403);
  res = await connect('[::1]:443');
  assert.equal(res.statusCode, 403);
  res = await get('ftp://example.test/');
  assert.equal(res.statusCode, 400);
  assert.equal(session.blocked, 4);
  proxy.release('s1');
  await assert.rejects(get('http://example.test/'), /ECONNREFUSED/, 'a closed session has no port');
});

test('the proxy: an answer Node cannot pass on is a 502, and the worker goes on', async () => {
  const address = Object.values(os.networkInterfaces()).flat().find((i) => i.family === 'IPv4' && !i.internal)?.address;
  if (!address) return;                              // loopback is refused: nowhere to serve the site
  let status = '099 Odd';
  const site = net.createServer((s) => {
    s.on('error', () => {});
    s.once('data', () => s.write(`HTTP/1.1 ${status}\r\nConnection: upgrade\r\nUpgrade: x\r\nContent-Length: 0\r\n\r\n`));
  });
  await new Promise((r) => { site.listen(0, '0.0.0.0', r); });
  const proxy = new EgressProxy({ resolve: async () => [{ address, family: 4 }] });
  const port = await proxy.open({ id: 's2', lan: true, blocked: 0 });
  after(() => { proxy.close(); site.close(); });
  const get = () => new Promise((resolve, reject) => {
    const path_ = `http://odd.test:${/** @type {any} */ (site.address()).port}/`;
    http.get({ host: '127.0.0.1', port, path: path_, headers: { host: 'odd.test' }, agent: false, timeout: 3000 },
      (res) => { res.resume(); resolve(res.statusCode); }).on('error', reject)
      .on('timeout', () => reject(new Error(`no answer to ${status}`)));
  });
  for (const [answer, expected] of [['099 Odd', 502], ['000 Odd', 502], ['101 Switching', 502], ['200 OK', 200]]) {
    status = /** @type {string} */ (answer);
    assert.equal(await get(), expected, status);
  }
});

// actions.js loads patchright-core (through sessions.js): skipped where it is not installed.
const hasPlaywright = await import('patchright-core').then(() => true, () => false);

test('navigation errors read as what happened', { skip: !hasPlaywright && 'no patchright-core' }, async () => {
  const { explain } = await import('../src/actions.js');
  assert.match(explain(new Error('page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE at http://x/')), /answered with an error/);
  assert.match(explain(new Error('page.goto: net::ERR_TUNNEL_CONNECTION_FAILED at https://x/')), /not reachable/);
  assert.match(explain(new Error('page.goto: net::ERR_NAME_NOT_RESOLVED at https://x/')), /does not resolve/);
});

test("a context's proxy carries no credentials (with them Playwright intercepts every request, and www.google.com never loaded)",
  { skip: !hasPlaywright && 'no patchright-core' }, async () => {
    const { SessionManager } = await import('../src/sessions.js');
    assert.deepEqual(SessionManager.proxyAt(4321), { server: 'http://127.0.0.1:4321', bypass: '<-loopback>' });
  });

test('downloads go with their session, and at the start those of a worker that stopped; other files stay',
  { skip: !hasPlaywright && 'no patchright-core' }, async () => {
    const { Session } = await import('../src/sessions.js');
    const { startWorker } = await import('../src/worker.js');
    const data = await mkdtemp(path.join(tmp, 'downloads-'));
    const open = (id) => new Session({ id, owner: {}, profile_dir: 'profiles/u/p', viewport: { width: 1, height: 1 },
      lan: false, locale: 'en', timezone: 'UTC' }, { profileAbs: null, tmpDir: null, downloadsDir: path.join(data, 'downloads', id) });
    const left = () => readdir(path.join(data, 'downloads'));
    const file = (saveAs) => /** @type {any} */ ({ suggestedFilename: () => 'statement.pdf', saveAs });
    const [one, two] = [open('s-one'), open('s-two')];
    for (const s of [one, two]) await s.saveDownload(file((to) => writeFile(to, 'private')));
    assert.deepEqual(await left(), ['s-one', 's-two']);
    await one.close('done');
    assert.deepEqual(await left(), ['s-two'], "another open session's stay");
    let finish;
    const late = two.saveDownload(file(async (to) => {
      await new Promise((r) => { finish = r; });
      await mkdir(path.dirname(to), { recursive: true });
      await writeFile(to, 'private');
    }));
    while (!finish) await new Promise((r) => { setTimeout(r, 5); });
    await two.close('done');
    finish();
    await late;
    assert.deepEqual(await left(), [], 'also one that was still being saved');
    await mkdir(path.join(data, 'downloads', 's0123456789abcdef'));
    await writeFile(path.join(data, 'downloads', 's0123456789abcdef', 'statement.pdf'), 'private');
    await writeFile(path.join(data, 'downloads', 'put here by hand.txt'), 'x');
    await mkdir(path.join(data, 'downloads', 'folder'));
    await (await startWorker({ dataDir: data, headless: true })).close();
    assert.deepEqual((await left()).sort(), ['folder', 'put here by hand.txt']);
  });

test("a browser's languages, as a real one sends them", { skip: !hasPlaywright && 'no patchright-core' }, async () => {
  const { acceptLanguages, launchArgs } = await import('../src/sessions.js');
  assert.equal(acceptLanguages('he-IL'), 'he-IL,he,en-US,en');
  assert.equal(acceptLanguages('en-US'), 'en-US,en');
  assert.equal(acceptLanguages('ar'), 'ar,en-US,en');
  const args = launchArgs({ locale: 'he-IL' }, ['/opt/extensions/ublock']);
  assert.ok(args.includes('--load-extension=/opt/extensions/ublock') && args.includes('--accept-lang=he-IL,he,en-US,en'));
  assert.ok(launchArgs({ locale: 'en-US' }, []).includes('--disable-extensions'));
});

test('the policy names the ad blocker by the id Chromium gives its folder', { skip: !hasPlaywright && 'no patchright-core' }, async () => {
  const { extensionId } = await import('../src/sessions.js');
  const policy = JSON.parse(await readFile(new URL('../policies/dana.json', import.meta.url), 'utf8'));
  assert.ok(policy['3rdparty'].extensions[extensionId('/opt/extensions/ublock')].noFiltering.includes('aliexpress.com'));
});
