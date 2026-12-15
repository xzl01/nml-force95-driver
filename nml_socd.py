#!/usr/bin/env python3
"""SOCD configuration for the NML Force 95 (SET then GET verification).

Wire: PTMessage field 42 -> SOCDConfigMessage{1 PrimaryKeyCode, 2 SecondaryKeyCode,
      3 Strategy(0 off,1 LastWin,2 FirstWin,3 Neutral,4 MaxPriority), 4 PriorityKeyCode, 5 Enabled}
GET with a pair that was never configured returns ErrorMessage code 400 'SOCD pair not found';
the device creates the pair on the first SET (verified).
"""
import time
from nml_core import *

STRATEGY_NAMES = ['Off', 'Last Win', 'First Win', 'Neutral', 'Max Priority']

def _u(fs, n, d=0):
    for a, b, c in fs:
        if a == n and b == 0: return c
    return d

def _decode_socd(sub):
    f = decode_fields(sub)
    return {'primary': _u(f, 1), 'secondary': _u(f, 2), 'strategy': _u(f, 3),
            'priority': _u(f, 4), 'enabled': bool(_u(f, 5))}

def socd_get(primary=458756, secondary=458759, port=None):
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            r = dev.request(42, f_varint(1, primary) + f_varint(2, secondary))
        finally:
            dev.close()
    if pt_type(r) == 3:
        return {'found': False, 'error': (get_field(get_field(r, 7) or b'', 2) or b'').decode('utf-8', 'replace')}
    c = _decode_socd(get_field(r, 42) or b''); c['found'] = True
    return c

def socd_set(primary, secondary, strategy, enabled, priority=None, port=None):
    import nml_api as A
    primary = int(primary); secondary = int(secondary); strategy = int(strategy)
    if primary == secondary: return {'ok': False, 'error': 'primary and secondary must differ'}
    if strategy not in range(5): return {'ok': False, 'error': 'strategy must be 0..4'}
    if priority is None: priority = primary
    priority = int(priority)
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        try:
            dev.handshake()
            sub = (f_varint(1, primary) + f_varint(2, secondary) + f_varint(3, strategy) +
                   f_varint(4, priority) + f_varint(5, 1 if enabled else 0))
            dev.message(1, 42, sub); time.sleep(0.15)
            r = dev.request(42, f_varint(1, primary) + f_varint(2, secondary))
        finally:
            dev.close()
    if pt_type(r) == 3:
        return {'ok': False, 'error': (get_field(get_field(r, 7) or b'', 2) or b'').decode('utf-8', 'replace')}
    c = _decode_socd(get_field(r, 42) or b''); c['found'] = True
    ok = (c['primary'] == primary and c['secondary'] == secondary and c['strategy'] == strategy and
          c['priority'] == priority and c['enabled'] == bool(enabled))
    return {'ok': ok, 'config': c, 'error': None if ok else 'SOCD readback mismatch'}

def socd_off(primary=458756, secondary=458759, port=None):
    return socd_set(primary, secondary, 0, False, primary, port=port)

