#!/usr/bin/env python3
"""High-level service layer for NML Force 95 (shared by the web and Tk drivers)."""
import json, os, threading, time, math, statistics
from nml_core import *
import force95ctl as ctl

DEVICE_LOCK = threading.Lock()
DEVICE_STATUS = ctl.DEVICE_STATUS
OWNER_NAMES = ['None', 'Host', 'Profile', 'Local', 'Test', 'Sleep']
MODE_NAMES = ['OFF', 'STATIC', 'BREATHING', 'NEON', 'WAVE', 'RIPPLE', 'RAIN', 'SNAKE', 'FOLLOW', 'FORCE', 'LASER', 'LINEAR_WAVE', 'CUSTOM', 'MUSIC']
ROLE_NAMES = ['KeyRgb', 'Backlight']

HID_NAMES = {}
for _i, _ch in enumerate('ABCDEFGHIJKLMNOPQRSTUVWXYZ'): HID_NAMES[0x04 + _i] = _ch
for _i, _ch in enumerate('1234567890'): HID_NAMES[0x1E + _i] = _ch
HID_NAMES.update({
    0x28: 'Enter', 0x29: 'Esc', 0x2A: 'Backspace', 0x2B: 'Tab', 0x2C: 'Space',
    0x2D: '-', 0x2E: '=', 0x2F: '[', 0x30: ']', 0x31: '\\', 0x32: '#', 0x33: ';',
    0x34: "'", 0x35: '`', 0x36: ',', 0x37: '.', 0x38: '/', 0x39: 'CapsLock',
    0x3A: 'F1', 0x3B: 'F2', 0x3C: 'F3', 0x3D: 'F4', 0x3E: 'F5', 0x3F: 'F6',
    0x40: 'F7', 0x41: 'F8', 0x42: 'F9', 0x43: 'F10', 0x44: 'F11', 0x45: 'F12',
    0x46: 'PrintScreen', 0x47: 'ScrollLock', 0x48: 'Pause', 0x49: 'Insert', 0x4A: 'Home',
    0x4B: 'PageUp', 0x4C: 'Delete', 0x4D: 'End', 0x4E: 'PageDown', 0x4F: 'Right',
    0x50: 'Left', 0x51: 'Down', 0x52: 'Up', 0x53: 'NumLock', 0x54: 'KP /', 0x55: 'KP *',
    0x56: 'KP -', 0x57: 'KP +', 0x58: 'KP Enter', 0x59: 'KP 1', 0x5A: 'KP 2', 0x5B: 'KP 3',
    0x5C: 'KP 4', 0x5D: 'KP 5', 0x5E: 'KP 6', 0x5F: 'KP 7', 0x60: 'KP 8', 0x61: 'KP 9',
    0x62: 'KP 0', 0x63: 'KP .', 0x64: 'NonUS \\', 0x65: 'App', 0x66: 'Power',
    0xE0: 'LeftCtrl', 0xE1: 'LeftShift', 0xE2: 'LeftAlt', 0xE3: 'LeftGUI',
    0xE4: 'RightCtrl', 0xE5: 'RightShift', 0xE6: 'RightAlt', 0xE7: 'RightGUI',
})

def key_label(code):
    if (code >> 16) == 0x0007:
        nm = HID_NAMES.get(code & 0xFFFF)
        if nm: return nm
    if code == 0xFF0000FF: return 'Special'
    return '0x%08X' % code

def _u(fs, n, d=0):
    for a, b, c in fs:
        if a == n and b == 0: return c
    return d

def _hex(rgb): return '#%06x' % (rgb & 0xFFFFFF)
def _rgb(s):
    if isinstance(s, int): return s & 0xFFFFFF
    s = str(s).strip()
    if s.startswith('#'): s = s[1:]
    return int(s, 16) & 0xFFFFFF

# ---------------------------------------------------------------- device info

def _device_info(hs):
    return ctl.device_from_sub(get_field(hs, 3) or b'')

