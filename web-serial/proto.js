// NML Force95 Web Serial protocol (browser port of nml_core.py).
// 0x50 frame = type(1) + int32le length(4) + payload + XOR(1)

export const PROTOCOL_FRAME = 0x50;

export function concat(...arrs) {
  let n = 0; for (const a of arrs) n += a.length;
  const out = new Uint8Array(n); let p = 0;
  for (const a of arrs) { out.set(a, p); p += a.length; }
  return out;
}

export function emitVarint(n) {
  const out = [];
  while (n >= 128) { out.push((n % 128) | 128); n = Math.floor(n / 128); }
  out.push(n);
  return Uint8Array.from(out);
}

export function readVarint(buf, i) {
  let x = 0, sh = 0;
  for (;;) {
    const b = buf[i++];
    if (b === undefined) throw new Error('truncated varint');
    x += (b & 127) * Math.pow(2, sh);
    if ((b & 128) === 0) return [x, i];
    sh += 7;
    if (sh > 49) throw new Error('varint too long');
  }
}

export function fVarint(num, val) { return concat(emitVarint(num * 8), emitVarint(val)); }
export function fBytes(num, bytes) { return concat(emitVarint(num * 8 + 2), emitVarint(bytes.length), bytes); }

// decodeFields -> array of [fieldNo, wireType, value]
export function decodeFields(buf) {
  const out = []; let i = 0;
  while (i < buf.length) {
    let key; [key, i] = readVarint(buf, i);
    const fn = Math.floor(key / 8), wt = key % 8;
    let v;
    if (wt === 0) { [v, i] = readVarint(buf, i); out.push([fn, wt, v]); }
    else if (wt === 2) { let l; [l, i] = readVarint(buf, i); v = buf.subarray(i, i + l); i += l; out.push([fn, wt, v]); }
    else if (wt === 5) { v = new DataView(buf.buffer, buf.byteOffset + i, 4).getUint32(0, true); i += 4; out.push([fn, wt, v]); }
    else if (wt === 1) { v = buf.subarray(i, i + 8); i += 8; out.push([fn, wt, v]); }
    else throw new Error('unsupported wire type ' + wt);
  }
  return out;
}

export function gv(fs, n, d = 0) { for (const [fn, wt, val] of fs) if (fn === n) return val; return d; }
export function gb(fs, n) { for (const [fn, wt, val] of fs) if (fn === n) return val; return null; }
export function gbs(fs, n) { const a = []; for (const [fn, wt, val] of fs) if (fn === n) a.push(val); return a; }
export function hasFn(fs, n) { return fs.some(x => x[0] === n); }

const TD = new TextDecoder('utf-8');

export function parseDevice(hsPayload) {
  const sub = gb(decodeFields(hsPayload), 3) || new Uint8Array(0);
  const f = decodeFields(sub);
  const ser = gb(f, 15) || new Uint8Array(0);
  let hex = ''; for (const b of ser) hex += b.toString(16).padStart(2, '0');
  return {
    id: gv(f, 1),
    name: TD.decode(gb(f, 2) || new Uint8Array(0)),
    revision: TD.decode(gb(f, 3) || new Uint8Array(0)) + gv(f, 4),
    scan_type: gv(f, 5),
    firmware: gv(f, 6) + '.' + gv(f, 7) + '.' + gv(f, 8),
    lib: gv(f, 9) + '.' + gv(f, 10) + '.' + gv(f, 11),
    protocol: gv(f, 12) + '.' + gv(f, 13) + '.' + gv(f, 14),
    serial_hex: hex,
  };
}

export function parseKeyConfig(cfg) {
  const f = decodeFields(cfg);
  const keys = [];
  for (const [fn, wt, val] of f) if (fn === 1) {
    const ef = decodeFields(val);
    keys.push({ code: gv(ef, 1), down: hasFn(ef, 5) ? gv(ef, 5) : null,
                up: hasFn(ef, 6) ? gv(ef, 6) : null });
  }
  return { name: TD.decode(gb(f, 2) || new Uint8Array(0)),
           version: [gv(f, 3), gv(f, 4), gv(f, 5)],
           mode: hasFn(f, 6) ? gv(f, 6) : null, keys };
}

export function parseKeyData(kd) {
  const out = [];
  for (const [fn, wt, val] of decodeFields(kd)) if (fn === 1) {
    const ef = decodeFields(val);
    const code = gv(ef, 1), packedv = gv(ef, 2);
    const rawForce = packedv % 65536;
    const tuned = Math.floor(packedv / 65536) % 65536;
    out.push({ code, level: Math.floor(tuned / 100 + 0.5), raw: rawForce });
  }
  return out;
}

