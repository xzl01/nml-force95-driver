#!/usr/bin/env python3
"""Pressure-zone actions (KeyMacro custom key mapping) for the NML Force 95.

Reuses the official profile-write sequence:
  protection on -> ForceCancel -> SET Profile Default -> one SET Profile per union
  -> optional SRT KeyConfiguration patch -> protection off -> Normal -> readback
"""
import struct, time, os, json, base64
from nml_core import *
import force95ctl as ctl

PROFILE_NAME = 'Force95 Mac'
PROFILE_ID = 424242

def _u(fs, n, d=0):
    for a, b, c in fs:
        if a == n and b == 0: return c
    return d

def _dbl(bits): return struct.unpack('<d', bits.to_bytes(8, 'little'))[0]
def _getdbl(fs, n, d=0.0):
    for a, b, c in fs:
        if a == n and b == 1: return _dbl(c)
    return d

def _hb(dev):
    return _u(decode_fields(get_field(dev.request(6), 6) or b''), 2)

def _prot(dev, on):
    dev.message(1, 50, f_bytes(3, f_varint(1, 1 if on else 0)))

def action_keymacro(out_key, action_id):
    press = f_bytes(1, b'') + f_varint(2, out_key) + f_varint(3, 1)  # HIDDevice{}, key, Set=1
    release = f_bytes(1, b'') + f_varint(2, out_key)
    enter = f_bytes(2, press); exit_ = f_bytes(2, release)
    km = f_bytes(5, enter) + f_bytes(6, exit_)
    return f_varint(1, action_id) + f_bytes(3, km)

def zone_bytes(start, end, action, opts=None):
    b = b''
    if start: b += field_key(1, 1) + struct.pack('<d', start)
    b += field_key(2, 1) + struct.pack('<d', end)
    if opts:
        st = int(opts.get('settling') or 0)
        if st: b += f_varint(3, st)
    b += f_bytes(4, action)
    if opts:
        if opts.get('exclusive'): b += f_varint(5, 1)
        if opts.get('vibration'): b += f_varint(6, 1)
    return b

def union_bytes(key, zones):
    return b''.join(f_bytes(2, z) for z in zones) + f_varint(4, key)

def build_keymacro_union(key, zones):
    """zones: [{'start':0.0,'end':0.5,'out':keycode}, ...]"""
    zs = []
    for i, z in enumerate(zones):
        aid = 5000 + (key & 0xFFFF) * 10 + i
        zs.append(zone_bytes(float(z['start']), float(z['end']), action_keymacro(int(z['out']), aid), z))
    return union_bytes(key, zs)

def decode_event_field(num, val):
    if num == 1: return {'kind': 'analog', 'raw': val.hex()[:120]}
    if num == 2:
        bf = decode_fields(val)
        hd = next((x for n2, w2, x in bf if n2 == 1), b'')
        hf = decode_fields(hd) if isinstance(hd, (bytes, bytearray)) and hd else []
        return {'kind': 'button', 'code': _u(bf, 2), 'set': bool(_u(bf, 3)), 'dev': _u(hf, 2), 'dev_id': _u(hf, 1)}
    if num == 3: return {'kind': 'delay', 'ms': val}
    return {'kind': 'unknown'}

