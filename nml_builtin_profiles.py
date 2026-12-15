#!/usr/bin/env python3
"""Official bundled default profiles (DefaultProfiles.json) — list and apply (multi-union aware)."""
import os, json, base64
from nml_core import *
import nml_pressure as P

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
    'extracted/app/data/resources/bundled/default-profile-pack/keyboard/DefaultProfiles.json')
_MEM = {2:12,3:12,4:14,5:8,6:164,7:14,8:12}

def _load():
    return json.load(open(_PATH, encoding='utf-8')).get('profiles', [])

def list_profiles():
    out = []
    for p in _load():
        try:
            b = base64.b64decode(p['confirmedPayloadBase64']); us = P.raw_unions(b)
            sn = P.parse_profile(b); kinds = {}
            for k in sn['keys']:
                for z in k['zones']: kinds[z['kind']] = kinds.get(z['kind'], 0) + 1
            out.append({'id': p['templateId'], 'name': p.get('displayName') or p['templateId'],
                        'category': p.get('category'), 'description': p.get('description') or '',
                        'unions': len(us), 'zones': sum(len(k['zones']) for k in sn['keys']),
                        'kinds': kinds, 'cost': P._blocks_cost(us, _MEM),
                        'srt': len(p.get('confirmedSrtKeyThresholds') or []),
                        'socd': len(p.get('confirmedSocdPairs') or [])})
        except Exception as e:
            out.append({'id': p.get('templateId'), 'name': p.get('displayName'), 'error': repr(e)})
    return out


def _normalize_for_device(us):
    """Apply official BuildProfilePayloads normalizations (PressureToggle, RapidTrigger)."""
    import struct
    from nml_core import decode_fields
    out = []
    for u in us:
        key = P._union_key(u); uf = decode_fields(u); newu = []
        for n, w, v in uf:
            if n == 2 and w == 2:
                zf = decode_fields(v); act_b = next((c for a, b, c in zf if a == 4), None)
                changed = False; lock = None
                if act_b:
                    af = decode_fields(act_b); naf = []
                    for a, b, c in af:
                        if a == 10:
                            tf = decode_fields(c); lock = next((x for a2, b2, x in tf if a2 == 1), 0)
                            ntf = []
                            for a2, b2, c2 in tf:
                                if a2 == 1: continue
                                if a2 == 2: c2 = 255
                                if a2 == 3: c2 = key
                                ntf.append((a2, b2, c2))
                            if not any(a2 == 2 for a2, b2, c2 in ntf): ntf.append((2, 0, 255))
                            if not any(a2 == 3 for a2, b2, c2 in ntf): ntf.append((3, 0, key))
                            naf.append((a, b, P.ctl.encode_fields(ntf))); changed = True
                        elif a == 7:
                            rf = decode_fields(c); nrf = []
                            for a2, b2, c2 in rf:
                                if a2 == 2: c2 = 0
                                if a2 == 3: c2 = key
                                nrf.append((a2, b2, c2))
                            naf.append((a, b, P.ctl.encode_fields(nrf))); changed = True
                        else: naf.append((a, b, c))
                    if changed:
                        znew = []
                        for a, b, c in zf:
                            if a == 4: c = P.ctl.encode_fields(naf)
                            elif a == 2 and b == 1 and lock is not None:
                                c = struct.unpack('<Q', struct.pack('<d', lock / 100.0))[0]
                            znew.append((a, b, c))
                        v = P.ctl.encode_fields(znew)
                newu.append((n, w, v))
            else: newu.append((n, w, v))
        out.append(P.ctl.encode_fields(newu))
    return out


def _bump_low_action_ids(us):
    """Firmware rejects KeyMacro actions with Id < 1000; give such legacy ids fresh unique ids."""
    from nml_core import decode_fields
    used = set()
    for u in us:
        for a, b, c in decode_fields(u):
            if a == 2 and b == 2:
                for x, y, z in decode_fields(c):
                    if x == 4: used.add(next((k for i, j, k in decode_fields(z) if i == 1), 0))
    nxt = 10000
    out = []
    for u in us:
        uf = decode_fields(u); nu = []
        for a, b, c in uf:
            if a == 2 and b == 2:
                zf = decode_fields(c); nz = []
                for x, y, z in zf:
                    if x == 4:
                        af = decode_fields(z); naf = []
                        for i, j, k in af:
                            if i == 1 and k < 1000:
                                while nxt in used: nxt += 1
                                k = nxt; used.add(k); nxt += 1
                            naf.append((i, j, k))
                        z = P.ctl.encode_fields(naf)
                    nz.append((x, y, z))
                c = P.ctl.encode_fields(nz)
            nu.append((a, b, c))
        out.append(P.ctl.encode_fields(nu))
    return out

def apply_profile(template_id, port=None):
    import nml_api as A, nml_socd as S
    ps = _load(); p = next((x for x in ps if x.get('templateId') == template_id), None)
    if p is None: return {'ok': False, 'error': 'unknown builtin profile: ' + str(template_id)}
    b = base64.b64decode(p['confirmedPayloadBase64']); us = P.raw_unions(b)
    us = _normalize_for_device(us)
    us = _bump_low_action_ids(us)
    srt = {int(x['ptHidKeyCode']): int(x['keyDownThreshold']) for x in (p.get('confirmedSrtKeyThresholds') or [])}
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            r = P._commit(dev, us, srt)
        except Exception as e: return {'ok': False, 'error': repr(e)}
        finally: dev.close()
    socd_res = []
    if r.get('ok'):
        for sp in (p.get('confirmedSocdPairs') or []):
            rr = S.socd_set(int(sp['primaryKeyCode']), int(sp['secondaryKeyCode']), int(sp['strategy']), True,
                            sp.get('priorityKeyCode') if sp.get('priorityKeyCode') is not None else None, port=port)
            socd_res.append(rr)
    ok = bool(r.get('ok')) and all(x.get('ok') for x in socd_res)
    return {'ok': ok, 'id': template_id, 'name': p.get('displayName'), 'unions': len(us), 'srt': len(srt),
            'socd': socd_res, 'error': r.get('error')}
