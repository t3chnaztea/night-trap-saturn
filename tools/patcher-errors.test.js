// Catalog self-test. Run: node patcher-errors.test.js  (synthetic bytes only, no game data)
'use strict';
const assert = require('assert');
const P = require('./patcher-errors.js');

const head = (bytes, size = 0x9800) => { const b = new Uint8Array(size); bytes.forEach(([off, arr]) => b.set(arr, off)); return b; };
const str = (s) => Array.from(s, (c) => c.charCodeAt(0));
const SYNC = [0x00, ...Array(10).fill(0xff), 0x00];

P.configure({
  project: 'test', version: '9.9.9', repo: 't3chnaztea/example', troubleshootingUrl: 'https://example.invalid/README.md',
  release: 'Example (USA)', redump: { url: 'http://redump.org/disc/1/', title: 'Example (USA)' },
  accepted: [{ label: 'Example (USA)', bytes: 1000, sha1: 'a'.repeat(40), sha256: 'b'.repeat(64) }],
  patched: [{ label: 'patched output', sha256: 'c'.repeat(64) }],
  known: [{ label: 'the Japan release', sha256: 'd'.repeat(64) }, { label: 'the Europe release', headerId: 'GXXP01' }],
  headerIds: ['GXXE01'], extensions: ['iso'],
});

const cases = [
  ['zip', head([[0, [0x50, 0x4b, 3, 4]]]), 'x.zip', 'ARCHIVE', /ZIP archive/],
  ['7z', head([[0, [0x37, 0x7a, 0xbc, 0xaf, 0x27, 0x1c]]]), 'x.7z', 'ARCHIVE', /7-Zip/],
  ['rar', head([[0, str('Rar!\x1a\x07\x00')]]), 'x.rar', 'ARCHIVE', /RAR/],
  ['chd', head([[0, str('MComprHD')]]), 'x.chd', 'COMPRESSED_IMAGE', /chdman/],
  ['rvz', head([[0, [...str('RVZ'), 1]]]), 'x.rvz', 'COMPRESSED_IMAGE', /Dolphin/],
  ['wbfs', head([[0, str('WBFS')]]), 'x.wbfs', 'COMPRESSED_IMAGE', /WBFS/],
  ['gcz', head([[0, [0x01, 0xc0, 0x0b, 0xb1]]]), 'x.gcz', 'COMPRESSED_IMAGE', /GCZ/],
  ['nkit', head([[0, str('GXXE01')], [0x1c, [0xc2, 0x33, 0x9f, 0x3d]], [0x200, str('NKIT')]]), 'x.nkit.iso', 'TRIMMED_IMAGE', /ConvertToISO/],
  ['ecm', head([[0, str('ECM\0')]]), 'x.bin.ecm', 'COMPRESSED_IMAGE', /unecm/],
  ['html', head([[0, str('<!DOCTYPE html>')]]), 'x.iso', 'WRONG_FILE', /web page/],
  ['empty', new Uint8Array(0), 'x.iso', 'EMPTY_FILE', /0 bytes/],
  ['cue only', head([[0, str('FILE "x.bin" BINARY')]], 64), 'x.cue', 'SHEET_ONLY', /every BIN/],
];
for (const [name, h, file, code, re] of cases) {
  const e = P.check({ name: file, size: h.length || 0, head: h });
  assert.ok(e, name + ': expected an error');
  assert.strictEqual(e.code, code, name);
  assert.match(e.title + ' ' + e.detail + ' ' + e.next, re, name);
}

const gc = (id) => head([[0, str(id)], [0x1c, [0xc2, 0x33, 0x9f, 0x3d]]]);
let e;
e = P.check({ name: 'x.iso', size: 1000, head: gc('GXXE01'), sha256: 'c'.repeat(64) }); assert.strictEqual(e.code, 'ALREADY_PATCHED'); assert.match(e.next, /directly/);
e = P.check({ name: 'x.iso', size: 1000, head: gc('GXXE01'), sha256: 'd'.repeat(64) }); assert.strictEqual(e.code, 'WRONG_REGION'); assert.match(e.title, /Japan/);
e = P.check({ name: 'x.iso', size: 1000, head: gc('GXXP01') }); assert.strictEqual(e.code, 'WRONG_REGION'); assert.match(e.title, /Europe/);
e = P.check({ name: 'x.iso', size: 1000, head: gc('GZZE01') }); assert.strictEqual(e.code, 'WRONG_GAME'); assert.match(e.title, /GZZE01/);
e = P.check({ name: 'x.iso', size: 500, head: gc('GXXE01') }); assert.strictEqual(e.code, 'TOO_SMALL'); assert.match(e.detail, /Redump/);
e = P.check({ name: 'x.iso', size: 2000, head: gc('GXXE01') }); assert.strictEqual(e.code, 'TOO_LARGE');
e = P.check({ name: 'x.iso', size: 1000, head: gc('GXXE01'), sha256: 'e'.repeat(64) }); assert.strictEqual(e.code, 'CHECKSUM_MISMATCH'); assert.match(e.detail, /a{40}/);
assert.strictEqual(P.check({ name: 'x.iso', size: 1000, head: gc('GXXE01'), sha256: 'b'.repeat(64) }), null);
assert.strictEqual(P.check({ name: 'x.iso', size: 1000, head: gc('GXXE01') }), null);