export function encodeFields(fields) {
  const parts = [];
  for (const [fn, wt, val] of fields) {
    if (wt === 0) parts.push(fVarint(fn, val));
    else if (wt === 2) parts.push(fBytes(fn, val));
    else if (wt === 5) { const b = new Uint8Array(4); new DataView(b.buffer).setUint32(0, val, true); parts.push(concat(emitVarint(fn * 8 + 5), b)); }
    else if (wt === 1) { const b = new Uint8Array(8); new DataView(b.buffer).setBigUint64(0, BigInt(val), true); parts.push(concat(emitVarint(fn * 8 + 1), b)); }
    else throw new Error('encode wt ' + wt);
  }
  return concat(...parts);
}

// Light: PT field 48 -> field 6 = KeyboardLampArrayProfile
export function parseLight(payload) {
  const sf = decodeFields(payload);
  const pf = decodeFields(gb(sf, 6) || new Uint8Array(0));
  return { owner: gv(sf, 1), name: TD.decode(gb(pf, 1) || new Uint8Array(0)),
           id: gv(pf, 2), mode: gv(pf, 3), rgb: gv(pf, 4), speed: gv(pf, 5),
           brightness: gv(pf, 6), effect_param: gv(pf, 8) };
}

export function lightProfileBody(st, mode, brightness, rgb, speed) {
  let b = new Uint8Array(0);
  if (st.name) b = concat(b, fBytes(1, new TextEncoder().encode(st.name)));
  b = concat(b, fVarint(2, st.id || 1), fVarint(3, mode), fVarint(4, rgb & 0xffffff));
  const sp = (speed === undefined || speed === null) ? st.speed : speed;
  if (sp !== undefined && sp !== null) b = concat(b, fVarint(5, sp));
  b = concat(b, fVarint(6, brightness));
  if (st.effect_param) b = concat(b, fVarint(8, st.effect_param));
  b = concat(b, fBytes(7, concat(fVarint(1, 1), fVarint(2, 1))));
  return b;
}

export function f64(b) { return new DataView(b.buffer, b.byteOffset, 8).getFloat64(0, true); }

export function blocksCost(unions, mem) {
  const UB = mem[2] || 12, ZB = mem[3] || 12, RT = mem[4] || 14, AN = mem[5] || 8;
  const KM = mem[6] || 164, AE = mem[7] || 14, BE = mem[8] || 12;
  let total = 0;
  for (const u of unions) {
    total += UB;
    for (const [n, w, v] of decodeFields(u)) if (n === 2 && w === 2) {
      total += ZB;
      const zf = decodeFields(v);
      const a4 = zf.find(x => x[0] === 4);
      if (!a4) continue;
      for (const [a, b, c] of decodeFields(a4[2])) {
        if (a === 7) total += RT;
        else if (a === 6 || a === 10) total += AN;
        else if (a === 3) {
          total += KM;
          for (const [n2, w2, v2] of decodeFields(c)) if (n2 === 5 || n2 === 6) {
            const ef = decodeFields(v2);
            total += ef.some(x => x[0] === 1) ? AE : BE;
          }
        }
      }
    }
  }
  return total;
}

export function buildRtUnion(key, dd, du) {
  const rt = concat(fVarint(1, dd), fVarint(3, key), fVarint(4, du));
  const act = concat(fVarint(1, 1337), fBytes(7, rt));
  const zb = new Uint8Array(8); new DataView(zb.buffer).setFloat64(0, 1.0, true);
  const zone = concat(emitVarint(2 * 8 + 1), zb, fBytes(4, act));
  return concat(fBytes(2, zone), fVarint(4, key));
}

export function unionRtInfo(u) {
  for (const [fn, wt, v] of decodeFields(u)) if (fn === 2) {
    const zf = decodeFields(v);
    const a4 = zf.find(x => x[0] === 4);
    if (!a4) continue;
    const rf = decodeFields(a4[2]).find(x => x[0] === 7);
    if (rf) { const r = decodeFields(rf[2]); return { key: gv(decodeFields(u), 4), dd: gv(r, 1), du: gv(r, 4) }; }
  }
  return null;
}

export function buildKeymacroUnion(key, out) {
  const press = concat(fBytes(1, new Uint8Array(0)), fVarint(2, out), fVarint(3, 1));
  const release = concat(fBytes(1, new Uint8Array(0)), fVarint(2, out));
  const km = concat(fBytes(5, fBytes(2, press)), fBytes(6, fBytes(2, release)));
  const act = concat(fVarint(1, 5000 + (key & 0xffff) * 10), fBytes(3, km));
  const zb = new Uint8Array(8); new DataView(zb.buffer).setFloat64(0, 1.0, true);
  const zone = concat(emitVarint(2 * 8 + 1), zb, fBytes(4, act));
  return concat(fBytes(2, zone), fVarint(4, key));
}

