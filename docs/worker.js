'use strict';
const RAW = 2352;
const crc = new Uint32Array(256), forward = new Uint8Array(256), inverse = new Uint8Array(256);
for (let n = 0; n < 256; n++) {
  let value = n;
  for (let i = 0; i < 8; i++) value = (value >>> 1) ^ (value & 1 ? 0xd8018001 : 0);
  crc[n] = value;
  forward[n] = (n << 1) ^ (n & 128 ? 0x11d : 0);
  inverse[n ^ forward[n]] = n;
}
function parity(buf, major, minor, step, increment, dest) {
  for (let m = 0; m < major; m++) {
    let i = (m >> 1) * step + (m & 1), a = 0, b = 0;
    for (let j = 0; j < minor; j++) {
      const v = buf[12 + i];
      a = forward[a ^ v]; b ^= v;
      i = (i + increment) % (major * minor);
    }
    const p = inverse[forward[a] ^ b];
    buf[dest + m] = p; buf[dest + major + m] = p ^ b;
  }
}
const masks = new Map();
function mask(index, delta) {
  const key = index * 256 + delta;
  if (masks.has(key)) return masks.get(key);
  const sector = new Uint8Array(RAW);
  sector[index + 12] = delta;
  let value = 0;
  for (let i = 0; i < 2064; i++) value = (value >>> 8) ^ crc[(value ^ sector[i]) & 255];
  new DataView(sector.buffer).setUint32(2064, value, true);
  parity(sector, 86, 24, 2, 86, 2076);
  parity(sector, 52, 43, 86, 88, 2248);
  const words = new Uint32Array(sector.buffer, 2064);
  masks.set(key, words);
  return words;
}
const bcd = n => (Math.floor(n / 10) << 4) | (n % 10);
function relocate(buf, dest) {
  const words = new Uint32Array(buf.buffer, buf.byteOffset, buf.length/4);
  for (let i = 0; i < buf.length; i += RAW, dest++) {
    const n = dest + 150;
    const minute = bcd(Math.floor(n / 4500)), sec = bcd(Math.floor(n / 75) % 60), frame = bcd(n % 75);
    const a = mask(0, buf[i+12] ^ minute), b = mask(1, buf[i+13] ^ sec), c = mask(2, buf[i+14] ^ frame);
    buf[i+12] = minute; buf[i+13] = sec; buf[i+14] = frame;
    const pos = (i + 2064) / 4;
    for (let j = 0; j < 72; j++) words[pos+j] ^= a[j] ^ b[j] ^ c[j];
  }
}
async function hash(data) {
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}
function ticks(value) {
  const m = /^(\d+):([0-5]\d):(\d\d)$/.exec(value);
  if (!m || Number(m[3]) >= 75) throw Error('Invalid CUE index.');
  return (Number(m[1]) * 60 + Number(m[2])) * 75 + Number(m[3]);
}
async function input(files, expected, number) {
  const cues = files.filter(f => /\.cue$/i.test(f.name));
  if (cues.length !== 1) throw Error('Select one CUE sheet in the Disc ' + number + ' folder.');
  const tracks = [];
  let current;
  for (const line of (await cues[0].text()).split(/\r?\n/)) {
    let m;
    if ((m = /^\s*FILE\s+(?:"([^"]+)"|(\S+))\s+BINARY\s*$/i.exec(line))) {
      const name = m[1] || m[2];
      const siblings = files.filter(f => f.name === name && f.webkitRelativePath.slice(0,-f.name.length) === cues[0].webkitRelativePath.slice(0,-cues[0].name.length));
      if (siblings.length !== 1) throw Error('Missing track file ' + name);
      current = siblings[0];
    } else if ((m = /^\s*TRACK\s+(\d+)\s+(\S+)\s*$/i.exec(line))) {
      if (!current || Number(m[1]) !== tracks.length + 1) throw Error('Invalid CUE track order.');
      tracks.push({file:current, mode:m[2].toUpperCase(), indexes:{}});
    } else if ((m = /^\s*INDEX\s+(\d+)\s+(\S+)\s*$/i.exec(line))) {
      if (!tracks.length) throw Error('Unexpected CUE index.');
      tracks.at(-1).indexes[Number(m[1])] = ticks(m[2]);
    }
  }
  const first = tracks[0], next = tracks[1];
  if (!first || first.mode !== 'MODE1/2352' || !Number.isInteger(first.indexes[1])) throw Error('Expected a MODE1/2352 data track.');
  const start = first.indexes[1] * RAW;
  const end = next && next.file === first.file ? (next.indexes[0] ?? next.indexes[1]) * RAW : first.file.size;
  const data = first.file.slice(start, end);
  if (await hash(await data.arrayBuffer()) !== expected) throw Error('Expected Night Trap (USA) (Disc ' + number + ') (Sega CD 32X) (RE-1).');
  return data;
}
async function build(spec, sources, number) {
  const output = new Uint8Array(spec.sectors * RAW);
  let pos = 0;
  for (const chunk of spec.segments) {
    const size = chunk.sectors * RAW, dest = pos * RAW;
    if (chunk.literal) {
      const compressed = Uint8Array.from(atob(chunk.literal), c => c.charCodeAt(0));
      const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream('deflate'));
      const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
      if (bytes.length !== size) throw Error('Invalid disc metadata length.');
      output.set(bytes, dest);
    } else {
      const offset = chunk.source * RAW;
      const data = await sources[chunk.disc-1].slice(offset, offset+size).arrayBuffer();
      if (data.byteLength !== size) throw Error('Incomplete original clip.');
      output.set(new Uint8Array(data), dest);
      relocate(output.subarray(dest, dest+size), pos);
    }
    pos += chunk.sectors;
    self.postMessage({status:'Building Disc ' + number + ' (' + Math.floor(pos*100/spec.sectors) + '%)'});
  }
  if (pos !== spec.sectors || await hash(output) !== spec.sha256) throw Error('Disc ' + number + ' failed output verification.');
  return new Blob([output]);
}
self.onmessage = async ({data}) => {
  try {
    const response = await fetch('release.json');
    if (!response.ok) throw Error('Cannot read the release manifest.');
    const spec = await response.json();
    if (spec.version !== 1) throw Error('Unsupported patch format.');
    const sources = [];
    for (let i = 0; i < 2; i++) {
      self.postMessage({status:'Checking original Disc ' + (i+1)});
      sources.push(await input(data[i], spec.inputs[i], i+1));
    }
    const discs = [];
    for (const [i, disc] of spec.outputs.entries()) discs.push({bin:await build(disc, sources, i+1), cue:new Blob([spec.cue])});
    self.postMessage({discs});
  } catch (error) { self.postMessage({error:error.message}); }
};