// Saturn / Sega CD header IDs (raw and cooked)
const sat = head([[0, SYNC], [16, str('SEGA SEGASATURN ')], [16 + 0x20, str('T-1234G   ')], [16 + 0x40, str('J         ')]]);
assert.strictEqual(P.sniff(sat, 'x.bin').id, 'saturn');
assert.strictEqual(P.headerId(sat), 'T-1234G J');
assert.strictEqual(P.sniff(head([[0, str('SEGADISCSYSTEM  ')]]), 'x.iso').id, 'segacd');

// Exceptions and environment
assert.strictEqual(P.fromException(new RangeError('Array buffer allocation failed')).code, 'OUT_OF_MEMORY');
const u = P.fromException(new TypeError('x is undefined'), { size: 1000, sha256: 'f'.repeat(64) });
assert.strictEqual(u.code, 'UNEXPECTED');
assert.match(u.diagnostic, /test 9\.9\.9 \| catalog .* \| size 1000 \| hash ffffffff\.\.ffffffff \| err TypeError/);
assert.ok(!/at .*:\d+:\d+/.test(u.diagnostic), 'no stack trace in the diagnostic');
assert.match(P.issueUrl(u.diagnostic), /^https:\/\/github\.com\/t3chnaztea\/example\/issues\/new\?title=/);
assert.strictEqual(P.browserCheck({ navigator: { userAgent: 'Mozilla/5.0 (iPhone)' }, File: 1, Blob: 1, crypto: { subtle: 1 }, Worker: 1, WebAssembly: 1 }).code, 'MOBILE_BROWSER');
assert.strictEqual(P.browserCheck({ navigator: { userAgent: 'X' }, File: 1, Blob: 1, Worker: 1, WebAssembly: 1 }).code, 'BROWSER_UNSUPPORTED');
assert.strictEqual(P.betaWarning(['Turbo'], 'Dolphin').code, 'BETA_OPTIONS');
assert.strictEqual(P.betaWarning([]), null);

// Never point people at a source for the game.
const all = JSON.stringify([cases.map(([, h, f]) => P.check({ name: f, size: h.length, head: h })), P.fromException(new Error('x'))]);
assert.ok(!/download (the|a) (game|rom|iso)|archive\.org|vimm|myrient|romsfun/i.test(all), 'no game sources');
assert.ok(!/[\u2013\u2014]/.test(require('fs').readFileSync(__dirname + '/patcher-errors.js', 'utf8')), 'no en or em dashes');
// 1.1.0 additions
P.configure({ troubleshootingUrl: 'https://example.invalid/README.md#troubleshooting' });
assert.strictEqual(P.check({ name: 'x.zip', size: 10, head: head([[0, [0x50, 0x4b, 3, 4]]]) }).help, 'https://example.invalid/README.md#archive');
assert.strictEqual(P.check({ name: 'x.iso', size: 1000 }), null, 'missing head is not an empty file');
assert.strictEqual(P.check({ name: 'x.iso', size: 0 }).code, 'EMPTY_FILE');
assert.match(P.check({ name: 'x.bin.ecm', size: 10, head: head([[0, str('ECM\0')]]) }).title, /an ECM/);
assert.match(P.check({ name: 'x.iso', size: 500, head: gc('GXXE01'), label: 'Track 01' }).title, /^Track 01 is smaller/);
assert.strictEqual(P.check({ name: 'x.cue', size: 40, head: head([[0, str('FILE "x.bin" BINARY')]], 64), sheetAlone: true }).code, 'SHEET_ONLY');
const scd = head([[0, SYNC], [16, str('SEGADISCSYSTEM  ')], [16 + 0x180, str('GM T-95035 -00')], [16 + 0x1f0, str('U  ')]]);
assert.strictEqual(P.headerId(scd), 'GM T-95035 -00 U');
P.configure({ patched: [{ label: 'any patched build', headerId: 'GXXE99' }] });
assert.strictEqual(P.check({ name: 'x.iso', size: 1000, head: gc('GXXE99') }).code, 'ALREADY_PATCHED');
P.configure({ quoteHash: 'md5', accepted: [{ label: 'Example', bytes: 1000, sha1: 'a'.repeat(40), md5: '9'.repeat(32) }], patched: [] });
assert.match(P.check({ name: 'x.iso', size: 500, head: gc('GXXE01') }).detail, /MD5 9{32}/);
P.configure({ accepted: [{ label: 'No size', sha256: 'b'.repeat(64) }] });
assert.ok(!/NaN/.test(P.check({ name: 'x.iso', size: 1000, head: gc('GXXE01'), sha256: 'e'.repeat(64) }).detail), 'no NaN bytes');
assert.strictEqual(P.isOutOfMemory(new Error('WebAssembly.Memory(): could not allocate memory')), true);
assert.strictEqual(P.browserCheck({ navigator: { userAgent: 'X' }, File: 1, Blob: 1, crypto: { subtle: 1 }, Worker: 1, WebAssembly: 1 }, [['DecompressionStream', 'gzip streams']]).code, 'BROWSER_UNSUPPORTED');
assert.strictEqual(P.betaWarning(['A'], 'Beetle', 'Keep the default.').next, 'Keep the default.');
console.log('patcher-errors 1.1.0 additions: passed');
console.log('patcher-errors: all checks passed');