def status_snapshot(port=None):
    try:
        with DEVICE_LOCK:
            dev = NmlDevice(port=port)
            try:
                hs = dev.handshake()
                info = _device_info(hs)
                hf = decode_fields(get_field(dev.request(6), 6) or b'')
                st = _u(hf, 2); timeout = _u(hf, 1)
                sf = decode_fields(get_field(dev.request(5), 5) or b'')
                kf = decode_fields(get_field(dev.request(13), 13) or b'')
            finally:
                dev.close()
        return {'connected': True, 'port': port or find_force_port(), 'device': info,
                'heartbeat': {'timeout_ms': timeout, 'status': DEVICE_STATUS[st] if st < len(DEVICE_STATUS) else str(st)},
                'intervals': {'sensor_ms': _u(sf, 1), 'keydata_ms': _u(kf, 1)}}
    except Exception as e:
        return {'connected': False, 'error': str(e), 'port': port or find_force_port()}

# ---------------------------------------------------------------- thresholds

def threshold_snapshot(port=None):
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            cfg = get_field(dev.request(8), 8)
            kc = ctl.parse_key_config(cfg)
        finally:
            dev.close()
    keys = []
    for k in kc['keys']:
        keys.append({'code': k['code'], 'label': key_label(k['code']), 'sensors': k['sensors'],
                     'down': (k['down'] or 0) // 100 if k['down'] is not None else None,
                     'up': (k['up'] or 0) // 100 if k['up'] is not None else None,
                     'down_fw': k['down'], 'up_fw': k['up']})
    return {'name': kc['name'], 'version': list(kc['version']), 'mode': kc['mode'], 'keys': keys}

def set_threshold(code, value, port=None):
    value = int(value); code = int(code)
    if not (11 <= value <= 100): raise ValueError('threshold must be 11..100')
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            cfg = get_field(dev.request(8), 8)
            kc = ctl.parse_key_config(cfg)
            hit = next((k for k in kc['keys'] if k['code'] == code), None)
            if hit is None: raise ValueError('key not found: 0x%08X' % code)
            old = (hit['down'] or 0) // 100 if hit['down'] is not None else None
            new_entry = ctl.set_key_threshold(hit, value)
            f = decode_fields(cfg); buf = bytearray(); done = False
            for fn, wt, val in f:
                if fn == 1 and wt == 2 and val == hit['raw'] and not done:
                    val = new_entry; done = True
                buf += field_key(fn, wt) + (varint(val) if wt == 0 else varint(len(val)) + val if wt == 2 else val.to_bytes(4 if wt == 5 else 8, 'little'))
            dev.message(1, 8, bytes(buf))
            time.sleep(1.2)
            back = ctl.parse_key_config(get_field(dev.request(8), 8))
        finally:
            dev.close()
    h2 = next(k for k in back['keys'] if k['code'] == code)
    ok = (h2['down'] == value * 100 and h2['up'] == 200)
    return {'ok': ok, 'code': code, 'label': key_label(code), 'before': old, 'after': (h2['down'] or 0) // 100,
            'after_fw': h2['down'], 'up': (h2['up'] or 0) // 100}

def device_capabilities(port=None):
    """Read HID/scan/input state+support (16-21). Only HidDeviceSupport is fully decoded."""
    HN = {0:'keyboard',1:'gamepad',2:'mouse',3:'trackpad',4:'haptic'}
    with DEVICE_LOCK:
        dev = NmlDevice(port=port); raw = {}
        try:
            dev.handshake()
            for f in (16,17,18,19,20,21):
                try: raw[f] = get_field(dev.request(f, timeout=1.5), f) or b''
                except Exception: raw[f] = None
        finally: dev.close()
    def htype(hd):
        hf = decode_fields(hd) if hd else []
        return HN.get(next((x for a2,b2,x in hf if a2==2), 0), '?')
    out = {'hid_support': [], 'hid_state': None, 'raw_hex': {}}
    m17 = raw.get(17) or b''
    for n,w,v in decode_fields(m17):
        if n == 1:
            f = decode_fields(v); hd = next((x for a2,b2,x in f if a2==1), b'')
            out['hid_support'].append({'type': htype(hd), 'reporting': bool(next((x for a2,b2,x in f if a2==2), 0))})
    if raw.get(16):
        f = decode_fields(raw[16]); hd = next((x for a2,b2,x in f if a2==1), b'')
        out['hid_state'] = {'type': htype(hd), 'reporting': bool(next((x for a2,b2,x in f if a2==2), 0))}
    for f in (18,19,20,21):
        out['raw_hex'][str(f)] = raw[f].hex() if raw[f] is not None else None
    return out

def vibration_test(enable=1, duty=30, frequency=100, duration=100, port=None):
    """MotorControlMessage(41) — SET only (GET returns 'not supported'). Short vibration test."""
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            body = (f_varint(1, 1 if enable else 0) + f_varint(2, int(duty)) +
                    f_varint(3, int(frequency)) + f_varint(4, int(duration)))
            dev.message(1, 41, body)
            time.sleep(0.25); dev._pump(0.3)
            errs = []
            for m in dev.other_messages[:5]:
                if pt_type(m) == 3: errs.append(m)
            return {'ok': not errs, 'sent': {'enable': bool(enable), 'duty': duty, 'frequency': frequency, 'duration': duration},
                    'error': None if not errs else 'device error response'}
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()

_ACTION_LIB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
    'extracted/app/data/resources/bundled/default-action-pack/keyboard/DefaultActions.json')

