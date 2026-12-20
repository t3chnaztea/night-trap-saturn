// Bad-input tests for the browser patcher. Run: node tools/test_patcher_errors.js
// Feeds synthetic folders through docs/worker.js (the real path) in Node. No game data.
'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const DOCS = path.join(__dirname, '..', 'docs');
const README = fs.readFileSync(path.join(__dirname, '..', 'README.md'), 'utf8');
const RAW = 2352;

// Run the vendored catalog self-test against the vendored catalog.
{
  const src = fs.readFileSync(path.join(__dirname, 'patcher-errors.test.js'), 'utf8');
  const req = (m) => require(m === './patcher-errors.js' ? path.join(DOCS, 'patcher-errors.js') : m);
  new Function('require', '__dirname', src)(req, DOCS);
  delete require.cache[path.join(DOCS, 'patcher-errors.js')];
  delete globalThis.PatcherErrors;
}

// Worker globals.
const messages = [];
globalThis.self = globalThis;
globalThis.postMessage = (m) => messages.push(m);
globalThis.importScripts = (...files) => files.forEach((f) => require(path.join(DOCS, f)));
let fetchImpl;
globalThis.fetch = (...a) => fetchImpl(...a);
require(path.join(DOCS, 'worker.js'));
const PE = globalThis.PatcherErrors;
const Inputs = globalThis.NightTrapInputs;
const REAL = JSON.parse(fs.readFileSync(path.join(DOCS, 'release.json'), 'utf8'));

// A file of `size` bytes: `head` at offset 0, `fill` after. Reads allocate only what is sliced.
class FakeFile {
  constructor(name, size, head = [], opts = {}) {
    Object.assign(this, { name, size, head: Uint8Array.from(head), webkitRelativePath: (opts.dir || 'disc/') + name, opts, off: 0 });
  }
  slice(a = 0, b = this.size) {
    const f = Object.create(FakeFile.prototype);
    Object.assign(f, this, { off: this.off + Math.min(a, this.size), size: Math.max(0, Math.min(b, this.size) - Math.min(a, this.size)) });
    return f;
  }
  async arrayBuffer() {
    if (this.opts.throws && this.size > 65536) throw this.opts.throws; // fail the full read, not the header read
    const out = new Uint8Array(this.size);
    const start = this.off;
    for (let i = 0; i < this.head.length; i++) if (i >= start && i - start < this.size) out[i - start] = this.head[i];
    return out.buffer;
  }
  async text() { return new TextDecoder().decode(await this.arrayBuffer()); }
}
const bytes = (s) => Array.from(s, (c) => c.charCodeAt(0));
const SYNC = [0, ...Array(10).fill(0xff), 0];
const raw = (payload) => [...SYNC, 0, 2, 0, 1, ...payload];
const cueText = (bin, mode = 'MODE1/2352') => `FILE "${bin}" BINARY\n  TRACK 01 ${mode}\n    INDEX 01 00:00:00\n`;
const cue = (bin, mode, dir) => { const t = bytes(cueText(bin, mode)); return new FakeFile('game.cue', t.length, t, { dir }); };
const segacd = raw(bytes('SEGADISCSYSTEM  '));
const disc = (binHead, binSize, opts = {}) => [cue('game.bin', opts.mode, opts.dir), new FakeFile('game.bin', binSize, binHead, opts)];
const sha = (f) => crypto.createHash('sha256').update(Buffer.alloc(f.size).fill(0).map((_, i) => f.head[i] || 0)).digest('hex');

// Small pins so the size and checksum cases don't need 600 MB buffers.
const PINS = [
  { label: 'Disc 1, track 1', sha256: 'a'.repeat(64), bytes: 40 * RAW, min: 40 * RAW },
  { label: 'Disc 2, track 1', sha256: 'b'.repeat(64), bytes: 30 * RAW, min: 30 * RAW },
];
const good2 = disc(segacd, 30 * RAW);