export function buildKeymacroZonesUnion(key, zones) {
  const zs = [];
  for (let i = 0; i < zones.length; i++) {
    const z = zones[i];
    const press = concat(fBytes(1, new Uint8Array(0)), fVarint(2, z.out), fVarint(3, 1));
    const release = concat(fBytes(1, new Uint8Array(0)), fVarint(2, z.out));
    const km = concat(fBytes(5, fBytes(2, press)), fBytes(6, fBytes(2, release)));
    const act = concat(fVarint(1, 5000 + (key & 0xffff) * 10 + i), fBytes(3, km));
    const zb = new Uint8Array(8); new DataView(zb.buffer).setFloat64(0, z.end, true);
    let zone = concat(emitVarint(2 * 8 + 1), zb, fBytes(4, act));
    if (z.start) { const sb = new Uint8Array(8); new DataView(sb.buffer).setFloat64(0, z.start, true); zone = concat(emitVarint(1 * 8 + 1), sb, zone); }
    zs.push(zone);
  }
  let u = new Uint8Array(0);
  for (const z of zs) u = concat(u, fBytes(2, z));
  return concat(u, fVarint(4, key));
}

export function buildAnalogUnion(key, code, positive = true, value = 100, devId = 1, devType = 1) {
  const hd = concat(devId ? fVarint(1, devId) : new Uint8Array(0), fVarint(2, devType));
  let am = concat(fBytes(1, hd), fVarint(2, code));
  if (positive) am = concat(am, fVarint(3, 1));
  if (value) am = concat(am, fVarint(4, value));
  const act = concat(fVarint(1, 7000 + (key & 0xffff) * 10), fBytes(6, am));
  const zb = new Uint8Array(8); new DataView(zb.buffer).setFloat64(0, 1.0, true);
  return concat(fBytes(2, concat(emitVarint(2 * 8 + 1), zb, fBytes(4, act))), fVarint(4, key));
}

export function buildGamepadUnion(key, out) {
  const hd = concat(fVarint(1, 1), fVarint(2, 1));
  const press = concat(fBytes(1, hd), fVarint(2, out), fVarint(3, 1));
  const release = concat(fBytes(1, hd), fVarint(2, out));
  const km = concat(fBytes(5, fBytes(2, press)), fBytes(6, fBytes(2, release)));
  const act = concat(fVarint(1, 9000 + (key & 0xffff) * 10), fBytes(3, km));
  const zb = new Uint8Array(8); new DataView(zb.buffer).setFloat64(0, 1.0, true);
  return concat(fBytes(2, concat(emitVarint(2 * 8 + 1), zb, fBytes(4, act))), fVarint(4, key));
}

export function describeUnion(u) {
  const uf = decodeFields(u); const k = gv(uf, 4);
  for (const [n, w, v] of uf) if (n === 2) {
    const zf = decodeFields(v); const a = zf.find(x => x[0] === 4);
    if (!a) continue;
    const af = decodeFields(a[2]);
    if (af.some(x => x[0] === 3)) return k + ': KeyMacro';
    if (af.some(x => x[0] === 6)) return k + ': Analog';
    if (af.some(x => x[0] === 7)) return k + ': RT';
    if (af.some(x => x[0] === 10)) return k + ': Toggle';
  }
  return k + ': ?';
}

export function buildCaseReleaseUnion(key, code, split = 0.5) {
  const be = (c, st) => fBytes(2, concat(fBytes(1, new Uint8Array(0)), fVarint(2, c), st ? fVarint(3, 1) : new Uint8Array(0)));
  const loE = fBytes(5, be(code, false));
  const loX = concat(fBytes(6, be(code, true)), fBytes(6, be(code, false)));
  const hiE = fBytes(5, be(code, false));
  const hiX = concat(fBytes(6, be(458977, true)), fBytes(6, be(code, true)), fBytes(6, be(code, false)), fBytes(6, be(458977, false)));
  const a1 = concat(fVarint(1, 13200 + (key & 0xffff) * 10), fBytes(3, concat(loE, loX)));
  const a2 = concat(fVarint(1, 13201 + (key & 0xffff) * 10), fBytes(3, concat(hiE, hiX)));
  const db = v => { const b = new Uint8Array(8); new DataView(b.buffer).setFloat64(0, v, true); return b; };
  const z1 = concat(emitVarint(1 * 8 + 1), db(0), emitVarint(2 * 8 + 1), db(split), fBytes(4, a1), fVarint(5, 1));
  const z2 = concat(emitVarint(1 * 8 + 1), db(split), emitVarint(2 * 8 + 1), db(1), fBytes(4, a2), fVarint(5, 1));
  return concat(fBytes(2, z1), fBytes(2, z2), fVarint(4, key));
}

