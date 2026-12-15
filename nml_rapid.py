#!/usr/bin/env python3
"""Rapid Trigger (S-RT) profile support for the NML Force 95.

Validated protocol recipe:
  protection on (DeviceControl.ProfileApply enabled -> heartbeat ForceCancel)
  -> SET Profile{Id:0, Name:'Default'} (reset)
  -> for each RT key: SET Profile{Name, Id, one KeyForceZonesUnion with a full 0..1 zone}
  -> SET KeyConfigurationMessage patch with SRT KeyDownThreshold (x100) + KeyUp=200
  -> protection off (heartbeat Normal)
"""
import struct, time
from nml_core import *
import force95ctl as ctl

PROFILE_NAME = 'Force95 Mac RT'
PROFILE_ID = 424242
RT_ACTION_ID = 1337

def _u(fs, n, d=0):
    for a, b, c in fs:
        if a == n and b == 0: return c
    return d

def _dbl(bits): return struct.unpack('<d', bits.to_bytes(8, 'little'))[0]

def build_union(key, delta_down=5, delta_up=5):
    rt = f_varint(1, delta_down) + f_varint(3, key) + f_varint(4, delta_up)
    action = f_varint(1, RT_ACTION_ID) + f_bytes(7, rt)
    zone = field_key(2, 1) + struct.pack('<d', 1.0) + f_bytes(4, action)
    return f_bytes(2, zone) + f_varint(4, key)

def build_profile_message(key, delta_down=5, delta_up=5):
    return (f_bytes(1, PROFILE_NAME.encode('utf-8')) + f_varint(2, PROFILE_ID) +
            f_bytes(3, build_union(key, delta_down, delta_up)))

def parse_unions(pf):
    """Return list of union dicts from a ProfileMessage payload."""
    out = []
    for n, w, v in decode_fields(pf):
        if n != 3 or w != 2: continue
        uf = decode_fields(v); key = _u(uf, 4)
        zones = []
        for a, b, c in uf:
            if a != 2 or b != 2: continue
            zf = decode_fields(c)
            zs = next((_dbl(x) for n2, w2, x in zf if n2 == 1 and w2 == 1), 0.0)
            ze = next((_dbl(x) for n2, w2, x in zf if n2 == 2 and w2 == 1), 0.0)
            act = next((x for n2, w2, x in zf if n2 == 4 and w2 == 2), b'')
            af = decode_fields(act) if act else []
            aid = _u(af, 1) if af else 0
            rtb = next((x for n2, w2, x in af if n2 == 7 and w2 == 2), None)
            rt = None
            if rtb is not None:
                rf = decode_fields(rtb)
                rt = {'down': _u(rf, 1), 'velocity': _u(rf, 2), 'key': _u(rf, 3), 'up': _u(rf, 4)}
            zones.append({'start': zs, 'end': ze, 'action_id': aid, 'rt': rt})
        out.append({'key': key, 'zones': zones})
    return out

def parse_snapshot(pf, cfg):
    kc = ctl.parse_key_config(cfg)
    th = {k['code']: k for k in kc['keys']}
    unions = parse_unions(pf)
    name = (get_field(pf, 1) or b'').decode('utf-8', 'replace') if pf else ''
    pid = get_field(pf, 2) or 0
    items = []; has_other = False
    for u in unions:
        rtz = [z for z in u['zones'] if z['rt'] is not None]
        if not rtz or any(z['rt'] is None for z in u['zones']):
            has_other = True; continue
        z = rtz[0]; q = th.get(u['key']); td = (q['down'] or 0) // 100 if q and q['down'] is not None else None
        items.append({'code': u['key'], 'label': '', 'threshold': td,
                      'delta_down': z['rt']['down'], 'delta_up': z['rt']['up'],
                      'zone_start': z['start'], 'zone_end': z['end'], 'action_id': z['action_id'],
                      'zone_count': len(u['zones'])})
    return {'profile_name': name, 'profile_id': pid, 'keys': items, 'has_other': has_other,
            'raw_len': len(pf)}

def _hb(dev):
    hf = decode_fields(get_field(dev.request(6), 6) or b'')
    return _u(hf, 2)

