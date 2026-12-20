/* inputs.js: checks each disc folder before the worker builds anything.
 * Loaded by index.html, by worker.js (importScripts) and by the Node tests (require).
 * Wording comes from patcher-errors.js. This file only adds the folder and CUE cases.
 */
(function (root) {
  'use strict';
  const PE = root.PatcherErrors || (typeof require === 'function' ? require('./patcher-errors.js') : null);
  const RAW = 2352;
  const HEAD = 65536;
  // Catalog links append '#<code>', so this is the README page without an anchor.
  const README = 'https://github.com/t3chnaztea/night-trap-saturn';
  const BASE = {
    project: 'night-trap-saturn',
    version: '0.1.1',
    repo: 't3chnaztea/night-trap-saturn',
    troubleshootingUrl: README,
    redump: null,
    headerIds: [],
    extensions: ['cue', 'bin'],
  };
  // Track 1 of each US Sega CD 32X RE-1 disc. sha256 matches release.json "inputs".
  // bytes and hashes: the Redump Track 01 file, verified 2026-12-20. min: the manifest reads up to here.
  const DISCS = [
    { label: 'Disc 1, track 1', bytes: 617061312, crc32: 'fc9d7f2e', md5: '412940bd49538562edebdadbe0db17e4', sha1: 'bc82cbb533b7fe941e0ec86c0a7a479417469b47',
      sha256: '8021d25083ed8e4f14a996737506fa549905beab1ffabcfcdf91a5bfa339155a', min: 262205 * RAW, redump: 'http://redump.org/disc/17550/' },
    { label: 'Disc 2, track 1', bytes: 515278512, crc32: 'df9ec980', md5: '0d52841be7e1d594157e9d9afb37d2d7', sha1: '1414ef85a01c605eec5d53b4d82f281540b3fc64',
      sha256: '567d4608cd16034ed78b9fe4014d8e2ddb69f934bdb90810acb8332c9f2e1e77', min: 202425 * RAW, redump: 'http://redump.org/disc/17551/' },
  ];
  // Other discs people pick, by header. Keys are the headerId values detect() returns.
  const KNOWN = [
    { label: 'a 3DO disc', headerId: '3DO' },
    { label: 'a Sega Saturn disc', headerId: 'SATURN' },
    { label: 'not a Sega CD disc', headerId: 'NOT-SEGA-CD' },
    // Matched by size in precheck(); the catalog matches known entries by hash or header ID only.
    { label: 'the Europe Mega-CD 32X release', bytes: 617058960, headerId: 'SIZE-617058960' },
  ];
  const OTHER_RELEASES = 'Night Trap also came out on plain Sega CD, 3DO, PC and Mac. Only the two US Sega CD 32X RE-1 discs work.';

  const release = (n) => `Night Trap (USA) (Disc ${n}) (Sega CD 32X) (RE-1)`;
  const help = (code) => README + '#' + code.toLowerCase().replace(/_/g, '-');
  const fail = (code, title, detail, next) => ({ code, title, detail, next, help: help(code) });

  let discs = DISCS.map((d) => Object.assign({}, d));
  let outputs = [];

  // spec: release.json. pins: optional test override of DISCS.
  function configure(spec, pins) {
    if (pins) discs = pins.map((d) => Object.assign({}, d));
    if (spec && spec.inputs) spec.inputs.forEach((h, i) => { if (discs[i]) discs[i].sha256 = h; });
    if (spec && spec.outputs) outputs = spec.outputs.map((o, i) => ({ label: `Saturn Disc ${i + 1} image`, bytes: o.sectors * RAW, sha256: o.sha256 }));
    PE.configure(BASE);
  }

  // Point the catalog at one disc so its messages quote that disc's pins.
  function forDisc(n) {
    const d = discs[n - 1];
    const accepted = d.bytes ? [{ label: d.label, bytes: d.bytes, sha1: d.sha1, md5: d.md5, crc32: d.crc32, sha256: d.sha256 }] : [];
    const redump = d.redump ? { url: d.redump, title: release(n) } : null;
    PE.configure(Object.assign({}, BASE, { release: release(n), redump, accepted, patched: outputs, known: KNOWN }));
    return d;
  }

  async function head(blob) { return new Uint8Array(await blob.slice(0, HEAD).arrayBuffer()); }
  const ascii = (b, off, len) => String.fromCharCode.apply(null, Array.from(b.subarray(off, off + len)));
  const rawSync = (b) => b[0] === 0 && b[11] === 0 && b.subarray(1, 11).every((v) => v === 0xff);

  // Header of the first data sector: Sega CD, Saturn (and whose), 3DO, or another CD.
  function detect(b) {
    const base = rawSync(b) ? 16 : 0;
    const sys = ascii(b, base, 16);
    if (sys.startsWith('SEGADISCSYSTEM')) return { kind: 'segacd' };
    if (sys.startsWith('SEGA SEGASATURN')) return { kind: 'saturn', product: ascii(b, base + 32, 10).trim(), headerId: 'SATURN' };
    if (b[base] === 1 && ascii(b, base + 1, 5) === 'ZZZZZ' && b[base + 6] === 1) return { kind: '3do', headerId: '3DO' };
    const pvd = base ? 16 * RAW + 17 : 16 * 2048 + 1;
    if (ascii(b, pvd, 5) === 'CD001') return { kind: 'other-cd', headerId: 'NOT-SEGA-CD' };
    return { kind: 'unknown' };
  }

  function swap(found, slot) {
    return fail('DISC_SWAPPED', `That's Disc ${found}, in the Disc ${slot} slot.`,
      `The Disc ${slot} slot needs ${release(slot)}.`, 'Pick each disc\'s folder under its own slot.');
  }

  function alreadyPatched(product) {
    return fail('ALREADY_PATCHED', 'This is already patched.', `It's a Night Trap Saturn disc from this patcher (header ${product}).`,
      'Use it directly. To build again, pick the original Sega CD 32X disc folders.');
  }

  // A folder with no usable CUE: name what is there instead.
  async function noCue(files, n) {
    forDisc(n);
    for (const f of files.slice(0, 32)) {
      const e = PE.check({ name: f.name, head: await head(f) });
      if (e && e.code !== 'SHEET_ONLY') return e;
    }
    if (files.some((f) => /\.iso$/i.test(f.name))) return cooked();
    if (files.some((f) => /\.(bin|img)$/i.test(f.name))) {
      return fail('MISSING_CUE', `The Disc ${n} folder has BIN files but no CUE sheet.`,
        'The patcher reads the CUE to find track 1 inside the BIN.', 'Put the CUE that came with your dump in the same folder as its BIN files, then pick the folder again.');
    }
    return fail('NO_DISC_IMAGE', `The Disc ${n} folder has no disc image.`,
      `It needs a CUE sheet and its BIN tracks for ${release(n)}.`, 'Pick the folder that holds that disc\'s CUE and BIN files.');
  }

  function cooked() {
    return fail('COOKED_IMAGE', 'That\'s an ISO or a 2048-byte data track.',
      'The patcher needs raw 2352-byte sectors, the way a BIN/CUE dump stores them. An ISO drops the sector headers and error correction.',
      'Use your own clean BIN/CUE dump of the disc.');
  }

  function parseCue(text, n) {
    const tracks = [];
    let current = null;
    const bad = (why) => fail('BAD_CUE', `The Disc ${n} CUE sheet doesn't read right.`, why, 'Use the CUE that came with your dump, unedited.');
    for (const line of text.split(/\r?\n/)) {
      let m;
      if ((m = /^\s*FILE\s+(?:"([^"]+)"|(\S+))\s+(\S+)\s*$/i.exec(line))) {
        current = { name: m[1] || m[2], type: m[3].toUpperCase() };
      } else if ((m = /^\s*TRACK\s+(\d+)\s+(\S+)\s*$/i.exec(line))) {
        if (!current || Number(m[1]) !== tracks.length + 1) throw bad('The tracks are out of order or come before a FILE line.');
        tracks.push({ file: current, mode: m[2].toUpperCase(), indexes: {} });
      } else if ((m = /^\s*INDEX\s+(\d+)\s+(\S+)\s*$/i.exec(line))) {
        const t = /^(\d+):([0-5]\d):(\d\d)$/.exec(m[2]);
        if (!tracks.length || !t || Number(t[3]) >= 75) throw bad('An INDEX line is broken.');
        tracks[tracks.length - 1].indexes[Number(m[1])] = (Number(t[1]) * 60 + Number(t[2])) * 75 + Number(t[3]);
      }
    }
    if (!tracks.length) throw bad('It lists no tracks.');
    return tracks;
  }

  const dir = (f) => (f.webkitRelativePath || f.name).slice(0, -f.name.length);

  // Everything short of hashing: format, folder layout, CUE, header and size.
  // Returns {data, number} for hash() or throws a catalog-shaped error.
  async function precheck(files, n) {
    const d = forDisc(n);
    files = Array.from(files || []);
    if (!files.length) throw fail('NO_DISC_IMAGE', `The Disc ${n} folder is empty.`, `It needs a CUE sheet and its BIN tracks for ${release(n)}.`, 'Pick the folder that holds that disc\'s CUE and BIN files.');
    const cues = files.filter((f) => /\.cue$/i.test(f.name));
    if (!cues.length) throw await noCue(files, n);
    if (cues.length > 1) {
      throw fail('WRONG_FOLDER', `The Disc ${n} folder has ${cues.length} CUE sheets.`,
        'Each slot takes one disc. A folder that holds both discs, or extra copies, is ambiguous.', 'Give each disc its own folder and pick it under its own slot.');
    }
    const cue = cues[0];
    const tracks = parseCue(await cue.text(), n);
    const first = tracks[0];
    const bin = files.filter((f) => f.name === first.file.name && dir(f) === dir(cue));
    if (bin.length !== 1) {
      for (const f of files.filter((x) => x !== cue).slice(0, 32)) {
        const e = PE.check({ name: f.name, head: await head(f) });
        if (e && (e.code === 'ARCHIVE' || e.code === 'COMPRESSED_IMAGE')) throw e;
      }
      throw fail('SHEET_ONLY', `The CUE sheet lists ${first.file.name}, but that file isn't in the Disc ${n} folder.`,
        'The patcher needs the CUE and every BIN it lists, side by side.', 'Put the BIN files next to the CUE, or rename them back to the names the CUE uses.');
    }
    if (first.mode === 'MODE1/2048') throw cooked();
    if (first.mode !== 'MODE1/2352' || !Number.isInteger(first.indexes[1])) {
      throw fail('BAD_CUE', `Track 1 on Disc ${n} isn't a Mode 1 data track.`, `The CUE says ${first.mode}. ${release(n)} starts with a MODE1/2352 data track.`, 'Use the CUE that came with your dump, unedited.');
    }
    const file = bin[0];
    const next = tracks[1];
    const start = first.indexes[1] * RAW;
    const end = next && next.file.name === first.file.name ? (next.indexes[0] ?? next.indexes[1]) * RAW : file.size;
    const data = file.slice(start, end);
    const size = Math.max(0, end - start);
    const b = await head(data);

    // Format first, then header, then size, so a Saturn disc isn't reported as too small.
    const e = PE.check({ name: file.name, head: b, headerId: '' });
    if (e) throw e;
    const h = detect(b);
    if (h.kind === 'saturn' && h.product === 'HB-NTRAP') throw alreadyPatched(h.product);
    const bySize = KNOWN.find((k) => k.bytes && k.bytes === size && !discs.some((x) => x.bytes === size));
    const hid = h.headerId || (bySize && bySize.headerId);
    if (hid) {
      const w = PE.check({ name: file.name, head: b, headerId: hid });
      if (w) { w.detail += ' ' + OTHER_RELEASES; throw w; }
    }
    const swapped = discs.findIndex((x, i) => i !== n - 1 && x.bytes && x.bytes === size && x.bytes !== d.bytes);
    if (swapped >= 0) throw swap(swapped + 1, n);
    if (d.bytes) {
      const s2 = PE.check({ name: file.name, size, head: b, headerId: '' });
      if (s2) throw s2;
    }
    if (!d.bytes && size < d.min) {
      throw fail('TOO_SMALL', `Track 1 on Disc ${n} is smaller than the clean dump.`,
        `It's ${size.toLocaleString('en-US')} bytes. ${release(n)} track 1 is at least ${d.min.toLocaleString('en-US')} bytes. It's trimmed, a single partial track or an incomplete copy.`, 'Use your own clean dump.');
    }
    return { data, size, head: b, number: n };
  }

  async function digestHex(alg, buf) {
    const bytes = new Uint8Array(await root.crypto.subtle.digest(alg, buf));
    return Array.from(bytes, (x) => x.toString(16).padStart(2, '0')).join('');
  }

  // Hash track 1 and match it. Returns the track Blob or throws.
  async function verify(picked) {
    const n = picked.number;
    const buf = await picked.data.arrayBuffer();
    const digest = await digestHex('SHA-256', buf);
    picked.sha256 = digest;
    const otherIndex = discs.findIndex((x, i) => i !== n - 1 && x.sha256 === digest);
    if (otherIndex >= 0) throw swap(otherIndex + 1, n);
    if (digest === discs[n - 1].sha256) return picked.data;
    forDisc(n);
    // The pins quote SHA-1, so a mismatch quotes the user's SHA-1 too.
    const sha1 = discs[n - 1].sha1 ? await digestHex('SHA-1', buf) : undefined;
    const e = PE.check({ name: 'track1.bin', size: picked.size, head: picked.head, sha256: digest, sha1, headerId: '' });
    if (e) { if (e.code === 'CHECKSUM_MISMATCH') e.detail += ' ' + OTHER_RELEASES; throw e; }
    if (digest !== discs[n - 1].sha256) {
      throw fail('CHECKSUM_MISMATCH', 'Wrong checksum.', `Track 1 on Disc ${n} is SHA-256 ${digest}. ${release(n)} track 1 is SHA-256 ${discs[n - 1].sha256}. That usually means a bad dump, a modified file or a different release. ${OTHER_RELEASES}`,
        'Re-dump the disc or check your copy against that checksum.');
    }
    return picked.data;
  }

  // Load-time environment check: catalog checks plus DecompressionStream, which the worker needs.
  function environment(env) {
    const g = env || root;
    const e = PE.browserCheck(g);
    if (e && !e.warning) return e;
    if (typeof g.DecompressionStream === 'undefined') {
      return fail('BROWSER_UNSUPPORTED', 'This browser can\'t run the patcher.', 'Missing: DecompressionStream.', 'Use desktop Chrome or Firefox.');
    }
    return e;
  }

  const api = { configure, precheck, verify, environment, detect, release, DISCS, RAW };
  root.NightTrapInputs = api;
  if (typeof module === 'object' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : self);