def decode_zone(zb):
    zf = decode_fields(zb)
    act = next((v for n, w, v in zf if n == 4), b'')
    af = decode_fields(act) if act else []
    aid = _u(af, 1) if af else 0
    out = {'start': _getdbl(zf, 1, 0.0), 'end': _getdbl(zf, 2, 1.0), 'action_id': aid, 'kind': 'none'}
    out['settling'] = _u(zf, 3); out['exclusive'] = bool(_u(zf, 5)); out['vibration'] = bool(_u(zf, 6))
    if not af: return out
    for n, w, v in af:
        if n == 3:  # KeyMacro
            kf = decode_fields(v)
            evs = []
            for n2, w2, v2 in kf:
                if n2 in (5, 6): evs.append([decode_event_field(a, x) for a, b, x in decode_fields(v2)])
            out['kind'] = 'keymacro'
            out['macro'] = evs
            out['outs'] = sorted(set(e.get('code') for grp in evs for e in grp if e.get('kind') == 'button'))
            if any(e.get('dev') == 1 for grp in evs for e in grp):
                out['kind'] = 'gamepad'
                out['gp_codes'] = sorted(set(e.get('code') for grp in evs for e in grp if e.get('dev') == 1))
        elif n == 7:
            rf = decode_fields(v)
            out['kind'] = 'rapid_trigger'
            out['rt'] = {'down': _u(rf, 1), 'up': _u(rf, 4), 'velocity': _u(rf, 2), 'key': _u(rf, 3)}
        elif n == 10:
            tf = decode_fields(v); out['kind'] = 'pressure_toggle'
            out['toggle'] = {'lock': _u(tf, 1), 'unlock': _u(tf, 2), 'key': _u(tf, 3)}
        elif n == 6:
            out['kind'] = 'analog'
            an = decode_fields(v); hd = decode_fields(next((x for a, b, x in an if a == 1), b''))
            out['analog'] = {'device_id': _u(hd, 1), 'device_type': _u(hd, 2), 'code': _u(an, 2), 'positive': bool(_u(an, 3)), 'value': _u(an, 4)}
    return out