def _prot(dev, on):
    dev.message(1, 50, f_bytes(3, f_varint(1, 1 if on else 0)))

def rapid_trigger_snapshot(port=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            import nml_pressure as P
            pf = get_field(dev.request(9), 9) or b''
            cfg = get_field(dev.request(8), 8)
            us = P._effective_unions(dev, pf)
            src = b''.join(f_bytes(3, u) for u in us) if len(us) != len([1 for n,w,v in decode_fields(pf) if n==3 and w==2]) else pf
            snap = parse_snapshot(src, cfg)
        finally:
            dev.close()
    try:
        from nml_api import key_label
        for it in snap['keys']: it['label'] = key_label(it['code'])
    except Exception: pass
    return snap

def rapid_trigger_apply(items, port=None):
    """Replace the rapid-trigger union set; keep non-RT unions; full list for RT items.
    items: [{'code':int,'threshold':11..100,'delta_down':1..50,'delta_up':1..50}]"""
    import nml_api as A
    import nml_pressure as P
    clean = []; seen = set()
    for it in items:
        code = int(it['code']); threshold = int(it['threshold'])
        dd = int(it.get('delta_down', 5)); du = int(it.get('delta_up', 5))
        if code in seen: return {'ok': False, 'error': 'duplicate key 0x%08X' % code}
        seen.add(code)
        if not (11 <= threshold <= 100): return {'ok': False, 'error': 'threshold 11..100 required'}
        if not (1 <= dd <= 50 and 1 <= du <= 50): return {'ok': False, 'error': 'delta_down/up must be 1..50'}
        clean.append({'code': code, 'threshold': threshold, 'delta_down': dd, 'delta_up': du})
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            if _hb(dev) != 0: return {'ok': False, 'error': 'device status is not NORMAL'}
            pf0 = get_field(dev.request(9), 9) or b''
            cfg0 = get_field(dev.request(8), 8)
            us0 = P._effective_unions(dev, pf0)
            ps0 = P._snap_from_unions(us0, cfg0, pf0)
            keep = []; has_other = False
            for k in ps0['keys']:
                isrt = bool(k['zones']) and all(z['kind'] == 'rapid_trigger' for z in k['zones'])
                if not isrt:
                    has_other = True; keep.append(k['raw_union'])
            out = keep + [build_union(it['code'], it['delta_down'], it['delta_up']) for it in clean]
            srt = {it['code']: it['threshold'] for it in clean}
            r = P._commit(dev, out, srt)
            if not r.get('ok'): return {'ok': False, 'error': r.get('error'), 'keys': [], 'has_other': has_other}
            cfg2 = get_field(dev.request(8), 8)
            snap2 = parse_snapshot(b''.join(f_bytes(3, u) for u in out), cfg2)
            try:
                from nml_api import key_label
                for it2 in snap2['keys']: it2['label'] = key_label(it2['code'])
            except Exception: pass
            return {'ok': True, 'keys': sorted(snap2['keys'], key=lambda x: x['code']), 'has_other': snap2['has_other']}
        except Exception as e:
            return {'ok': False, 'error': repr(e)}
        finally:
            try: dev.close()
            except Exception: pass

def rapid_trigger_clear(port=None):
    """Reset the profile (official protection sequence) -> removes rapid-trigger configs."""
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port); protected = False
        try:
            dev.handshake()
            _prot(dev, True); protected = True; time.sleep(0.2)
            if _hb(dev) != 1: return {'ok': False, 'error': 'protection did not enter ForceCancel'}
            dev.message(1, 9, f_bytes(1, b'Default')); time.sleep(0.2)
            _prot(dev, False); protected = False; time.sleep(0.2)
            if _hb(dev) != 0: return {'ok': False, 'error': 'not NORMAL after clear'}
            pf = get_field(dev.request(9), 9) or b''
            return {'ok': len(pf) == 0, 'raw_len': len(pf), 'error': None if len(pf) == 0 else 'profile not empty after clear'}
        except Exception as e:
            return {'ok': False, 'error': repr(e)}
        finally:
            if protected:
                try: _prot(dev, False); time.sleep(0.2)
                except Exception: pass
            try: dev.close()
            except Exception: pass

