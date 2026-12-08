/** The egress proxy's address rules (src/ip.js): which addresses the browser may reach. Run: npm test */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { classify, parseIPv4, parseIPv6, refusal } from '../src/ip.js';

test('IPv4 parsing is strict dotted quads', () => {
  assert.equal(parseIPv4('1.2.3.4'), 0x01020304);
  assert.equal(parseIPv4('255.255.255.255'), 0xffffffff);
  for (const bad of ['1.2.3', '1.2.3.4.5', '256.1.1.1', '1.2.3.-1', '01234.1.1.1', 'a.b.c.d', '', '1..2.3']) {
    assert.equal(parseIPv4(bad), null, bad);
  }
});

test('IPv6 parsing: ::, embedded IPv4, zones', () => {
  assert.deepEqual(parseIPv6('::'), [0, 0, 0, 0, 0, 0, 0, 0]);
  assert.deepEqual(parseIPv6('::1'), [0, 0, 0, 0, 0, 0, 0, 1]);
  assert.deepEqual(parseIPv6('fe80::1%eth0'), [0xfe80, 0, 0, 0, 0, 0, 0, 1]);
  assert.deepEqual(parseIPv6('::ffff:127.0.0.1'), [0, 0, 0, 0, 0, 0xffff, 0x7f00, 1]);
  assert.deepEqual(parseIPv6('2001:db8:0:0:0:0:2:1'), [0x2001, 0xdb8, 0, 0, 0, 0, 2, 1]);
  assert.deepEqual(parseIPv6('1:2:3:4:5:6:1.2.3.4'), [1, 2, 3, 4, 5, 6, 0x102, 0x304]);
  for (const bad of ['1::2::3', ':1', '1:2:3:4:5:6:7:8:9', '12345::', 'g::1', '1.2.3.4', '::ffff:1.2.3', '1:2:3:4:5:6:7']) {
    assert.equal(parseIPv6(bad), null, bad);
  }
});

const cases = {
  loopback: ['127.0.0.1', '127.255.255.254', '::1', '::ffff:127.0.0.1', '::ffff:7f00:1', '0:0:0:0:0:0:0:1',
    '[::1]', '::127.0.0.1', '64:ff9b::127.0.0.1'],
  unspecified: ['0.0.0.0', '0.1.2.3', '::', '::ffff:0.0.0.0'],
  'link-local': ['169.254.169.254', '169.254.0.1', 'fe80::1', 'febf::1', '::ffff:169.254.169.254', 'fe80::1%eth0'],
  multicast: ['224.0.0.1', '239.255.255.250', 'ff02::1', 'ff05::2', '::ffff:224.0.0.251'],
  broadcast: ['255.255.255.255'],
  reserved: ['240.0.0.1', '250.1.2.3'],
  private: ['10.0.0.1', '10.255.255.255', '172.16.0.1', '172.31.255.255', '192.168.1.1', '100.64.0.1',
    '100.127.255.255', 'fc00::1', 'fd12:3456::1', '::ffff:10.1.2.3', '::ffff:192.168.0.1', '::ffff:c0a8:1',
    'fec0::1'],
  invalid: ['example.com', '', '1.2.3.256', 'localhost'],
};

test('special addresses are classified', () => {
  for (const [kind, addresses] of Object.entries(cases)) {
    for (const a of addresses) assert.equal(classify(a), kind, a);
  }
});

test('public addresses are ordinary, including neighbours of the special ranges', () => {
  for (const a of ['1.1.1.1', '8.8.8.8', '93.184.215.14', '172.15.255.255', '172.32.0.0', '100.63.255.255',
    '100.128.0.0', '169.253.255.255', '169.255.0.0', '11.0.0.0', '9.255.255.255', '192.167.255.255', '192.169.0.0',
    '126.255.255.255', '128.0.0.0', '223.255.255.255', '2606:4700:4700::1111', '2001:4860:4860::8888',
    '::ffff:8.8.8.8', 'fbff::1', 'fe00::1', '2000::1']) {
    assert.equal(classify(a), null, a);
  }
});

test('refusal: private ranges pass only with LAN on; the rest never', () => {
  assert.equal(refusal('192.168.1.10', false), 'private');
  assert.equal(refusal('192.168.1.10', true), null);
  assert.equal(refusal('fd00::5', true), null);
  assert.equal(refusal('::ffff:10.0.0.1', false), 'private');
  for (const a of ['127.0.0.1', '::1', '169.254.169.254', '0.0.0.0', '224.0.0.1', '255.255.255.255', 'fe80::1']) {
    assert.notEqual(refusal(a, true), null, a);
    assert.notEqual(refusal(a, false), null, a);
  }
  assert.equal(refusal('8.8.8.8', false), null);
  assert.equal(refusal('not an ip', true), 'invalid');
});