export class Transport {
  constructor() {
    this.port = null; this.reader = null; this.writer = null;
    this.buf = new Uint8Array(0); this.xid = 0; this.waiters = new Map();
    this.onKeyData = null; this.onError = null;
  }

  nextXid() { this.xid = (this.xid + 1) & 0xffff; if (!this.xid) this.xid = 1; return this.xid; }

  async open() {
    if (!('serial' in navigator)) throw new Error('Web Serial 不支持：请用桌面版 Chrome/Edge');
    const port = await navigator.serial.requestPort();
    await port.open({ baudRate: 1152000, dataBits: 8, stopBits: 1, parity: 'none', flowControl: 'none' });
    try { await port.setSignals({ dataTerminalReady: true, requestToSend: true }); } catch (e) {}
    this.port = port;
    this.writer = port.writable.getWriter();
    this.reader = port.readable.getReader();
    this._loop();
  }

  async _loop() {
    try {
      for (;;) {
        const r = await this.reader.read();
        if (r.done) break;
        if (r.value && r.value.length) this._feed(r.value);
      }
    } catch (e) { if (this.onError) this.onError(e); }
  }

  _feed(chunk) { this.buf = concat(this.buf, chunk); this._drain(); }

  _drain() {
    for (;;) {
      const b = this.buf;
      if (b.length < 1) break;
      if (b[0] !== 0x50 && b[0] !== 0x53 && b[0] !== 0x54) {
        let k = 1;
        while (k < b.length && b[k] !== 0x50 && b[k] !== 0x53 && b[k] !== 0x54) k++;
        this.buf = b.subarray(k); continue;
      }
      if (b.length < 6) break;
      const ln = new DataView(b.buffer, b.byteOffset, 5).getInt32(1, true);
      if (ln < 0 || ln > 262144) { this.buf = b.subarray(1); continue; }
      const total = 6 + ln;
      if (b.length < total) break;
      let x = 0; for (let i = 0; i < total - 1; i++) x ^= b[i];
      if (x !== b[total - 1]) { this.buf = b.subarray(1); continue; }
      const ftype = b[0];
      const payload = b.slice(5, total - 1);
      this.buf = b.subarray(total);
      if (ftype === 0x50) this._proto(payload);
    }
  }

  _proto(payload) {
    const f = decodeFields(payload);
    const xid = gv(f, 2);
    const w = this.waiters.get(xid);
    if (w) { this.waiters.delete(xid); clearTimeout(w.timer); w.resolve(payload); return; }
    const kd = gb(f, 14);
    if (kd && this.onKeyData) this.onKeyData(kd);
  }

  async _send(payload) {
    const frame = new Uint8Array(payload.length + 6);
    frame[0] = 0x50;
    new DataView(frame.buffer).setInt32(1, payload.length, true);
    frame.set(payload, 5);
    let x = 0; for (let i = 0; i < frame.length - 1; i++) x ^= frame[i];
    frame[frame.length - 1] = x;
    await this.writer.write(frame);
  }

  _expect(xid, ms) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.waiters.delete(xid); reject(new Error('timeout xid ' + xid)); }, ms);
      this.waiters.set(xid, { resolve, timer });
    });
  }

  async handshake(timeoutMs = 3000) {
    const xid = this.nextXid();
    const p = this._expect(xid, timeoutMs);
    await this._send(concat(fVarint(1, 0), fVarint(2, xid), fBytes(3, new Uint8Array(0))));
    return await p;
  }

  async message(type, fieldNo, sub) {
    const xid = this.nextXid();
    await this._send(concat(fVarint(1, type), fVarint(2, xid), fBytes(fieldNo, sub || new Uint8Array(0))));
    return xid;
  }

  async request(fieldNo, sub, timeoutMs = 2000) {
    const xid = this.nextXid();
    const p = this._expect(xid, timeoutMs);
    await this._send(concat(fVarint(1, 0), fVarint(2, xid), fBytes(fieldNo, sub || new Uint8Array(0))));
    return await p;
  }

  async close() {
    try { if (this.reader) await this.reader.cancel(); } catch (e) {}
    try { if (this.reader) this.reader.releaseLock(); } catch (e) {}
    try { if (this.writer) this.writer.releaseLock(); } catch (e) {}
    try { if (this.port) await this.port.close(); } catch (e) {}
  }
}