def action_library():
    """Read-only official built-in action library (DefaultActions.json, no device needed)."""
    d = json.load(open(_ACTION_LIB_PATH, encoding='utf-8'))
    acts = []
    for x in d.get('userActions', []):
        acts.append({'id': x.get('templateId'), 'name': x.get('displayName') or x.get('templateId'),
                     'category': x.get('category') or '', 'description': x.get('description') or '',
                     'source': x.get('sourcePackage') or ''})
    cats = sorted(set(x['category'] for x in acts))
    return {'count': len(acts), 'categories': cats, 'actions': acts}


def profile_memory_snapshot(port=None):
    """ProfileMemory capacity: total/free/used blocks + per-element block costs."""
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            mf = decode_fields(get_field(dev.request(28), 28) or b'')
            cf = decode_fields(get_field(dev.request(29), 29) or b'')
        finally: dev.close()
    names = {1:'total',2:'union',3:'zone',4:'rapid_trigger',5:'analog_input',6:'keymacro',7:'analog_event',8:'binary_event'}
    blocks = {names[n]: v for n, w, v in mf if n in names and isinstance(v, int)}
    total = _u(cf, 1); free = _u(cf, 2)
    return {'total': total, 'free': free, 'used': total - free, 'blocks': blocks}


def set_all_thresholds(value, port=None):
    """Set every key's down threshold to `value` (11..100) in one KeyConfiguration SET, then read back."""
    value = int(value)
    if not (11 <= value <= 100): raise ValueError('threshold 11..100 required')
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            cfg = get_field(dev.request(8), 8)
            kc = ctl.parse_key_config(cfg)
            f = decode_fields(cfg); out = bytearray(); nkeys = 0
            for fn, wt, val in f:
                if fn == 1 and wt == 2:
                    ef = decode_fields(val); ne = []; has5 = has6 = False; nkeys += 1
                    for a, b, c in ef:
                        if a == 5 and b == 0: c = value * 100; has5 = True
                        if a == 6 and b == 0: c = 200; has6 = True
                        ne.append((a, b, c))
                    if not has5: ne.append((5, 0, value * 100))
                    if not has6: ne.append((6, 0, 200))
                    val = ctl.encode_fields(ne)
                out += field_key(fn, wt) + (varint(val) if wt == 0 else varint(len(val)) + val if wt == 2 else val.to_bytes(4 if wt == 5 else 8, 'little'))
            dev.message(1, 8, bytes(out)); time.sleep(1.2)
            kc2 = ctl.parse_key_config(get_field(dev.request(8), 8))
            downs = sorted(set((k['down'] or 0) // 100 for k in kc2['keys']))
            return {'ok': downs == [value] and len(kc2['keys']) == nkeys, 'count': nkeys, 'downs': downs, 'value': value}
        finally: dev.close()

def set_threshold_mode(mode, port=None):
    """Switch the device KeyConfiguration Mode: 0 Normal / 1 Berserk (values unchanged)."""
    mode = int(mode)
    if mode not in (0, 1): raise ValueError('mode must be 0 (Normal) or 1 (Berserk)')
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            cfg = get_field(dev.request(8), 8)
            kc = ctl.parse_key_config(cfg)
            cur = kc['mode']
            if cur == mode: return {'ok': True, 'mode': mode, 'changed': False}
            f = decode_fields(cfg); out = bytearray(); found = False
            for fn, wt, val in f:
                if fn == 6 and wt == 0: val = mode; found = True
                out += field_key(fn, wt) + (varint(val) if wt == 0 else varint(len(val)) + val if wt == 2 else val.to_bytes(4 if wt == 5 else 8, 'little'))
            if not found: out += f_varint(6, mode)
            dev.message(1, 8, bytes(out)); time.sleep(1.2)
            kc2 = ctl.parse_key_config(get_field(dev.request(8), 8))
            return {'ok': kc2['mode'] == mode, 'mode': kc2['mode'], 'changed': True,
                    'downs': sorted(set((k['down'] or 0) // 100 for k in kc2['keys']))}
        finally: dev.close()

_MODE_PRESETS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'threshold_mode_presets.json')

def _load_mode_presets():
    try: return json.load(open(_MODE_PRESETS_PATH))
    except Exception: return {}

def _save_mode_presets(d):
    try: json.dump(d, open(_MODE_PRESETS_PATH, 'w'))
    except Exception: pass

def threshold_mode_switch(mode, port=None):
    """Official-like per-mode threshold tables: save current mode thresholds; load target mode's
    (default Normal=20 / Berserk=11) and switch Mode in one KeyConfiguration SET."""
    mode = int(mode)
    if mode not in (0, 1): raise ValueError('mode must be 0 or 1')
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            cfg = get_field(dev.request(8), 8)
            kc = ctl.parse_key_config(cfg)
            cur = kc['mode']
            presets = _load_mode_presets()
            curd = {str(k['code']): ((k['down'] or 0) // 100) for k in kc['keys']}
            presets[str(cur)] = curd
            if cur == mode:
                _save_mode_presets(presets)
                return {'ok': True, 'mode': cur, 'changed': False, 'downs': sorted(set(curd.values()))}
            target = presets.get(str(mode))
            if not target: target = {str(k['code']): (20 if mode == 0 else 11) for k in kc['keys']}
            target = {int(k): int(v) for k, v in target.items()}
            f = decode_fields(cfg); out = bytearray(); found = False
            for fn, wt, val in f:
                if fn == 6 and wt == 0: val = mode; found = True
                if fn == 1 and wt == 2:
                    ef = decode_fields(val); code = next((x for a2, b2, x in ef if a2 == 1), 0)
                    want = target.get(code)
                    ne = []
                    for a2, b2, c2 in ef:
                        if a2 == 5 and b2 == 0 and want is not None: c2 = want * 100
                        if a2 == 6 and b2 == 0: c2 = 200
                        ne.append((a2, b2, c2))
                    val = ctl.encode_fields(ne)
                out += field_key(fn, wt) + (varint(val) if wt == 0 else varint(len(val)) + val if wt == 2 else val.to_bytes(4 if wt == 5 else 8, 'little'))
            if not found: out += f_varint(6, mode)
            dev.message(1, 8, bytes(out)); time.sleep(1.2)
            kc2 = ctl.parse_key_config(get_field(dev.request(8), 8))
            got = {k['code']: (k['down'] or 0) // 100 for k in kc2['keys']}
            ok = kc2['mode'] == mode and all(got.get(c) == v for c, v in target.items())
            if ok:
                presets[str(mode)] = {str(c): v for c, v in got.items()}
                _save_mode_presets(presets)
            return {'ok': ok, 'mode': kc2['mode'], 'changed': True, 'downs': sorted(set(got.values()))}
        finally: dev.close()

def light_frame(colors, owner_id=1, lease_ms=5000, port=None):
    """Set a custom 13-LED 'live' frame (LampArrayFrame field45) after Host owner lease (field46).
    colors: list of 13 ints (0xRRGGBB) or hex strings. Verifies last-frame-id readback."""
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            st = get_field(dev.request(48), 48) or b''
            last = _u(decode_fields(st), 4) or 0
            fid = last + 1
            rgb = []
            for i in range(13):
                c = colors[i] if i < len(colors) else 0
                if isinstance(c, str): c = int(c.lstrip('#'), 16)
                rgb.append(int(c) & 0xFFFFFF)
            dev.message(1, 46, f_varint(1, 1) + f_varint(2, owner_id) + f_varint(3, lease_ms))
            time.sleep(0.1)
            sel = f_varint(1, 1) + f_varint(2, 1)  # Target=Role, Role=Backlight
            cols = b''.join(f_bytes(2, f_varint(1, i) + f_varint(2, c) + f_varint(3, 255)) for i, c in enumerate(rgb))
            fr = f_bytes(1, sel) + cols + f_varint(3, 255) + f_varint(6, fid) + f_varint(9, 1) + f_varint(10, owner_id)
            dev.message(1, 45, fr); time.sleep(0.15)
            st2 = get_field(dev.request(48), 48) or b''
            off = decode_fields(st2)
            last2 = _u(off, 4)
            owner2 = _u(off, 1)
            return {'ok': last2 == fid, 'frame_id': fid, 'last_frame_id': last2, 'owner': owner2, 'colors': rgb}
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()


# ---------------------------------------------------------------- lighting

def _parse_light(st):
    sf = decode_fields(st); owner = _u(sf, 1)
    p = get_field(st, 6) or b''; pf = decode_fields(p)
    sel = get_field(p, 7) or b''; sef = decode_fields(sel)
    mode = _u(pf, 3); rgb = get_field(p, 4); brightness = _u(pf, 6)
    return {'owner': owner, 'owner_name': OWNER_NAMES[owner] if owner < len(OWNER_NAMES) else str(owner),
            'name': (get_field(p, 1) or b'').decode('utf-8', 'replace'), 'id': _u(pf, 2),
            'mode': mode, 'mode_name': MODE_NAMES[mode] if mode < len(MODE_NAMES) else str(mode),
            'rgb': _hex(rgb or 0), 'speed': _u(pf, 5), 'brightness': brightness, 'effect_param': _u(pf, 8),
            'selector_target': _u(sef, 1), 'role': _u(sef, 2),
            'role_name': ROLE_NAMES[_u(sef, 2)] if _u(sef, 2) < 2 else str(_u(sef, 2))}

def _capabilities(dev):
    cf = decode_fields(get_field(dev.request(47), 47) or b'')
    return {'led_count': _u(cf, 1), 'key_rgb_count': _u(cf, 2), 'backlight_count': _u(cf, 3),
            'max_colors_per_frame': _u(cf, 4), 'max_frame_bytes': _u(cf, 5),
            'min_update_interval_ms': _u(cf, 6), 'supports_fragments': bool(_u(cf, 7)),
            'supports_owner_lease': bool(_u(cf, 8))}

def light_snapshot(port=None):
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            st = get_field(dev.request(48), 48) or b''
            cap = _capabilities(dev)
        finally:
            dev.close()
    return {'state': _parse_light(st), 'capabilities': cap}

def _light_profile_body(cur, mode, brightness, rgb):
    # mode 0 must be present explicitly, otherwise it is indistinguishable from 'unspecified'
    body = b''
    if cur.get('name'): body += f_bytes(1, cur['name'].encode('utf-8'))
    body += f_varint(2, cur.get('id') or 1)
    body += f_varint(3, mode)
    if rgb is not None: body += f_varint(4, rgb & 0xFFFFFF)
    if cur.get('speed') is not None: body += f_varint(5, cur['speed'])
    body += f_varint(6, brightness)
    if cur.get('effect_param'): body += f_varint(8, cur['effect_param'])
    body += f_bytes(7, f_varint(1, 1) + f_varint(2, 1))  # Target=ROLE, Role=BACKLIGHT
    return body

def light_apply(action, brightness=None, rgb=None, store=True, port=None, mode=None, speed=None, effect_param=None):
    """action: 'off' | 'on' (static) | 'brightness' (keep mode) | 'set' (explicit mode 0..13, optional speed)."""
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            st = get_field(dev.request(48), 48) or b''
            cur = _parse_light(st)['profile'] if False else _parse_light(st)
            # _parse_light returns a flat dict; keep it simple
            state = cur
            if speed is not None: state['speed'] = int(speed)
            if effect_param is not None: state['effect_param'] = int(effect_param)
            if action == 'off':
                mode = 0; br = 0; col = int(state['rgb'].lstrip('#'), 16)
            elif action == 'on':
                mode = 1; br = int(brightness) if brightness is not None else (state['brightness'] or 51); col = _rgb(rgb) if rgb is not None else int(state['rgb'].lstrip('#'), 16)
            elif action == 'brightness':
                mode = state['mode'] if state['mode'] != 0 else 1
                br = int(brightness if brightness is not None else state['brightness'])
                col = _rgb(rgb) if rgb is not None else int(state['rgb'].lstrip('#'), 16)
                if mode == 0: mode = 1
            elif action == 'set':
                mode = int(mode) if mode is not None else state['mode']
                if not (0 <= mode <= 13): raise ValueError('mode 0..13')
                br = int(brightness if brightness is not None else state['brightness'])
                col = _rgb(rgb) if rgb is not None else int(state['rgb'].lstrip('#'), 16)
                if mode == 0: br = 0
            else: raise ValueError('unknown action ' + str(action))
            br = max(0, min(255, br))
            body = _light_profile_body(state, mode, br, col)
            dev.message(1, 44, body)
            time.sleep(0.15)
            st2 = get_field(dev.request(48), 48) or b''
            s2 = _parse_light(st2)
            if store:
                dev.message(1, 49, f_varint(1, 1) + f_varint(2, state.get('id') or 1))
                time.sleep(0.6)
                st2 = get_field(dev.request(48), 48) or b''
                s2 = _parse_light(st2)
        finally:
            dev.close()
    return {'ok': (s2['mode'] == mode and (mode == 0 or s2['brightness'] == br) and (speed is None or s2['speed'] == int(speed))), 'state': s2}

# ---------------------------------------------------------------- socd probe

def socd_probe(primary=458756, secondary=458759, port=None):
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            r = dev.request(42, f_varint(1, primary) + f_varint(2, secondary))
        finally:
            dev.close()
    if pt_type(r) == 3:
        return {'supported': False, 'error': (get_field(get_field(r, 7) or b'', 2) or b'').decode('utf-8', 'replace')}
    s = get_field(r, 42) or b''; f = decode_fields(s)
    return {'supported': True, 'enabled': bool(_u(f, 5)), 'strategy': _u(f, 3),
            'primary': _u(f, 1), 'secondary': _u(f, 2), 'priority': _u(f, 4)}

# ---------------------------------------------------------------- sensor snapshot

def capture_sensor(port=None, duration=0.3):
    with DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            orig = _u(decode_fields(get_field(dev.request(5), 5) or b''), 1)
            dev.message(1, 5, f_varint(1, 10)); time.sleep(0.05)
            dev.request(5); dev.other_messages.clear(); dev.sensor_frames.clear()
            t0 = time.time(); n = 0
            while time.time() - t0 < duration:
                dev._pump(0.02); n = len(dev.sensor_frames)
            dev.message(1, 5, f_varint(1, orig)); time.sleep(0.1); dev.request(5)
            payload = dev.sensor_frames[-1] if dev.sensor_frames else b''
        finally:
            dev.close()
    if not payload: return None
    sd = ctl.parse_sensor(payload)
    vals = sd['values']
    v16 = [v & 0xFFFF for v in vals]
    return {'count': len(vals), 'resolution': sd['resolution'], 'drive_lines': sd['drive_lines'],
            'sense_lines': sd['sense_lines'], 'scan_unit': sd['scan_unit'], 'frames': n,
            'min': min(v16) if v16 else 0, 'max': max(v16) if v16 else 0,
            'mean': round(statistics.mean(v16), 1) if v16 else 0,
            'values': v16, 'flags': [v >> 16 for v in vals]}

