// Minimal QR code encoder: byte mode, error correction level M, versions 1–10 (up to 213 bytes), drawn as SVG.
// No dependencies and no network, so it works while the internet is down. Used for the phone view address.
// Follows ISO/IEC 18004: Reed-Solomon over GF(256) (poly 0x11D), interleaved blocks, all 8 masks scored, best one kept.
(() => {
// level M: [EC codewords per block, [[block count, data codewords per block], ...]] by version
const EC = [null, [10, [[1, 16]]], [16, [[1, 28]]], [26, [[1, 44]]], [18, [[2, 32]]], [24, [[2, 43]]], [16, [[4, 27]]],
  [18, [[4, 31]]], [22, [[2, 38], [2, 39]]], [22, [[3, 36], [2, 37]]], [26, [[4, 43], [1, 44]]]];
const ALIGN = [null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];
const MASKS = [(r, c) => (r + c) % 2 === 0, r => r % 2 === 0, (r, c) => c % 3 === 0, (r, c) => (r + c) % 3 === 0,
  (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0, (r, c) => (r * c) % 2 + (r * c) % 3 === 0,
  (r, c) => ((r * c) % 2 + (r * c) % 3) % 2 === 0, (r, c) => ((r + c) % 2 + (r * c) % 3) % 2 === 0];

const EXP = new Array(512), LOG = new Array(256);
for (let i = 0, x = 1; i < 255; i++) { EXP[i] = x; LOG[x] = i; x <<= 1; if (x & 256) x ^= 0x11d; }
for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
const mul = (a, b) => a && b ? EXP[LOG[a] + LOG[b]] : 0;

function rsEc(data, n) {
  let g = [1];  // generator: product of (x - a^i), highest power first
  for (let i = 0; i < n; i++) {
    const ng = new Array(g.length + 1).fill(0);
    g.forEach((c, j) => { ng[j] ^= c; ng[j + 1] ^= mul(c, EXP[i]); });
    g = ng;
  }
  const r = data.concat(new Array(n).fill(0));
  for (let i = 0; i < data.length; i++) { const c = r[i]; if (c) g.forEach((gc, j) => { r[i + j] ^= mul(gc, c); }); }
  return r.slice(data.length);
}

const dataCap = v => EC[v][1].reduce((s, [n, k]) => s + n * k, 0);

function codewords(text) {
  const bytes = [...new TextEncoder().encode(text)];
  let v = 1;
  while (v <= 10 && 4 + (v < 10 ? 8 : 16) + 8 * bytes.length > dataCap(v) * 8) v++;
  if (v > 10) throw new Error("Text too long for this QR encoder");
  const bits = [], push = (val, len) => { for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1); };
  push(0b0100, 4); push(bytes.length, v < 10 ? 8 : 16); bytes.forEach(b => push(b, 8));
  const capBits = dataCap(v) * 8;
  push(0, Math.min(4, capBits - bits.length));
  while (bits.length % 8) bits.push(0);
  for (let p = 0; bits.length < capBits; p ^= 1) push(p ? 0x11 : 0xEC, 8);
  const data = [];
  for (let i = 0; i < bits.length; i += 8) data.push(bits.slice(i, i + 8).reduce((a, b) => (a << 1) | b, 0));
  const [ecLen, groups] = EC[v], blocks = [];
  let off = 0;
  for (const [n, k] of groups) for (let i = 0; i < n; i++) { const d = data.slice(off, off + k); off += k; blocks.push({d, e: rsEc(d, ecLen)}); }
  const out = [], maxD = Math.max(...blocks.map(b => b.d.length));
  for (let i = 0; i < maxD; i++) blocks.forEach(b => { if (i < b.d.length) out.push(b.d[i]); });
  for (let i = 0; i < ecLen; i++) blocks.forEach(b => out.push(b.e[i]));
  return {v, cw: out};
}

function formatBits(mask) {  // level M = 00
  const data = mask;
  let rem = data;
  for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
  return ((data << 10) | rem) ^ 0x5412;
}
function versionBits(v) {
  let rem = v;
  for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
  return (v << 12) | rem;
}
const bit = (x, i) => (x >>> i) & 1;

// m[y][x]: true = dark. fn marks function modules (not data, not masked).
function build(text) {
  const {v, cw} = codewords(text), size = 17 + 4 * v;
  const m = Array.from({length: size}, () => new Array(size).fill(false));
  const fn = Array.from({length: size}, () => new Array(size).fill(false));
  const set = (x, y, dark) => { m[y][x] = !!dark; fn[y][x] = true; };
  for (const [fx, fy] of [[0, 0], [size - 7, 0], [0, size - 7]])
    for (let dy = -1; dy <= 7; dy++) for (let dx = -1; dx <= 7; dx++) {
      const x = fx + dx, y = fy + dy;
      if (x < 0 || y < 0 || x >= size || y >= size) continue;
      const inside = dx >= 0 && dx <= 6 && dy >= 0 && dy <= 6;
      set(x, y, inside && (dx === 0 || dx === 6 || dy === 0 || dy === 6 || (dx >= 2 && dx <= 4 && dy >= 2 && dy <= 4)));
    }
  for (let i = 8; i < size - 8; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  const al = ALIGN[v], last = al[al.length - 1];
  for (const ay of al) for (const ax of al) {
    if ((ax === 6 && ay === 6) || (ax === 6 && ay === last) || (ax === last && ay === 6)) continue;
    for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(ax + dx, ay + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
  }
  drawFormat(m, fn, size, 0);  // reserve the format areas (redrawn per mask)
  if (v >= 7) {
    const vb = versionBits(v);
    for (let i = 0; i < 18; i++) { const a = size - 11 + i % 3, b = Math.floor(i / 3); set(a, b, bit(vb, i)); set(b, a, bit(vb, i)); }
  }
  // data, zigzag from the bottom-right corner, two columns at a time, skipping the vertical timing column
  const bits = [];
  cw.forEach(c => { for (let i = 7; i >= 0; i--) bits.push((c >>> i) & 1); });
  let k = 0;
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    const up = ((right + 1) & 2) === 0;
    for (let vert = 0; vert < size; vert++) for (let j = 0; j < 2; j++) {
      const x = right - j, y = up ? size - 1 - vert : vert;
      if (fn[y][x]) continue;
      m[y][x] = k < bits.length ? bits[k] === 1 : false;
      k++;
    }
  }
  // try every mask, keep the lowest penalty
  let best = null;
  for (let mask = 0; mask < 8; mask++) {
    const t = m.map(r => r.slice());
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fn[y][x] && MASKS[mask](y, x)) t[y][x] = !t[y][x];
    drawFormat(t, null, size, mask);
    const p = penalty(t, size);
    if (!best || p < best.p) best = {p, t, mask};
  }
  return {size, modules: best.t, version: v, mask: best.mask};
}

function drawFormat(m, fn, size, mask) {
  const b = formatBits(mask), set = (x, y, d) => { m[y][x] = !!d; if (fn) fn[y][x] = true; };
  for (let i = 0; i <= 5; i++) set(8, i, bit(b, i));
  set(8, 7, bit(b, 6)); set(8, 8, bit(b, 7)); set(7, 8, bit(b, 8));
  for (let i = 9; i < 15; i++) set(14 - i, 8, bit(b, i));
  for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(b, i));
  for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(b, i));
  set(8, size - 8, 1);  // always-dark module
}