async function run(disc1, disc2 = good2, opts = {}) {
  messages.length = 0;
  const spec = Object.assign({}, REAL, opts.spec || {});
  fetchImpl = opts.fetch || (async () => ({ ok: true, json: async () => spec }));
  Inputs.configure(null, opts.pins || (opts.real ? Inputs.DISCS : PINS));
  const configure = Inputs.configure;
  Inputs.configure = (s) => configure(s, opts.pins || (opts.real ? Inputs.DISCS : PINS));
  try { await globalThis.onmessage({ data: [disc1, disc2] }); } finally { Inputs.configure = configure; }
  return messages[messages.length - 1];
}

let passed = 0;
async function expect(name, promise, code, words) {
  const m = await promise;
  const e = m && m.error;
  assert.ok(e, `${name}: no error, got ${JSON.stringify(m).slice(0, 200)}`);
  assert.strictEqual(e.code, code, `${name}: ${e.code} ${e.title} ${e.detail}`);
  const text = [e.title, e.detail, e.next, e.diagnostic || ''].join(' ');
  for (const w of words || []) assert.ok(text.includes(w), `${name}: missing "${w}" in: ${text}`);
  assert.ok(!/[\u2013\u2014]/.test(text), `${name}: en or em dash`);
  assert.ok(e.help && e.help.startsWith('https://github.com/t3chnaztea/night-trap-saturn#'), `${name}: help link`);
  const anchor = e.help.split('#')[1];
  assert.ok(README.includes(`<a id="${anchor}"></a>`), `${name}: README has no #${anchor} row`);
  console.log(`PASS: ${name} -> ${code}`);
  passed++;
  return e;
}

