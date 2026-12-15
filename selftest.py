#!/usr/bin/env python3
import nml_core as c
from force95ctl import device_from_sub
# Device submessage exactly as captured from the real Force95 on this Mac (49 bytes)
dev = bytes.fromhex('08071207466f72636539351a0241412005280130014009500c5805680c700d7a10cdabf1f5e6bda45f39e339e320016805')
d = device_from_sub(dev)
assert d['name'] == 'Force95', d
assert d['revision'] == 'AA5', d
assert d['firmware'] == '1.0.9', d
assert d['serial_hex'] == 'cdabf1f5e6bda45f39e339e320016805', d
# Frame: type + len + payload + xor; round-trip the captured Protocol payload
payload = bytes.fromhex('0802108ba180d906') + b'\x1a' + bytes([len(dev)]) + dev
fr = c.make_frame(c.FRAME_PROTOCOL, payload)
assert fr[0] == 0x50 and len(fr) == 65
ck = 0
for b in fr[:-1]: ck ^= b
assert ck == fr[-1]
assert c.pt_type(payload) == 2 and c.pt_xid(payload) == 1797263499
assert c.pt_payload(payload, 3) == dev
# varint helpers round trip
for n in (0, 1, 127, 128, 300, 4294967295):
    v = c.varint(n); x, i = c.read_varint(v, 0); assert x == n and i == len(v)
# force packing: low16 raw, high16 tuned; round(250/100) should be 3 (half away from zero)
packed = (250 << 16) | 123
assert (packed & 0xffff) == 123 and ((packed >> 16) & 0xffff) == 250
from force95ctl import normalize_force
assert normalize_force(250) == 3 and normalize_force(10000) == 100
# ---- logic regression: multi-union block cost / limits / decode ----
import nml_pressure as P
import nml_rapid as R
from nml_core import decode_fields as _df
MEM = {2:12, 3:12, 4:14, 5:8, 6:164, 7:14, 8:12}
u_km = P.build_keymacro_union(0x70029, [{'start':0,'end':0.5,'out':0x70004},{'start':0.5,'end':1,'out':0x70007}])
u_an = P.build_analog_union(0x70029, value=0, dev_id=0)
u_tg = P.build_pressure_toggle_union(0x70029, 50)
u_rt = R.build_union(0x70029, 5, 5)
u_gp = P.build_gamepad_union(0x70029, 4278255617)
assert P._blocks_cost([u_km], MEM) == 412
assert P._blocks_cost([u_an], MEM) == 32
assert P._blocks_cost([u_tg], MEM) == 32
assert P._blocks_cost([u_rt], MEM) == 38
assert P._blocks_cost([u_km, u_an], MEM) == 444
_z = lambda u: [v for n, w, v in _df(u) if n == 2][0]
assert P.decode_zone(_z(u_km))['kind'] == 'keymacro'
assert P.decode_zone(_z(u_an))['kind'] == 'analog'
assert P.decode_zone(_z(u_tg))['kind'] == 'pressure_toggle'
assert P.decode_zone(_z(u_gp))['kind'] == 'gamepad'
assert P.decode_zone(_z(u_gp))['gp_codes'] == [4278255617]
assert P.decode_zone(_z(u_rt))['rt']['down'] == 5 and P.decode_zone(_z(u_rt))['rt']['up'] == 5
assert P._union_key(u_gp) == 0x70029
_z4 = [{'start': i/4, 'end': (i+1)/4, 'out': 458756} for i in range(4)]
assert 'too many zones' in P._limit_error([P.build_keymacro_union(0x70029, _z4)])
assert 'too many active unions' in P._limit_error([u_km] * 31)
assert P._limit_error([u_km]) is None

import os
_EXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'extracted')
if os.path.isdir(_EXT):
    # official gamepad auto-config mapping
    assert len(P.gamepad_default_unions()) == 25
    assert P._blocks_cost(P.gamepad_default_unions(), MEM) == 3500
    # official builtin default profile checks
    import nml_builtin_profiles as BP
    _bps={p['id']:p for p in BP.list_profiles()}
    assert _bps['delta-force']['unions'] == 7 and _bps['delta-force']['cost'] == 2616
    assert _bps['valorant']['socd'] == 1
    # CFU version report parse (sample read from the device)
    import nml_cfu as CF
    _vr=CF.parse_version_report('20 01 00 00 02 09 00 00 01 07 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00')
    assert _vr['component_count']==1 and _vr['protocol_version']==2
    assert _vr['firmware_version_raw']=='0x01000009' and _vr['firmware_version']=='1.0.0.9'
else:
    print('SKIP official-data tests (extracted/ not included)')

print('selftest OK')