function penalty(m, size) {
  let p = 0, dark = 0;
  const line = get => {  // runs of 5+ and finder-like 1011101 with 4 light modules on a side
    let run = 1;
    for (let i = 0; i < size; i++) {
      if (i > 0 && get(i) === get(i - 1)) { run++; if (run === 5) p += 3; else if (run > 5) p++; } else run = 1;
      if (i + 6 < size && get(i) && !get(i + 1) && get(i + 2) && get(i + 3) && get(i + 4) && !get(i + 5) && get(i + 6)) {
        const lightBefore = [1, 2, 3, 4].every(d => i - d < 0 || !get(i - d)), lightAfter = [7, 8, 9, 10].every(d => i + d >= size || !get(i + d));
        if (lightBefore || lightAfter) p += 40;
      }
    }
  };
  for (let y = 0; y < size; y++) line(i => m[y][i]);
  for (let x = 0; x < size; x++) line(i => m[i][x]);
  for (let y = 0; y < size - 1; y++) for (let x = 0; x < size - 1; x++) {
    const c = m[y][x];
    if (c === m[y][x + 1] && c === m[y + 1][x] && c === m[y + 1][x + 1]) p += 3;
  }
  m.forEach(r => r.forEach(c => { if (c) dark++; }));
  return p + 10 * Math.floor(Math.abs(dark * 100 / (size * size) - 50) / 5);
}

// Always black on white with a 4-module quiet zone, even in dark mode: phone cameras need the contrast.
function svg(text, {label = "QR code"} = {}) {
  const {size, modules} = build(text), q = 4, n = size + 2 * q;
  let d = "";
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (modules[y][x]) d += `M${x + q} ${y + q}h1v1h-1z`;
  const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${n} ${n}" shape-rendering="crispEdges" role="img" aria-label="${esc(label)}">` +
    `<rect width="${n}" height="${n}" fill="#fff"/><path d="${d}" fill="#000"/></svg>`;
}

const api = {svg, build, _test: {rsEc, formatBits, versionBits, codewords, EC}};
if (typeof window !== "undefined") window.NCQR = api;
if (typeof module !== "undefined") module.exports = api;
})();
