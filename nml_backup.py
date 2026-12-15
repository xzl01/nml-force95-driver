#!/usr/bin/env python3
"""Settings backup / restore for the NML Force 95 (community macOS driver)."""
import base64, time
from nml_core import *
import force95ctl as ctl

SCHEMA = 'nml-force95-mac.settings-backup.v1'

def _b64(b): return base64.b64encode(bytes(b)).decode('ascii')
def _unb64(s): return base64.b64decode(s or '')

def export_settings(port=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            kc = get_field(dev.request(8), 8) or b''
            cal = get_field(dev.request(15), 15) or b''
            pf = get_field(dev.request(9), 9) or b''
            import nml_pressure as P
            us = P._effective_unions(dev, pf)
            if len(us) != len(P.raw_unions(pf)):
                nm = get_field(pf, 1) or b''; pid = get_field(pf, 2) or 0
                pf = (f_bytes(1, nm) if nm else b'') + (f_varint(2, pid) if pid else b'') + b''.join(f_bytes(3, u) for u in us)
            lamp = get_field(dev.request(48), 48) or b''
        finally: dev.close()
    return {'schema': SCHEMA, 'created': time.strftime('%Y-%m-%dT%H:%M:%S'),
            'keyconfig_b64': _b64(kc), 'calibration_b64': _b64(cal),
            'profile_b64': _b64(pf), 'lamp_state_b64': _b64(lamp),
            'notes': 'NML Force 95 macOS driver settings backup (unofficial)'}

def import_settings(doc, port=None):
    import nml_api as A, nml_pressure as P
    if not isinstance(doc, dict) or doc.get('schema') != SCHEMA:
        return {'ok': False, 'error': 'bad schema (expected %s)' % SCHEMA}
    steps = []; ok_all = True
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            # 1) KeyConfiguration (thresholds + mode)
            if doc.get('keyconfig_b64'):
                raw = _unb64(doc['keyconfig_b64'])
                dev.message(1, 8, raw); time.sleep(1.2)
                got = get_field(dev.request(8), 8) or b''
                good = (got == raw); ok_all &= good
                steps.append({'step': 'keyconfig', 'ok': good, 'bytes': len(raw)})
            # 2) Calibration table (device may briefly stop responding -> reconnect readback)
            if doc.get('calibration_b64'):
                raw = _unb64(doc['calibration_b64'])
                dev.message(1, 15, raw); time.sleep(2.0)
                try:
                    got = get_field(dev.request(15), 15) or b''
                except TimeoutError:
                    try: dev.close()
                    except Exception: pass
                    time.sleep(0.5)
                    dev = NmlDevice(port=port); dev.handshake()
                    got = get_field(dev.request(15, timeout=3.0), 15) or b''
                good = (got == raw); ok_all &= good
                steps.append({'step': 'calibration', 'ok': good, 'bytes': len(raw)})
            # 3) Profile (all unions; GetProfile only shows the first, so the saved profile is synthetic full union list)
            if doc.get('profile_b64'):
                pf = _unb64(doc['profile_b64'])
                unions = P.raw_unions(pf)
                if len(unions) == 0:
                    steps.append({'step': 'profile', 'ok': True, 'note': 'empty'})
                else:
                    sn = P.parse_profile(pf, get_field(dev.request(8), 8))
                    srt = {}
                    for k in sn['keys']:
                        if any(z['kind'] == 'rapid_trigger' for z in k['zones']) and k.get('threshold') is not None:
                            srt[k['code']] = k['threshold']
                    r = P._commit(dev, unions, srt)
                    good = bool(r.get('ok')); ok_all &= good
                    steps.append({'step': 'profile', 'ok': good, 'error': r.get('error'), 'unions': len(unions)})
        except Exception as e:
            return {'ok': False, 'error': repr(e), 'steps': steps}
        finally:
            try: dev.close()
            except Exception: pass
    # 4) Lamp state (uses its own lock cycle via light_apply)
    if doc.get('lamp_state_b64'):
        try:
            st = A._parse_light(_unb64(doc['lamp_state_b64']))
            r = A.light_apply('set', mode=st['mode'], brightness=st['brightness'], rgb=st['rgb'], store=True)
            good = bool(r.get('ok')); ok_all &= good
            steps.append({'step': 'light', 'ok': good, 'mode': st['mode']})
        except Exception as e:
            ok_all = False; steps.append({'step': 'light', 'ok': False, 'error': repr(e)})
    return {'ok': ok_all, 'steps': steps}