def parse_profile(pf, cfg=None):
    th = {}
    if cfg is not None:
        kc = ctl.parse_key_config(cfg); th = {k['code']: k for k in kc['keys']}
    name = (get_field(pf, 1) or b'').decode('utf-8', 'replace') if pf else ''
    pid = get_field(pf, 2) or 0
    keys = []
    for n, w, v in (decode_fields(pf) if pf else []):
        if n != 3 or w != 2: continue
        uf = decode_fields(v); key = _u(uf, 4)
        zs = [decode_zone(x) for a, b, x in uf if a == 2 and b == 2]
        q = th.get(key)
        keys.append({'code': key, 'zones': zs, 'raw_union': v,
                     'threshold': ((q['down'] or 0) // 100 if q and q.get('down') is not None else None)})
    return {'name': name, 'id': pid, 'keys': keys, 'raw_len': len(pf)}

def raw_unions(pf):
    return [v for n, w, v in (decode_fields(pf) if pf else []) if n == 3 and w == 2]

def _label(x):
    try:
        from nml_api import key_label
        return key_label(x)
    except Exception: return '0x%08X' % x

def pressure_snapshot(port=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''
            cfg = get_field(dev.request(8), 8)
            _us = _effective_unions(dev, pf)
            snap = _snap_from_unions(_us, cfg, pf) if len(_us) != len(raw_unions(pf)) else parse_profile(pf, cfg)
        finally: dev.close()
    for k in snap['keys']:
        k['label'] = _label(k['code'])
        k.pop('raw_union', None)
        for z in k['zones']:
            z['outs'] = z.get('outs', []); z['out_labels'] = [_label(c) for c in z.get('outs', []) ]
    return snap

def _blocks_cost(unions, mem):
    """Estimated ProfileMemory blocks for unions; mem: {field:value} from GetProfileMemory(28)."""
    UB = mem.get(2, 12); ZB = mem.get(3, 12); RT = mem.get(4, 14); AN = mem.get(5, 8)
    KM = mem.get(6, 164); AE = mem.get(7, 14); BE = mem.get(8, 12)
    total = 0
    for u in unions:
        uf = decode_fields(u); total += UB
        for n, w, v in uf:
            if n != 2 or w != 2: continue
            total += ZB
            zf = decode_fields(v); act = next((x for a, b, x in zf if a == 4), None)
            if not act: continue
            af = decode_fields(act)
            for a, b, c in af:
                if a == 7: total += RT
                elif a == 6: total += AN
                elif a == 10: total += AN
                elif a == 3:
                    total += KM
                    for n2, w2, v2 in decode_fields(c):
                        if n2 in (5, 6):
                            ef = decode_fields(v2)
                            total += AE if any(a2 == 1 for a2, b2, x2 in ef) else BE
    return total

def _mem_state(dev):
    memf = decode_fields(get_field(dev.request(28), 28) or b'')
    mem = {n: v for n, w, v in memf if isinstance(v, int)}
    cap = decode_fields(get_field(dev.request(29), 29) or b'')
    total = _u(cap, 1); free = _u(cap, 2)
    return mem, total, free


_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.union_cache.json')

def _save_union_cache(unions, total, free):
    try:
        with open(_CACHE_PATH, 'w') as fh:
            json.dump({'total': total, 'free': free, 'unions': [base64.b64encode(u).decode('ascii') for u in unions], 'ts': time.time()}, fh)
    except Exception: pass

def _cached_unions(total, free):
    try:
        with open(_CACHE_PATH) as fh: c = json.load(fh)
        if c.get('total') == total and c.get('free') == free:
            return [base64.b64decode(x) for x in c.get('unions', [])]
    except Exception: pass
    return None

def _union_key(u):
    for n, w, v in decode_fields(u):
        if n == 4: return v
    return None

def _snap_from_unions(unions, cfg, pf=None):
    synth = b''.join(f_bytes(3, u) for u in unions)
    s = parse_profile(synth, cfg)
    if pf:
        nm = get_field(pf, 1)
        s['name'] = nm.decode('utf-8', 'replace') if nm else ''
        s['id'] = get_field(pf, 2) or 0
    return s

def _effective_unions(dev, pf=None):
    if pf is None: pf = get_field(dev.request(9), 9) or b''
    got = raw_unions(pf)
    try:
        _mem, total, free = _mem_state(dev)
        cu = _cached_unions(total, free)
        if cu is not None: return cu
    except Exception: pass
    return got

def _verify_after(dev, expect_unions, srt):
    """Readback: compare ProfileMemory free blocks with expected cost (GetProfile only returns union #1)."""
    pf2 = get_field(dev.request(9), 9) or b''
    got = raw_unions(pf2)
    mem, total, free = _mem_state(dev)
    exp_free = total - _blocks_cost(expect_unions, mem)
    ok = (free == exp_free)
    cfg2 = get_field(dev.request(8), 8)
    th = {k['code']: k for k in ctl.parse_key_config(cfg2)['keys']}
    if srt:
        for code, t in srt.items():
            q = th.get(code)
            if q is None or q.get('down') != t * 100: ok = False
    return ok, pf2, cfg2

def _limit_error(unions):
    """Official ProfileFirmwareLimits validation."""
    if len(unions) > 30: return 'too many active unions: %d > 30' % len(unions)
    total = 0
    for u in unions:
        zs = [v for n, w, v in decode_fields(u) if n == 2 and w == 2]
        if len(zs) > 3: return 'too many zones in a union: %d > 3' % len(zs)
        total += len(zs)
        if total > 90: return 'too many total zones: %d > 90' % total
        for zv in zs:
            zf = decode_fields(zv); act = next((x for a, b, x in zf if a == 4), None)
            if not act: continue
            for a, b, c in decode_fields(act):
                if a == 3:
                    for n2, w2, v2 in decode_fields(c):
                        if n2 in (5, 6) and len(decode_fields(v2)) > 40:
                            return 'too many macro events: > 40 per side'
    return None


def _commit(dev, unions, srt):
    """The one and only profile write sequence (same as official)."""
    if _hb(dev) != 0: return {'ok': False, 'error': 'device status not NORMAL before apply'}
    _le = _limit_error(unions)
    if _le: return {'ok': False, 'error': _le}
    try:
        _m, _tb, _fb = _mem_state(dev)
        if _blocks_cost(unions, _m) > _tb: return {'ok': False, 'error': 'profile memory: need %d blocks > total %d' % (_blocks_cost(unions, _m), _tb)}
    except Exception: pass
    _prot(dev, True); protected = True; time.sleep(0.2)
    if _hb(dev) != 1:
        _prot(dev, False); time.sleep(0.2)
        return {'ok': False, 'error': 'protection did not enter ForceCancel'}
    try:
        dev.message(1, 9, f_bytes(1, b'Default')); time.sleep(0.08)
        for u in unions:
            dev.message(1, 9, f_bytes(1, PROFILE_NAME.encode('utf-8')) + f_varint(2, PROFILE_ID) + f_bytes(3, u))
            time.sleep(0.03)
        if srt:
            cfgmsg = b''.join(f_bytes(1, f_varint(1, code) + f_varint(5, t * 100) + f_varint(6, 200)) for code, t in srt.items())
            dev.message(1, 8, cfgmsg); time.sleep(0.8)
        _prot(dev, False); protected = False; time.sleep(0.2)
        if _hb(dev) != 0: return {'ok': False, 'error': 'device did not return to NORMAL'}
        ok, pf2, cfg2 = _verify_after(dev, unions, srt)
        if ok:
            try:
                _mm, _tt, _ff = _mem_state(dev)
                _save_union_cache(unions, _tt, _ff)
            except Exception: pass
        return {'ok': ok, 'error': None if ok else 'readback mismatch'}
    finally:
        if protected:
            try: _prot(dev, False); time.sleep(0.2)
            except Exception: pass

def _srt_map(snap):
    srt = {}
    for k in snap['keys']:
        if any(z['kind'] == 'rapid_trigger' for z in k['zones']):
            if k.get('threshold') is not None: srt[k['code']] = k['threshold']
    return srt

def pressure_set_key(key, zones, port=None):
    """Replace the union for `key` with KeyMacro zones (full 0..1, contiguous).
    zones: [{'start':0.0,'end':0.5,'out':code}, ...] (1..3 zones)"""
    import nml_api as A
    if not zones: return {'ok': False, 'error': 'no zones'}
    if len(zones) > 3: return {'ok': False, 'error': 'at most 3 zones per key'}
    for i, z in enumerate(zones):
        if abs(float(z['start']) - (0.0 if i == 0 else float(zones[i-1]['end']))) > 1e-6:
            return {'ok': False, 'error': 'zones must be contiguous starting at 0'}
    if abs(float(zones[-1]['end']) - 1.0) > 1e-6: return {'ok': False, 'error': 'last zone must end at 1.0'}
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''
            cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            newu = build_keymacro_union(key, zones)
            out = [u for u in unions if _union_key(u) != key]
            out.append(newu)
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def pressure_remove_key(key, port=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()


def build_pressure_toggle_union(key, lock_percent, opts=None):
    """Pressure Toggle (压力自锁): wire-normalized like official BuildProfilePayloads:
    ZoneEnd=lock/100, PressureToggle{LockForceZone=0(omitted), UnlockForceZone=255, HidKeyCode=key}."""
    pt = f_varint(2, 255) + f_varint(3, key)
    action = f_varint(1, 1338) + f_bytes(10, pt)
    z = zone_bytes(0.0, lock_percent / 100.0, action, opts)
    return union_bytes(key, [z])

def pressure_set_toggle(key, lock_percent, port=None, opts=None):
    import nml_api as A
    lock_percent = int(lock_percent)
    if not (11 <= lock_percent <= 100): return {'ok': False, 'error': 'lock percentage 11..100 required'}
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [build_pressure_toggle_union(key, lock_percent, opts)]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def _macro_event_bytes(step):
    typ = step.get('type')
    if typ == 'delay':
        return f_varint(3, int(step['ms']))
    code = int(step['code']); st = bool(step.get('set'))
    btn = f_bytes(1, b'') + f_varint(2, code) + (f_varint(3, 1) if st else b'')
    return f_bytes(2, btn)

def build_macro_union(key, steps, action_id=None):
    """Single full-range zone with a KeyMacro sequence (EnterEvents = steps, ExitEvents empty)."""
    if action_id is None: action_id = 5200 + (key & 0xFFFF) * 10
    enter = b''.join(_macro_event_bytes(s) for s in steps)
    km = f_bytes(5, enter) + f_bytes(6, b'')
    action = f_varint(1, action_id) + f_bytes(3, km)
    z = field_key(2, 1) + struct.pack('<d', 1.0) + f_bytes(4, action)
    return union_bytes(key, [z])

def pressure_set_macro(key, steps, port=None):
    import nml_api as A
    if not steps: return {'ok': False, 'error': 'empty macro sequence'}
    if len(steps) > 40: return {'ok': False, 'error': 'max 40 macro events per enter sequence (firmware limit)'}
    for s in steps:
        if s.get('type') == 'delay':
            if not (0 <= int(s.get('ms', 0)) <= 60000): return {'ok': False, 'error': 'delay out of range'}
        elif s.get('type') == 'button':
            pass
        else: return {'ok': False, 'error': 'unknown step type ' + str(s.get('type'))}
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [build_macro_union(key, steps)]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def build_analog_union(key, code=4278255665, positive=True, value=100, dev_id=1, dev_type=1, opts=None):
    """AnalogMacro (field6): HIDDeviceMessage{Id, HidDeviceType} + PtHidKeyCode + DirectionPositive + KeyMacroValue."""
    hd = (f_varint(1, dev_id) if dev_id else b'') + f_varint(2, dev_type)
    am = f_bytes(1, hd) + f_varint(2, code) + (f_varint(3, 1) if positive else b'') + (f_varint(4, value) if value else b'')
    aid = 7000 + (key & 0xFFFF) * 10
    act = f_varint(1, aid) + f_bytes(6, am)
    z = zone_bytes(0.0, 1.0, act, opts)
    return union_bytes(key, [z])

def pressure_set_analog(key, code=4278255665, positive=True, value=100, dev_id=1, dev_type=1, port=None, opts=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            u = build_analog_union(key, code, positive, value, dev_id, dev_type, opts)
            out = [x for x in unions if _union_key(x) != key] + [u]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def action_gamepad(out_code, action_id):
    hd = f_varint(1, 1) + f_varint(2, 1)   # HIDDeviceMessage{Id=1, HidDeviceType=Gamepad}
    press = f_bytes(1, hd) + f_varint(2, out_code) + f_varint(3, 1)
    release = f_bytes(1, hd) + f_varint(2, out_code)
    km = f_bytes(5, f_bytes(2, press)) + f_bytes(6, f_bytes(2, release))
    return f_varint(1, action_id) + f_bytes(3, km)

def build_gamepad_union(key, out_code, opts=None):
    aid = 9000 + (key & 0xFFFF) * 10
    return union_bytes(key, [zone_bytes(0.0, 1.0, action_gamepad(int(out_code), aid), opts)])

def pressure_set_gamepad(key, out_code, port=None, opts=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [build_gamepad_union(key, out_code, opts)]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

_GP_OFFSET_PAIRS = [(26,'left-stick-up'),(4,'left-stick-left'),(22,'left-stick-down'),(7,'left-stick-right'),
    (18,'right-stick-up'),(14,'right-stick-left'),(15,'right-stick-down'),(51,'right-stick-right'),
    (20,'left-bumper'),(8,'left-trigger'),(12,'right-trigger'),(19,'right-bumper'),
    (10,'button-a'),(11,'button-b'),(5,'button-x'),(17,'button-y'),
    (27,'left-stick-button'),(54,'right-stick-button'),(42,'back'),(40,'start'),(56,'guide'),
    (82,'dpad-up'),(79,'dpad-right'),(81,'dpad-down'),(80,'dpad-left')]
_GP_ACTIONS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
    'extracted/app/data/resources/bundled/default-action-pack/keyboard/DefaultActions.json')

def gamepad_default_unions():
    """Official gamepad auto-config (WebApp mapping offsets H=458752 -> gamepad template action payloads)."""
    dd = json.load(open(_GP_ACTIONS_PATH))
    acts = {a['templateId']: a for a in dd.get('userActions', [])}
    out = []
    for off, nm in _GP_OFFSET_PAIRS:
        payload = base64.b64decode(acts['gamepad:' + nm]['payloadBase64'])
        out.append(union_bytes(458752 + off, [zone_bytes(0.0, 1.0, payload)]))
    return out

def gamepad_auto_config(port=None):
    import nml_api as A
    keys = {458778, 458774, 458756, 458759, 458765, 458766, 458767, 458764,
            458772, 458760, 458792, 458793}
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            us = _effective_unions(dev, pf)
            snap = _snap_from_unions(us, cfg, pf)
            keep = []
            for k in snap['keys']:
                if k['code'] in keys: continue
                if any(z['kind'] == 'gamepad' for z in k['zones']): continue
                keep.append(k['raw_union'])
            out = keep + gamepad_default_unions()
            srt = _srt_map(snap)
            for c in keys: srt.pop(c, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def build_release_trigger_union(key, out_key, opts=None):
    """Release trigger: on source key up, tap out_key (down+up). EnterEvents is a harmless out-key up."""
    up = {'type': 'button', 'code': int(out_key), 'set': False}
    dn = {'type': 'button', 'code': int(out_key), 'set': True}
    ev = _event_fields(5, [up])
    ex = _event_fields(6, [dn, up])
    km = ev + ex
    act = f_varint(1, 12000 + (key & 0xFFFF) * 10) + f_bytes(3, km)
    return union_bytes(key, [zone_bytes(0.0, 1.0, act, opts)])

def pressure_set_release_trigger(key, out_key, port=None, opts=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [build_release_trigger_union(key, out_key, opts)]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def _event_fields(num, steps):
    return b''.join(f_bytes(num, _macro_event_bytes(s)) for s in steps)

_LSHIFT = 458977

def build_case_union(key, letter_code, split=0.5, settling=50, exclusive=True):
    """Phone-like case: 0..split -> lowercase letter; split..1 -> Shift + letter (uppercase).
    Defaults match official multi-zone profiles: settling 50ms + ExclusiveExecution."""
    lit = int(letter_code)
    def ev(code, st): return {'type': 'button', 'code': code, 'set': st}
    lo_e = _event_fields(5, [ev(lit, True)])
    lo_x = _event_fields(6, [ev(lit, False)])
    hi_e = _event_fields(5, [ev(_LSHIFT, True), ev(lit, True)])
    hi_x = _event_fields(6, [ev(lit, False), ev(_LSHIFT, False)])
    a1 = f_varint(1, 13000 + (key & 0xFFFF) * 10) + f_bytes(3, lo_e + lo_x)
    a2 = f_varint(1, 13001 + (key & 0xFFFF) * 10) + f_bytes(3, hi_e + hi_x)
    o = {'settling': settling, 'exclusive': exclusive}
    return union_bytes(key, [zone_bytes(0.0, float(split), a1, o), zone_bytes(float(split), 1.0, a2, o)])

def pressure_set_case(key, letter_code, split=0.5, port=None):
    import nml_api as A
    if not (0.11 <= float(split) <= 0.99): return {'ok': False, 'error': 'split must be 0.11..0.99'}
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [build_case_union(key, letter_code, split)]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def build_sequence_union(key, items, opts=None):
    """Macro sequence: for each {code,gap} -> down (no delay), up + delay(gap), like official delta macros.
    items: [{'code':int,'gap':ms}, ...] ; max 40 enter events."""
    def ev(code, st, delay=None):
        btn = f_bytes(1, b'') + f_varint(2, int(code)) + (f_varint(3, 1) if st else b'')
        e = f_bytes(2, btn)
        if delay is not None: e += f_varint(3, delay)
        return e
    evs = []
    for it in items:
        c = int(it['code']); gap = int(it.get('gap', 30))
        evs.append(ev(c, True)); evs.append(ev(c, False, gap))
    if len(evs) == 0: raise ValueError('empty sequence')
    if len(evs) > 40: raise ValueError('too many macro events: %d > 40' % len(evs))
    last = int(items[-1]['code'])
    enter = b''.join(f_bytes(5, e) for e in evs)
    exit_ = f_bytes(6, ev(last, False))
    km = enter + exit_
    act = f_varint(1, 14000 + (key & 0xFFFF) * 10) + f_bytes(3, km)
    return union_bytes(key, [zone_bytes(0.0, 1.0, act, opts)])

def pressure_set_sequence(key, items, port=None, opts=None):
    import nml_api as A
    try:
        for it in items:
            if not (0 <= int(it.get('gap', 30)) <= 5000): return {'ok': False, 'error': 'gap 0..5000 ms'}
        union = build_sequence_union(key, items, opts)
    except Exception as e: return {'ok': False, 'error': repr(e)}
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf)
            snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [union]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def build_media_union(key, code, opts=None):
    """Media key (e.g. VOLUMEUP=786665, PLAYPAUSE=786637) via keyboard-device KeyMacro."""
    aid = 16000 + (key & 0xFFFF) * 10
    return union_bytes(key, [zone_bytes(0.0, 1.0, action_keymacro(int(code), aid), opts)])

def pressure_set_media(key, code, port=None, opts=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf); snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [build_media_union(key, code, opts)]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def build_mouse_union(key, code, opts=None):
    """Mouse button (HIDDeviceType=Mouse, e.g. MOUSE_BUTTON_LEFT=4278321153)."""
    hd = f_varint(1, 1) + f_varint(2, 2)
    press = f_bytes(1, hd) + f_varint(2, int(code)) + f_varint(3, 1)
    release = f_bytes(1, hd) + f_varint(2, int(code))
    km = f_bytes(5, f_bytes(2, press)) + f_bytes(6, f_bytes(2, release))
    act = f_varint(1, 17000 + (key & 0xFFFF) * 10) + f_bytes(3, km)
    return union_bytes(key, [zone_bytes(0.0, 1.0, act, opts)])

def pressure_set_mouse(key, code, port=None, opts=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf); snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [build_mouse_union(key, code, opts)]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def pressure_set_case_batch(codes=None, split=0.5, port=None):
    """Apply phone-style case union to a list of letter codes (default A-N = 14 letters, max due to 6480 blocks)."""
    import nml_api as A
    if codes is None: codes = list(range(458756, 458756 + 14))
    codes = [int(c) for c in codes]
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf); snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) not in codes] + [build_case_union(c, c, split) for c in codes]
            srt = _srt_map(snap)
            for c in codes: srt.pop(c, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def build_case_union_half(key, letter_code, split=0.5):
    """Experimental half-zone case: only split..1 -> Shift+letter. 236 blocks (vs 436). 0..split left to device default."""
    lit = int(letter_code)
    def ev(c, st): return {'type': 'button', 'code': c, 'set': st}
    hi_e = _event_fields(5, [ev(_LSHIFT, True), ev(lit, True)])
    hi_x = _event_fields(6, [ev(lit, False), ev(_LSHIFT, False)])
    act = f_varint(1, 13100 + (key & 0xFFFF) * 10) + f_bytes(3, hi_e + hi_x)
    return union_bytes(key, [zone_bytes(float(split), 1.0, act)])

def pressure_set_case_batch_half(codes=None, split=0.5, port=None):
    import nml_api as A
    if codes is None: codes = list(range(458756, 458756 + 26))
    codes = [int(c) for c in codes]
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf); snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) not in codes] + [build_case_union_half(c, c, split) for c in codes]
            srt = _srt_map(snap)
            for c in codes: srt.pop(c, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

def build_case_union_release(key, letter_code, split=0.5, settling=0, exclusive=True):
    """Release-triggered case: EnterEvents harmless (key-up); ExitEvents taps lowercase / Shift+letter by zone."""
    lit = int(letter_code)
    def ev(c, st): return {'type': 'button', 'code': c, 'set': st}
    lo_e = _event_fields(5, [ev(lit, False)])
    lo_x = _event_fields(6, [ev(lit, True), ev(lit, False)])
    hi_e = _event_fields(5, [ev(lit, False)])
    hi_x = _event_fields(6, [ev(_LSHIFT, True), ev(lit, True), ev(lit, False), ev(_LSHIFT, False)])
    a1 = f_varint(1, 13200 + (key & 0xFFFF) * 10) + f_bytes(3, lo_e + lo_x)
    a2 = f_varint(1, 13201 + (key & 0xFFFF) * 10) + f_bytes(3, hi_e + hi_x)
    o = {'settling': settling, 'exclusive': exclusive}
    return union_bytes(key, [zone_bytes(0.0, float(split), a1, o), zone_bytes(float(split), 1.0, a2, o)])

def pressure_set_case_release(key, letter_code, split=0.5, settling=0, exclusive=True, port=None):
    import nml_api as A
    if not (0.11 <= float(split) <= 0.99): return {'ok': False, 'error': 'split must be 0.11..0.99'}
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            pf = get_field(dev.request(9), 9) or b''; cfg = get_field(dev.request(8), 8)
            unions = _effective_unions(dev, pf); snap = _snap_from_unions(unions, cfg, pf)
            out = [u for u in unions if _union_key(u) != key] + [build_case_union_release(key, letter_code, split, settling, exclusive)]
            srt = _srt_map(snap); srt.pop(key, None)
            return _commit(dev, out, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()
def pressure_clear(port=None):
    import nml_rapid as R
    return R.rapid_trigger_clear(port=port)