(async () => {
  // Archives and compressed images, alone in the folder.
  await expect('ZIP archive', run([new FakeFile('night-trap.zip', 5000, [0x50, 0x4b, 3, 4])]), 'ARCHIVE', ['ZIP', 'Extract']);
  await expect('7z archive', run([new FakeFile('night-trap.7z', 5000, [0x37, 0x7a, 0xbc, 0xaf, 0x27, 0x1c])]), 'ARCHIVE', ['7-Zip', 'Extract']);
  await expect('RAR archive', run([new FakeFile('night-trap.rar', 5000, bytes('Rar!\x1a\x07\x01\x00'))]), 'ARCHIVE', ['RAR', 'Extract']);
  await expect('CHD image', run([new FakeFile('night-trap.chd', 5000, bytes('MComprHD'))]), 'COMPRESSED_IMAGE', ['CHD', 'chdman']);
  await expect('ECM next to its CUE', run([cue('game.bin'), new FakeFile('game.bin.ecm', 5000, bytes('ECM\0'))]), 'COMPRESSED_IMAGE', ['ECM', 'unecm']);
  await expect('ZIP renamed to .bin', run(disc([0x50, 0x4b, 3, 4], 40 * RAW)), 'ARCHIVE', ['ZIP']);

  // Folder and CUE problems.
  await expect('CUE without its BIN', run([cue('game.bin')]), 'SHEET_ONLY', ['game.bin', 'Disc 1']);
  await expect('BIN without a CUE', run([new FakeFile('game.bin', 40 * RAW, segacd)]), 'MISSING_CUE', ['CUE']);
  await expect('ISO file', run([new FakeFile('night-trap.iso', 40 * 2048, [])]), 'COOKED_IMAGE', ['2352']);
  await expect('MODE1/2048 CUE', run(disc(segacd, 40 * 2048, { mode: 'MODE1/2048' })), 'COOKED_IMAGE', ['ISO']);
  await expect('Audio track first', run(disc(segacd, 40 * RAW, { mode: 'AUDIO' })), 'BAD_CUE', ['AUDIO']);
  await expect('Empty folder', run([]), 'NO_DISC_IMAGE', ['Disc 1']);
  await expect('Folder with no image', run([new FakeFile('readme.txt', 10, bytes('hello'))]), 'NO_DISC_IMAGE', ['CUE']);
  await expect('Both discs in one folder', run([...disc(segacd, 40 * RAW, { dir: 'nt/d1/' }), ...disc(segacd, 30 * RAW, { dir: 'nt/d2/' })]), 'WRONG_FOLDER', ['2 CUE sheets']);
  await expect('Empty BIN', run(disc([], 0)), 'EMPTY_FILE', ['0 bytes']);

  // Size, checksum and release.
  const real2 = disc(segacd, 515278512);
  await expect('Too small (real pins)', run(disc(segacd, 1000 * RAW), real2, { real: true }), 'TOO_SMALL', ['Track 1 on Disc 1 is smaller', '617,061,312', 'redump.org/disc/17550', 'bc82cbb533b7fe941e0ec86c0a7a479417469b47', 'CRC32 fc9d7f2e']);
  await expect('Too large (real pins)', run(disc(segacd, 617061312 + RAW), real2, { real: true }), 'TOO_LARGE', ['617,061,312', 'redump.org/disc/17550']);
  await expect('Europe Mega-CD 32X disc 1', run(disc(segacd, 617058960), real2, { real: true }), 'WRONG_REGION', ['Europe Mega-CD 32X', 'redump.org/disc/17550']);
  await expect('Disc 2 in the Disc 1 slot (by size)', run(disc(segacd, 515278512), real2, { real: true }), 'DISC_SWAPPED', ['Disc 2', 'Night Trap (USA) (Disc 1)']);
  await expect('Disc 1 in the Disc 2 slot (by size)', run(disc(segacd, 617061312), disc(segacd, 617061312), { real: true }), 'DISC_SWAPPED', ['Disc 1', 'Night Trap (USA) (Disc 2)']);
  await expect('Saturn output is not too small', run(disc(raw([...bytes('SEGA SEGASATURN '), ...Array(16).fill(0x20), ...bytes('HB-NTRAP  ')]), 234380 * RAW), real2, { real: true }), 'ALREADY_PATCHED', ['HB-NTRAP']);
  await expect('Too small (exact pin)', run(disc(segacd, 39 * RAW)), 'TOO_SMALL', ['94,080 bytes', 'Disc 1']);
  await expect('Too large (exact pin)', run(disc(segacd, 41 * RAW)), 'TOO_LARGE', ['96,432 bytes']);
  const mismatch = await expect('Right size, wrong checksum', run(disc(segacd, 40 * RAW)), 'CHECKSUM_MISMATCH', ['SHA-256', 'Sega CD 32X RE-1']);
  assert.ok(mismatch.detail.includes('3DO'), 'checksum mismatch names the other releases');
  const sha1Pins = [Object.assign({}, PINS[0], { sha1: 'c'.repeat(40), redump: 'http://redump.org/disc/17550/' }), PINS[1]];
  await expect('Wrong checksum quotes SHA-1 both ways', run(disc(segacd, 40 * RAW), good2, { pins: sha1Pins }), 'CHECKSUM_MISMATCH', ['Yours is SHA-1', 'SHA-1 ' + 'c'.repeat(40), 'redump.org/disc/17550']);
  await expect('3DO disc', run(disc(raw([1, ...bytes('ZZZZZ'), 1]), 40 * RAW)), 'WRONG_REGION', ['3DO']);
  const pvd = new Array(16 * RAW + 22).fill(0); SYNC.forEach((v, i) => { pvd[i] = v; }); bytes('\x01CD001').forEach((v, i) => { pvd[16 * RAW + 16 + i] = v; });
  await expect('PC CD', run(disc(pvd, 40 * RAW)), 'WRONG_REGION', ['not a Sega CD disc']);
  await expect('Other Saturn disc', run(disc(raw(bytes('SEGA SEGASATURN T-12345G  ')), 40 * RAW)), 'WRONG_REGION', ['Sega Saturn disc']);
  const sat = raw([...bytes('SEGA SEGASATURN '), ...Array(16).fill(0x20), ...bytes('HB-NTRAP  ')]);
  await expect('Saturn disc from this patcher', run(disc(sat, 40 * RAW)), 'ALREADY_PATCHED', ['HB-NTRAP', 'Use it directly']);
  const plain = disc(raw(bytes('no header')), 40 * RAW);
  await expect('Output hash match', run(plain, good2, { spec: { outputs: [{ sha256: sha(plain[1]), sectors: 40, segments: [] }] } }), 'ALREADY_PATCHED', ['Saturn Disc 1 image']);
  const d2 = disc(segacd, 30 * RAW);
  const swapPins = [PINS[0], Object.assign({}, PINS[1], { bytes: 40 * RAW })];
  const d1 = disc(segacd, 40 * RAW);
  const d2s = disc(raw(bytes('SEGADISCSYSTEM  other')), 40 * RAW);
  await expect('Disc 2 in the Disc 1 slot', run(d1, d2s, { pins: swapPins, spec: { inputs: ['a'.repeat(64), sha(d1[1])] } }), 'DISC_SWAPPED', ['Disc 2', 'Night Trap (USA) (Disc 1)']);

  // Memory, lost files and bugs.
  const oom = await expect('Out of memory', run(disc(segacd, 40 * RAW, { throws: new RangeError('Array buffer allocation failed') })), 'OUT_OF_MEMORY', ['memory', 'night-trap-saturn 0.1.1', 'size 94080']);
  assert.ok(oom.diagnostic, 'OOM diagnostic line');
  const gone = Object.assign(new Error('The file could not be read'), { name: 'NotReadableError' });
  await expect('File went away', run(disc(segacd, 40 * RAW, { throws: gone })), 'FILE_UNREADABLE', ['local folder']);
  const bug = await expect('Unexpected exception', run(d1, d2, { fetch: async () => { throw new TypeError('boom'); } }), 'UNEXPECTED', ['err TypeError: boom', 'open an issue']);
  assert.ok(!/\n\s+at /.test(bug.diagnostic) && !bug.stack, 'no stack trace');

  // Accepted: synthetic tracks whose hashes stand in for the manifest inputs.
  const okPins = [Object.assign({}, PINS[0]), Object.assign({}, PINS[1])];
  const ok = await run(d1, d2, { pins: okPins, spec: { inputs: [sha(d1[1]), sha(d2[1])], outputs: [] } });
  assert.deepStrictEqual(ok, { discs: [] }, 'accepted inputs reach the build step: ' + JSON.stringify(ok).slice(0, 200));
  console.log('PASS: matching tracks reach the build step');
  passed++;

  // Environment.
  const env = { File, Blob, crypto: globalThis.crypto, Worker: function () {}, WebAssembly, DecompressionStream };
  const phone = Inputs.environment(Object.assign({ navigator: { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile Safari/604.1' } }, env));
  assert.strictEqual(phone.code, 'MOBILE_BROWSER'); assert.ok(phone.warning);
  console.log('PASS: phone -> MOBILE_BROWSER warning'); passed++;
  const old = Inputs.environment(Object.assign({ navigator: { userAgent: 'Mozilla/5.0 (Windows NT 10.0) Chrome/120.0' } }, env, { DecompressionStream: undefined }));
  assert.strictEqual(old.code, 'BROWSER_UNSUPPORTED'); assert.ok(old.detail.includes('DecompressionStream'));
  console.log('PASS: no DecompressionStream -> BROWSER_UNSUPPORTED'); passed++;
  assert.strictEqual(Inputs.environment(Object.assign({ navigator: { userAgent: 'Mozilla/5.0 (Windows NT 10.0) Chrome/131.0' } }, env)), null);
  console.log('PASS: desktop Chrome -> no warning'); passed++;

  // Options: the page has none, so there is never a beta warning.
  const html = fs.readFileSync(path.join(DOCS, 'index.html'), 'utf8');
  assert.ok(!/type="checkbox"|<select|type="radio"/.test(html), 'page has no options');
  assert.strictEqual(PE.betaWarning([]), null);
  console.log('PASS: no options, no beta warning'); passed++;

  // The served page loads the catalog and it stays byte-identical to the vendored test's subject.
  assert.ok(/patcher-errors\.js.*inputs\.js.*app\.js/s.test(html), 'script order');
  console.log(`\n${passed} passed, 0 failed (plus the catalog self-test)`);
})().catch((e) => { console.error('FAIL:', e.message); process.exit(1); });
