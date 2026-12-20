/* patcher-errors.js: shared bad-input catalog for the t3chnaztea browser patchers.
 * Canonical copy: tech-nasty docs/retro/patcher-errors/. Each repo vendors its own copy;
 * keep CATALOG_VERSION in sync when you change the wording or checks.
 * Works as a classic <script>, in a worker (importScripts), as an ES-module side-effect
 * import (sets globalThis.PatcherErrors), and in Node via require(). No DOM needed for checks.
 */
(function (root) {
  'use strict';
  const CATALOG_VERSION = '1.1.0';

  let cfg = {
    project: 'patcher',          // short name used in the diagnostic line
    version: '0.0.0',            // patcher version
    repo: '',                    // 't3chnaztea/<repo>' for the issue link
    troubleshootingUrl: '',      // README URL; any #anchor is dropped, each error adds its own
    release: 'the supported release', // e.g. 'Snatcher (Japan) for Sega Saturn'
    redump: null,                // only when verified: {url, title}
    accepted: [],                // [{label, bytes, sha256?, sha1?, md5?, crc32?}] clean inputs the patcher takes
    patched: [],                 // [{label, bytes?, sha256?, sha1?}] this project's own outputs
    known: [],                   // [{label, region?, bytes?, sha256?, sha1?, headerId?}] other regions or revisions
    headerIds: [],               // header/product IDs of the supported release, e.g. ['GGPE02']
    extensions: [],              // accepted file extensions, lowercase without dot, e.g. ['iso'] or ['bin','cue']
    quoteHash: '',               // hash to quote first in messages: 'sha1' | 'md5' | 'sha256' | 'crc32' (default sha1, md5, sha256)
  };

  function configure(next) { cfg = Object.assign({}, cfg, next || {}); return cfg; }

  // ---------- format sniffing ----------
  const ascii = (b, off, len) => { let s = ''; for (let i = 0; i < len && off + i < b.length; i++) s += String.fromCharCode(b[off + i]); return s; };
  const hasBytes = (b, off, arr) => arr.every((v, i) => b[off + i] === v);
  const u32be = (b, off) => ((b[off] << 24) | (b[off + 1] << 16) | (b[off + 2] << 8) | b[off + 3]) >>> 0;
  const RAW_SYNC = [0x00, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x00];

  // Formats people feed the patchers by mistake. kind: archive | compressed-image | image | sheet | other.
  const FORMATS = {
    zip: { label: 'ZIP archive', kind: 'archive' },
    '7z': { label: '7-Zip archive', kind: 'archive' },
    rar: { label: 'RAR archive', kind: 'archive' },
    gzip: { label: 'gzip archive', kind: 'archive' },
    xz: { label: 'xz archive', kind: 'archive' },
    bzip2: { label: 'bzip2 archive', kind: 'archive' },
    zstd: { label: 'Zstandard archive', kind: 'archive' },
    chd: { label: 'CHD (MAME compressed disc)', kind: 'compressed-image' },
    rvz: { label: 'RVZ (Dolphin compressed image)', kind: 'compressed-image' },
    wia: { label: 'WIA (Dolphin compressed image)', kind: 'compressed-image' },
    gcz: { label: 'GCZ (Dolphin compressed image)', kind: 'compressed-image' },
    wbfs: { label: 'WBFS (Wii backup format)', kind: 'compressed-image' },
    ciso: { label: 'CISO (compact ISO)', kind: 'compressed-image' },
    nkit: { label: 'NKit image (trimmed)', kind: 'compressed-image' },
    ecm: { label: 'ECM-encoded image', kind: 'compressed-image' },
    pbp: { label: 'PBP (PSP eboot)', kind: 'compressed-image' },
    cue: { label: 'CUE sheet', kind: 'sheet' },
    ccd: { label: 'CloneCD control file', kind: 'sheet' },
    mds: { label: 'MDS descriptor', kind: 'sheet' },
    gdi: { label: 'GDI sheet', kind: 'sheet' },
    gamecube: { label: 'GameCube disc image', kind: 'image' },
    wii: { label: 'Wii disc image', kind: 'image' },
    saturn: { label: 'Sega Saturn disc image', kind: 'image' },
    segacd: { label: 'Sega CD disc image', kind: 'image' },
    'iso9660-raw': { label: 'raw CD image (2352-byte sectors)', kind: 'image' },
    iso9660: { label: 'ISO (2048-byte sectors)', kind: 'image' },
    'raw-cd': { label: 'raw CD track (2352-byte sectors)', kind: 'image' },
    pdf: { label: 'PDF document', kind: 'other' },
    html: { label: 'web page', kind: 'other' },
    empty: { label: 'empty file', kind: 'other' },
    unknown: { label: 'unrecognized file', kind: 'other' },
  };
  const EXT_FORMAT = { zip: 'zip', '7z': '7z', rar: 'rar', gz: 'gzip', xz: 'xz', bz2: 'bzip2', zst: 'zstd', chd: 'chd', rvz: 'rvz', wia: 'wia', gcz: 'gcz', wbfs: 'wbfs', ciso: 'ciso', cso: 'ciso', ecm: 'ecm', pbp: 'pbp', cue: 'cue', ccd: 'ccd', mds: 'mds', mdf: 'raw-cd', gdi: 'gdi', img: 'raw-cd' };

  function ext(name) { const m = /\.([a-z0-9]+)$/i.exec(name || ''); return m ? m[1].toLowerCase() : ''; }

  // head: Uint8Array of the first bytes (64 KiB is plenty; 0x9400+ covers raw ISO9660 PVD).
  function sniff(head, name) {
    const b = head || new Uint8Array(0);
    const e = ext(name);
    let id = 'unknown';
    if (b.length === 0) id = 'empty';
    else if (hasBytes(b, 0, [0x50, 0x4b]) && (b[2] === 3 || b[2] === 5 || b[2] === 7)) id = 'zip';
    else if (hasBytes(b, 0, [0x37, 0x7a, 0xbc, 0xaf, 0x27, 0x1c])) id = '7z';
    else if (ascii(b, 0, 6) === 'Rar!\x1a\x07') id = 'rar';
    else if (hasBytes(b, 0, [0x1f, 0x8b])) id = 'gzip';
    else if (hasBytes(b, 0, [0xfd, 0x37, 0x7a, 0x58, 0x5a, 0x00])) id = 'xz';
    else if (ascii(b, 0, 3) === 'BZh') id = 'bzip2';
    else if (hasBytes(b, 0, [0x28, 0xb5, 0x2f, 0xfd])) id = 'zstd';
    else if (ascii(b, 0, 8) === 'MComprHD') id = 'chd';
    else if (ascii(b, 0, 3) === 'RVZ' && b[3] === 1) id = 'rvz';
    else if (ascii(b, 0, 3) === 'WIA' && b[3] === 1) id = 'wia';
    else if (hasBytes(b, 0, [0x01, 0xc0, 0x0b, 0xb1])) id = 'gcz';
    else if (ascii(b, 0, 4) === 'WBFS') id = 'wbfs';
    else if (ascii(b, 0, 4) === 'CISO') id = 'ciso';
    else if (ascii(b, 0, 4) === 'ECM\0') id = 'ecm';
    else if (ascii(b, 0, 4) === '\0PBP') id = 'pbp';
    else if (ascii(b, 0, 4) === '%PDF') id = 'pdf';
    else if (/^\s*<(!doctype|html)/i.test(ascii(b, 0, 64))) id = 'html';
    else if (ascii(b, 0, 9) === '[CloneCD]') id = 'ccd';
    else if (ascii(b, 0, 16) === 'MEDIA DESCRIPTOR') id = 'mds';
    else if (b.length > 0x20 && u32be(b, 0x1c) === 0xc2339f3d) id = ascii(b, 0x200, 4) === 'NKIT' ? 'nkit' : 'gamecube';
    else if (b.length > 0x20 && u32be(b, 0x18) === 0x5d1c9ea3) id = 'wii';
    else if (ascii(b, 0, 15) === 'SEGA SEGASATURN' || (hasBytes(b, 0, RAW_SYNC) && ascii(b, 16, 15) === 'SEGA SEGASATURN')) id = 'saturn';
    else if (ascii(b, 0, 14) === 'SEGADISCSYSTEM' || (hasBytes(b, 0, RAW_SYNC) && ascii(b, 16, 14) === 'SEGADISCSYSTEM')) id = 'segacd';
    else if (hasBytes(b, 0, RAW_SYNC)) id = ascii(b, 37649, 5) === 'CD001' ? 'iso9660-raw' : 'raw-cd';
    else if (ascii(b, 0x8001, 5) === 'CD001') id = 'iso9660';
    else if (/^\s*(REM|FILE|TRACK|CATALOG|PERFORMER|TITLE)\b/i.test(ascii(b, 0, 64))) id = e === 'gdi' ? 'gdi' : 'cue';
    else if (EXT_FORMAT[e]) id = EXT_FORMAT[e];
    const f = FORMATS[id];
    return { id, label: f.label, kind: f.kind, ext: e };
  }

  // Header product ID where the format has one (GameCube ID6, Saturn/Sega CD product + area).
  function headerId(head) {
    const b = head || new Uint8Array(0);
    if (b.length > 0x20 && u32be(b, 0x1c) === 0xc2339f3d) return ascii(b, 0, 6);
    const base = hasBytes(b, 0, RAW_SYNC) ? 16 : 0;
    const sys = ascii(b, base, 16);
    const clean = (x) => x.replace(/[\0\s]+/g, ' ').trim();
    if (sys.startsWith('SEGA SEGASATURN')) {
      const product = clean(ascii(b, base + 0x20, 10));
      const area = clean(ascii(b, base + 0x40, 10));
      return area ? product + ' ' + area : product;
    }
    if (sys.startsWith('SEGADISCSYSTEM')) {
      // Sega CD: Mega Drive style header at 0x100. Serial at 0x180 (14 chars), region letters at 0x1F0.
      const serial = clean(ascii(b, base + 0x180, 14));
      const region = clean(ascii(b, base + 0x1f0, 3));
      return region ? serial + ' ' + region : serial;
    }
    return '';
  }

  // ---------- message helpers ----------
  const fmtBytes = (n) => Number(n).toLocaleString('en-US') + ' bytes';
  const short = (h) => (h && h.length > 16 ? h.slice(0, 8) + '…' + h.slice(-8) : h || '');
  const HASH_NAMES = { sha1: 'SHA-1', md5: 'MD5', sha256: 'SHA-256' };
  function pin(a) {
    if (!a) return '';
    const parts = [];
    if (a.bytes) parts.push(fmtBytes(a.bytes));
    const order = [cfg.quoteHash, 'sha1', 'md5', 'sha256'].filter((k) => HASH_NAMES[k]);
    const k = order.find((x) => a[x]);
    if (k) parts.push(HASH_NAMES[k] + ' ' + a[k]);
    if (a.crc32) parts.push('CRC32 ' + a.crc32);
    if (!parts.length) return '';
    return (a.label ? a.label + ': ' : '') + parts.join(', ');
  }
  function needs() {
    const list = cfg.accepted.map(pin).filter(Boolean).join('; ');
    if (cfg.redump) return `It needs a dump that matches the Redump entry for ${cfg.release} (${cfg.redump.url})${list ? ': ' + list : ''}.`;
    return `It needs your own clean dump of ${cfg.release}${list ? ': ' + list : ''}.`;
  }
  const own = 'Use your own clean dump.';

  const article = (label) => (/^(a|e|i|o|u|ecm|rvz|nkit|mds|xz|7)/i.test(label) && !/^(uni|use)/i.test(label) ? 'an ' : 'a ') + label;
  function err(code, title, detail, next, extra) {
    const base = (cfg.troubleshootingUrl || '').split('#')[0];
    return Object.assign({ code, title, detail, next, help: base ? base + '#' + code.toLowerCase().replace(/_/g, '-') : '' }, extra || {});
  }

  const FIX = {
    archive: (f) => `Extract it first (7-Zip, The Unarchiver or your OS), then pick the ${cfg.extensions.length ? cfg.extensions.map((x) => '.' + x).join(' and ') : 'disc image'} inside.`,
    chd: () => 'Convert it back with MAME\'s chdman: `chdman extractcd -i game.chd -o game.cue -ob game.bin`. Then pick the BIN and CUE.',
    rvz: () => 'Convert it in Dolphin: right-click the game, Convert File, format ISO, no scrubbing.',
    wia: () => 'Convert it in Dolphin: right-click the game, Convert File, format ISO, no scrubbing.',
    gcz: () => 'Convert it in Dolphin: right-click the game, Convert File, format ISO, no scrubbing.',
    wbfs: () => 'WBFS drops data. Re-dump the disc as a full ISO.',
    ciso: () => 'Expand it back to a full ISO with the tool that made it, then try again.',
    nkit: () => 'NKit images are trimmed. Restore it with NKit\'s ConvertToISO, then check it against the checksums below.',
    ecm: () => 'Decode it with unecm first. That gives you the original BIN.',
    pbp: () => 'PBP is a PSP format. This patcher needs the original disc image.',
    sheet: () => 'That\'s only the sheet. Pick it together with every BIN file it lists.',
    other: () => own,
  };

  // ---------- the checks ----------
  // input: {name, size, head (Uint8Array), sha256?, sha1?, md5?, headerId?, label?, sheetAlone?}
  // label: what the size refers to ('Track 01', 'Disc 2'); sheetAlone: true when only a CUE/sheet was picked.
  // Returns null when the input is accepted, else an error object {code,title,detail,next,help}.
  // Repos call check() twice when hashing is slow: once before hashing (format and size only),
  // once after with the hash filled in.
  function check(input) {
    const i = input || {};
    const s = sniff(i.head || new Uint8Array(1), i.name); // no head bytes: judge by extension only
    const what = i.label ? i.label : 'This file';
    const hid = i.headerId != null ? i.headerId : headerId(i.head);
    const sizes = cfg.accepted.map((a) => a.bytes).filter(Boolean);
    const want = sizes.length ? Math.max.apply(null, sizes) : 0;
    const match = (a, k) => a[k] && i[k] && a[k].toLowerCase() === i[k].toLowerCase();
    const hashHit = (list) => list.find((a) => match(a, 'sha256') || match(a, 'sha1') || match(a, 'md5'));

    if (i.size === 0 || (i.head && s.id === 'empty')) return err('EMPTY_FILE', 'That file is empty.', 'It has 0 bytes. The copy or download didn\'t finish.', own, { detected: s });
    if (s.kind === 'archive') return err('ARCHIVE', `That's ${article(s.label)}, not a disc image.`, 'The patcher can\'t open archives.', FIX.archive(s), { detected: s });
    if (s.kind === 'compressed-image') {
      const fix = FIX[s.id] || FIX.other;
      return err(s.id === 'nkit' ? 'TRIMMED_IMAGE' : 'COMPRESSED_IMAGE', `That's ${article(s.label)}.`, 'Compressed and trimmed images don\'t have the exact bytes the patch expects. ' + needs(), fix(s), { detected: s });
    }
    if (s.kind === 'other' && (s.id === 'pdf' || s.id === 'html')) return err('WRONG_FILE', `That's ${article(s.label)}, not a disc image.`, 'It looks like a saved page or document, not the game.', own, { detected: s });

    // Already patched: our own output, by hash.
    const out = hashHit(cfg.patched) || (hid && cfg.patched.find((p) => p.headerId && p.headerId === hid));
    if (out) return err('ALREADY_PATCHED', 'This is already patched.', `It matches this project's ${out.label || 'patched output'}.`, 'Use it directly. To change options, run the patcher on your clean original instead.', { detected: s });

    // Accepted.
    if (hashHit(cfg.accepted)) return null;

    // Known other region or revision, by hash or header ID.
    const other = hashHit(cfg.known) || (hid && cfg.known.find((k) => k.headerId && k.headerId === hid));
    if (other) return err('WRONG_REGION', `This is ${other.label}.`, `The patcher only works with ${cfg.release}. ` + needs(), own, { detected: s, headerId: hid });
    if (hid && cfg.headerIds.length && !cfg.headerIds.includes(hid)) return err('WRONG_GAME', `This disc's header says ${hid}.`, `That isn't ${cfg.release} (${cfg.headerIds.join(' or ')}). ` + needs(), own, { detected: s, headerId: hid });

    if (i.sheetAlone || (s.kind === 'sheet' && cfg.extensions.length && !cfg.extensions.includes(s.ext))) return err('SHEET_ONLY', `That's ${article(s.label)}.`, needs(), FIX.sheet(), { detected: s });

    if (want && i.size != null && !sizes.includes(i.size)) {
      if (i.size < want) return err('TOO_SMALL', `${what} is smaller than the clean dump.`, `It's ${fmtBytes(i.size)}. The clean dump is ${fmtBytes(want)}. It's trimmed, compressed, a single track or an incomplete copy. ` + needs(), own, { detected: s });
      return err('TOO_LARGE', `${what} is bigger than the clean dump.`, `It's ${fmtBytes(i.size)}. The clean dump is ${fmtBytes(want)}. It's a different format, a different release or a file with extra data. ` + needs(), own, { detected: s });
    }

    // Right size (or size unknown) and the hash is in but matches nothing.
    if (i.sha256 || i.sha1 || i.md5) {
      const got = i.sha1 ? 'SHA-1 ' + i.sha1 : i.md5 ? 'MD5 ' + i.md5 : 'SHA-256 ' + i.sha256;
      return err('CHECKSUM_MISMATCH', 'Right size, wrong checksum.', `Yours is ${got}. That usually means a bad dump, a file someone already modified (a translation, a trainer or another patch), or a different revision. ` + needs(), 'Re-dump the disc or check your copy against those checksums.', { detected: s });
    }
    return null; // format and size look right; the caller hashes next.
  }

  // ---------- environment and unexpected errors ----------
  // extra: [['DecompressionStream', 'gzip streams'], ...] for APIs a repo also needs.
  function browserCheck(env, extra) {
    const g = env || root;
    const nav = g.navigator || {};
    const ua = nav.userAgent || '';
    const missing = [];
    if (!g.File || !g.Blob) missing.push('file reading');
    if (!g.crypto || !g.crypto.subtle) missing.push('Web Crypto (needs https)');
    if (typeof g.Worker === 'undefined') missing.push('Web Workers');
    if (typeof g.WebAssembly === 'undefined') missing.push('WebAssembly');
    (extra || []).forEach(([name, label]) => { if (typeof g[name] === 'undefined') missing.push(label || name); });
    const mobile = (nav.userAgentData && nav.userAgentData.mobile) || /Android|iPhone|iPad|iPod|Mobile/i.test(ua) || (/Macintosh/.test(ua) && nav.maxTouchPoints > 1);
    if (missing.length) return err('BROWSER_UNSUPPORTED', 'This browser can\'t run the patcher.', 'Missing: ' + missing.join(', ') + '.', 'Use desktop Chrome or Firefox.');
    if (mobile) return err('MOBILE_BROWSER', 'Phones and tablets usually run out of memory here.', 'Disc images are hundreds of megabytes and mobile browsers cap memory per tab.', 'Use desktop Chrome or Firefox.', { warning: true });
    return null;
  }

  function isOutOfMemory(e) {
    const m = String((e && (e.message || e)) || '');
    return (e && e.name === 'QuotaExceededError') || /out of memory|allocation failed|array buffer allocation|invalid array length|cannot allocate|memory access out of bounds|could not allocate memory|Maximum call stack/i.test(m);
  }

  // Turn any thrown value into a catalog error. Errors already from the catalog pass through.
  function fromException(e, ctx) {
    if (e && e.code && e.title && e.next) return e;
    if (isOutOfMemory(e)) return err('OUT_OF_MEMORY', 'The browser ran out of memory.', 'The disc image didn\'t fit in this tab\'s memory.', 'Close other tabs and try again in desktop Chrome or Firefox. On a phone, switch to a computer.', { diagnostic: diagnosticLine(ctx, e) });
    if (e && e.name === 'NotReadableError') return err('FILE_UNREADABLE', 'The browser lost access to the file.', 'The file moved, changed or sits on a drive that went to sleep while the patcher read it.', 'Copy it to a local folder, reload the page and pick it again.', { diagnostic: diagnosticLine(ctx, e) });
    return err('UNEXPECTED', 'Something went wrong in the patcher.', 'That\'s a bug on my end, not your file.', 'Copy the line below and open an issue with it. Reload the page to try again.', { diagnostic: diagnosticLine(ctx, e) });
  }

  function browserName(ua) {
    ua = ua || ((root.navigator && root.navigator.userAgent) || 'node');
    const m = /(Firefox|Edg|OPR|Chrome|Version)\/([\d.]+)/.exec(ua);
    if (!m) return ua.slice(0, 40);
    const name = { Edg: 'Edge', OPR: 'Opera', Version: /Safari/.test(ua) ? 'Safari' : 'Browser' }[m[1]] || m[1];
    const os = /Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iOS' : /Windows/.test(ua) ? 'Windows' : /Mac/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : '';
    return name + ' ' + m[2].split('.')[0] + (os ? ' ' + os : '');
  }

  // One copyable line: project, version, browser, size, hash ends, error. No file names, no paths.
  function diagnosticLine(ctx, e) {
    const c = ctx || {};
    const h = c.sha256 || c.sha1 || c.md5 || '';
    const parts = [cfg.project + ' ' + cfg.version, 'catalog ' + CATALOG_VERSION, browserName(c.userAgent)];
    if (c.size != null) parts.push('size ' + c.size);
    if (h) parts.push('hash ' + h.slice(0, 8) + '..' + h.slice(-8));
    if (c.code) parts.push('code ' + c.code);
    if (e) parts.push('err ' + String(e.name || 'Error') + ': ' + String(e.message || e).replace(/\s+/g, ' ').slice(0, 120));
    return parts.join(' | ');
  }

  function issueUrl(line, title) {
    if (!cfg.repo) return '';
    const body = 'What I did:\n\n\nDiagnostic line from the patcher:\n```\n' + (line || '') + '\n```\n';
    return 'https://github.com/' + cfg.repo + '/issues/new?title=' + encodeURIComponent(title || 'Patcher error') + '&body=' + encodeURIComponent(body);
  }

  // ---------- optional DOM rendering (textContent only, never innerHTML) ----------
  function render(e, container, ctx) {
    if (!container || !container.ownerDocument) return e;
    const doc = container.ownerDocument;
    const el = (tag, text, cls) => { const n = doc.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; };
    container.replaceChildren();
    container.hidden = false;
    container.setAttribute('role', 'alert');
    container.classList.add('patcher-error');
    container.classList.toggle('patcher-warning', !!e.warning);
    container.append(el('strong', e.title), el('p', e.detail), el('p', e.next));
    if (e.help) { const a = el('a', 'Error list and fixes'); a.href = e.help; a.target = '_blank'; a.rel = 'noopener'; const p = el('p'); p.append(a); container.append(p); }
    const line = e.diagnostic || ((e.code === 'UNEXPECTED' || e.code === 'OUT_OF_MEMORY') ? diagnosticLine(Object.assign({ code: e.code }, ctx)) : '');
    if (line) {
      const pre = el('code', line, 'patcher-diagnostic');
      const copy = el('button', 'Copy');
      copy.type = 'button';
      copy.addEventListener('click', () => { if (root.navigator && root.navigator.clipboard) root.navigator.clipboard.writeText(line).then(() => { copy.textContent = 'Copied'; }, () => {}); });
      const row = el('p'); row.append(pre, ' ', copy);
      container.append(row);
      const url = issueUrl(line, e.title);
      if (url) { const a = el('a', 'Open an issue with this line'); a.href = url; a.target = '_blank'; a.rel = 'noopener'; const p = el('p'); p.append(a); container.append(p); }
    }
    return e;
  }

  // Catch anything that escapes the page's own try/catch so the page never sits stuck.
  // onError(errorObject) lets the page re-enable its buttons.
  function install(container, onError, ctxFn) {
    if (!root.addEventListener) return;
    const handle = (raw) => { const e = fromException(raw, ctxFn ? ctxFn() : {}); render(e, container, ctxFn ? ctxFn() : {}); if (onError) onError(e); };
    root.addEventListener('error', (ev) => handle(ev.error || ev.message));
    root.addEventListener('unhandledrejection', (ev) => handle(ev.reason));
  }

  // Patch-time warning for beta or emulator-only options. names: labels of the ticked beta options.
  // next: optional replacement for the advice line, for patchers whose tested default isn't "all off".
  function betaWarning(names, tested, next) {
    if (!names || !names.length) return null;
    return err('BETA_OPTIONS', 'Beta options are on.', `${names.join(', ')} ${names.length === 1 ? 'is' : 'are'} only tested in ${tested || 'an emulator'}, not on real hardware.`, next || 'For a real console, untick them and use the defaults. Keep them if you\'re testing.', { warning: true });
  }

  const api = { CATALOG_VERSION, FORMATS, configure, sniff, headerId, check, browserCheck, isOutOfMemory, fromException, diagnosticLine, issueUrl, render, install, betaWarning, short, get config() { return cfg; } };
  root.PatcherErrors = api;
  if (typeof module === 'object' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : typeof self !== 'undefined' ? self : this);
