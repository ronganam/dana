// Which addresses the browser may reach: the egress proxy's rules (docs/browser.md, "The egress proxy").
// Pure: no I/O, so it is tested on its own (test/test_ip.mjs).

/**
 * Parse an IPv4 address in dotted-quad form into a 32-bit unsigned number.
 * @param {string} text
 * @returns {number | null} null when it is not exactly four decimal parts of 0–255
 */
export function parseIPv4(text) {
  const parts = text.split('.');
  if (parts.length !== 4) return null;
  let value = 0;
  for (const part of parts) {
    if (!/^\d{1,3}$/.test(part)) return null;
    const n = Number(part);
    if (n > 255) return null;
    value = value * 256 + n;
  }
  return value;
}

/**
 * Parse an IPv6 address (with `::`, an embedded dotted IPv4 tail, an optional zone `%eth0`) into eight
 * 16-bit groups.
 * @param {string} text
 * @returns {number[] | null}
 */
export function parseIPv6(text) {
  let s = text;
  const zone = s.indexOf('%');
  if (zone >= 0) s = s.slice(0, zone);
  if (!s.includes(':')) return null;
  const lastColon = s.lastIndexOf(':');
  const last = s.slice(lastColon + 1);
  if (last.includes('.')) {                                   // an IPv4 tail: two groups
    const v4 = parseIPv4(last);
    if (v4 === null) return null;
    s = `${s.slice(0, lastColon + 1)}${Math.floor(v4 / 65536).toString(16)}:${(v4 % 65536).toString(16)}`;
  }
  const halves = s.split('::');
  if (halves.length > 2) return null;
  const group = (g) => (/^[0-9a-fA-F]{1,4}$/.test(g) ? parseInt(g, 16) : NaN);
  const head = halves[0] === '' ? [] : halves[0].split(':').map(group);
  const rest = halves.length === 2 ? (halves[1] === '' ? [] : halves[1].split(':').map(group)) : [];
  if ([...head, ...rest].some(Number.isNaN)) return null;
  const known = head.length + rest.length;
  if (halves.length === 2) {
    if (known > 7) return null;
    return [...head, ...new Array(8 - known).fill(0), ...rest];
  }
  return known === 8 ? head : null;
}

/** @param {number} v4 @param {string} base @param {number} bits */
function inV4(v4, base, bits) {
  const b = /** @type {number} */ (parseIPv4(base));
  const size = 2 ** (32 - bits);
  return Math.floor(v4 / size) === Math.floor(b / size);
}

/**
 * Classify an IPv4 address (as a number).
 * @param {number} v4
 * @returns {'unspecified' | 'loopback' | 'link-local' | 'multicast' | 'broadcast' | 'reserved' | 'private' | null}
 */
function classifyV4(v4) {
  if (inV4(v4, '0.0.0.0', 8)) return 'unspecified';
  if (inV4(v4, '127.0.0.0', 8)) return 'loopback';
  if (inV4(v4, '169.254.0.0', 16)) return 'link-local';
  if (v4 === 0xffffffff) return 'broadcast';
  if (inV4(v4, '224.0.0.0', 4)) return 'multicast';
  if (inV4(v4, '240.0.0.0', 4)) return 'reserved';
  if (inV4(v4, '10.0.0.0', 8) || inV4(v4, '172.16.0.0', 12) || inV4(v4, '192.168.0.0', 16)
      || inV4(v4, '100.64.0.0', 10)) return 'private';
  return null;
}

/**
 * Classify an address: why it is special, or null for an ordinary public one. IPv4-mapped
 * (`::ffff:a.b.c.d`), IPv4-compatible (`::a.b.c.d`) and NAT64 (`64:ff9b::/96`) forms are classified
 * as the IPv4 address they carry. Something that is not an IP address at all is `invalid`.
 * @param {string} address
 * @returns {'invalid' | 'unspecified' | 'loopback' | 'link-local' | 'multicast' | 'broadcast' | 'reserved' | 'private' | null}
 */
export function classify(address) {
  const text = String(address).replace(/^\[|\]$/g, '');
  const v4 = parseIPv4(text);
  if (v4 !== null) return classifyV4(v4);
  const g = parseIPv6(text);
  if (!g) return 'invalid';
  const zeroUpTo = (n) => g.slice(0, n).every((x) => x === 0);
  const embedded = g[6] * 65536 + g[7];
  if (zeroUpTo(8)) return 'unspecified';
  if (zeroUpTo(7) && g[7] === 1) return 'loopback';
  if (zeroUpTo(5) && g[5] === 0xffff) return classifyV4(embedded);          // ::ffff:a.b.c.d
  if (zeroUpTo(6)) return classifyV4(embedded);                              // ::a.b.c.d (deprecated)
  if (g[0] === 0x64 && g[1] === 0xff9b && g.slice(2, 6).every((x) => x === 0)) return classifyV4(embedded);
  if ((g[0] & 0xffc0) === 0xfe80) return 'link-local';                       // fe80::/10
  if ((g[0] & 0xff00) === 0xff00) return 'multicast';                        // ff00::/8
  if ((g[0] & 0xfe00) === 0xfc00) return 'private';                          // fc00::/7
  if ((g[0] & 0xffc0) === 0xfec0) return 'private';                          // fec0::/10 (old site-local)
  return null;
}

/**
 * Whether the browser of a session may connect to this address.
 * @param {string} address an IP address (v4 or v6)
 * @param {boolean} lan the session may reach private (LAN) ranges
 * @returns {string | null} the reason it is refused, or null when allowed
 */
export function refusal(address, lan) {
  const kind = classify(address);
  if (kind === null) return null;
  if (kind === 'private' && lan) return null;
  return kind;
}
