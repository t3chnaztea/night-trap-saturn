'use strict';
if (typeof importScripts === 'function') importScripts('patcher-errors.js', 'inputs.js');
const PE = self.PatcherErrors, Inputs = self.NightTrapInputs;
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
  const ctx = {};
  try {
    const response = await fetch('release.json');
    if (!response.ok) throw Error('Cannot read the release manifest.');
    const spec = await response.json();
    if (spec.version !== 1) throw Error('Unsupported patch format.');
    Inputs.configure(spec);
    const picked = [];
    for (let i = 0; i < 2; i++) picked.push(await Inputs.precheck(data[i], i+1));
    const sources = [];
    for (const disc of picked) {
      self.postMessage({status:'Checking original Disc ' + disc.number});
      ctx.size = disc.size;
      sources.push(await Inputs.verify(disc));
      if (disc.sha256 !== spec.inputs[disc.number-1]) throw Error('Disc ' + disc.number + ' passed the input check but not the manifest.');
    }
    delete ctx.size;
    const discs = [];
    for (const [i, disc] of spec.outputs.entries()) discs.push({bin:await build(disc, sources, i+1), cue:new Blob([spec.cue])});
    self.postMessage({discs});
  } catch (error) { self.postMessage({error:PE.fromException(error, ctx)}); }
};
