#!/usr/bin/env python3
"""force95ctl - community macOS controller for the NML Force 95 pressure keyboard.

Protocol knowledge is derived from the official NML driver 1.2.46.0 (Windows, Inno Setup).
This is not an official tool. Use at your own risk.
"""
import argparse, base64, json, math, pathlib, statistics, sys, time
from nml_core import *

DEVICE_STATUS = ['NORMAL', 'FORCE_CANCEL', 'SENSOR_BASELINE_PENDING', 'SENSOR_BASELINE_DONE',
                 'SENSOR_BASELINE_FAILED', 'RESTORE_SETTINGS_PENDING', 'RESTORE_SETTINGS_DONE',
                 'RESTORE_SETTINGS_FAILED']
SCAN_DEVICE = ['force', 'capacitance', 'load_cell']
SCAN_UNIT = ['adc', 'ohm', 'gram', 'normalized', 'cursor', 'adc_diff', 'adc_comp']

def u(fields, num, default=0):
    for n, w, v in fields:
        if n == num and w == 0: return v
    return default

def has(fields, num):
    return any(n == num for n, w, v in fields)

def subs(fields, num):
    return [v for n, w, v in fields if n == num and w == 2]

def repeated_u32(fields, num):
    out = []
    for n, w, v in fields:
        if n == num:
            out.extend(packed_u32(v) if w == 2 else [v])
    return out

def encode_fields(fields):
    out = bytearray()
    for fn, wt, val in fields:
        out += field_key(fn, wt)
        if wt == 0: out += varint(val)
        elif wt == 2: out += varint(len(val)) + val
        elif wt == 5: out += val.to_bytes(4, 'little')
        elif wt == 1: out += val.to_bytes(8, 'little')
        else: raise ValueError('wire type %d' % wt)
    return bytes(out)

def device_from_sub(sub):
    f = decode_fields(sub)
    serial = get_field(sub, 15) or b''
    return {
        'id': u(f, 1),
        'name': (get_field(sub, 2) or b'').decode('utf-8', 'replace'),
        'revision': (get_field(sub, 3) or b'').decode('utf-8', 'replace') + str(u(f, 4)),
        'scan_type': u(f, 5),
        'firmware': '%d.%d.%d' % (u(f, 6), u(f, 7), u(f, 8)),
        'lib': '%d.%d.%d' % (u(f, 9), u(f, 10), u(f, 11)),
        'protocol': '%d.%d.%d' % (u(f, 12), u(f, 13), u(f, 14)),
        'serial_hex': serial.hex(),
    }

def parse_key_config(cfg):
    f = decode_fields(cfg)
    keys = []
    for raw in subs(f, 1):
        ef = decode_fields(raw)
        keys.append({
            'code': u(ef, 1),
            'sensors': repeated_u32(ef, 2),
            'secondary_code': u(ef, 4),
            'down': u(ef, 5) if has(ef, 5) else None,
            'up': u(ef, 6) if has(ef, 6) else None,
            'raw': raw,
        })
    return {
        'name': (get_field(cfg, 2) or b'').decode('utf-8', 'replace'),
        'version': (u(f, 3), u(f, 4), u(f, 5)),
        'mode': u(f, 6) if has(f, 6) else None,
        'keys': keys,
    }

def parse_sensor(payload):
    f = decode_fields(payload)
    vals = repeated_u32(f, 1)
    return {'values': vals, 'resolution': u(f, 2), 'drive_lines': u(f, 3), 'sense_lines': u(f, 4),
            'scan_device': u(f, 5), 'scan_device_id': u(f, 6), 'scan_unit': u(f, 7), 'acquisition_time': u(f, 8)}

def normalize_force(x):
    return max(0, min(100, int(math.floor(x / 100.0 + 0.5))))

def parse_keydata(payload):
    f = decode_fields(payload)
    out = []
    for raw in subs(f, 1):
        ef = decode_fields(raw)
        packed = u(ef, 2)
        raw_force = packed & 0xFFFF
        tuned = (packed >> 16) & 0xFFFF
        out.append({'code': u(ef, 1), 'level': normalize_force(tuned),
                    'raw_level': normalize_force(raw_force), 'raw': raw_force, 'tuned': tuned})
    return out

def connect(args):
    return NmlDevice(port=args.port)

# --------------------------------------------------------------------------------------------

def cmd_info(args):
    with connect(args) as dev:
        hs = dev.handshake()
        info = device_from_sub(get_field(hs, 3) or b'')
        print('NML %s  (serial %s)' % (info['name'], info['serial_hex']))
        print('  firmware   :', info['firmware'])
        print('  revision   :', info['revision'])
        print('  library    :', info['lib'])
        print('  protocol   :', info['protocol'])
        print('  device id  :', info['id'])
        print('  serial port:', dev.port)
        hb = get_field(dev.request(6), 6) or b''
        hf = decode_fields(hb)
        st = u(hf, 2)
        print('  heartbeat  : timeout=%d status=%s' % (u(hf, 1), DEVICE_STATUS[st] if st < len(DEVICE_STATUS) else st))
        sf = decode_fields(get_field(dev.request(5), 5) or b'')
        kf = decode_fields(get_field(dev.request(13), 13) or b'')
        print('  sensor stream interval: %d ms' % u(sf, 1))
        print('  keydata stream interval: %d ms' % u(kf, 1))
        if args.json: print(json.dumps(info))

def get_keyconfig(dev):
    resp = dev.request(8)
    cfg = get_field(resp, 8)
    if cfg is None: raise RuntimeError('no KeyConfiguration in response: ' + pt_summary(resp))
    return cfg

def cmd_thresholds(args):
    with connect(args) as dev:
        dev.handshake()
        cfg = get_keyconfig(dev)
        kc = parse_key_config(cfg)
        print('key config %r v%s.%s.%s mode=%s  keys=%d' % (kc['name'], *kc['version'], kc['mode'], len(kc['keys'])))
        print('%-12s %-22s %10s %10s %10s' % ('keycode', 'sensors', 'down', 'up', 'down fw'))
        for k in kc['keys']:
            print('0x%08X  %-22s %10s %10s %10s' % (k['code'], ','.join(map(str, k['sensors'])),
                  '-' if k['down'] is None else k['down'] // 100 if k['down'] is not None else '-',
                  '-' if k['up'] is None else k['up'] // 100, k['down']))

def set_key_threshold(entry, display):
    ef = decode_fields(entry['raw'])
    fw = display * 100
    new = []
    seen = 0
    for fn, wt, val in ef:
        if fn == 5 and wt == 0: val = fw; seen |= 1
        elif fn == 6 and wt == 0: val = 200; seen |= 2
        new.append((fn, wt, val))
    if not seen & 1: new.append((5, 0, fw))
    if not seen & 2: new.append((6, 0, 200))
    return encode_fields(new)

def cmd_set_threshold(args):
    code = int(args.key, 0)
    value = int(args.value)
    if not (11 <= value <= 100):
        print('value must be 11..100 (official policy: above dead zone 10, max 100)', file=sys.stderr); return 2
    with connect(args) as dev:
        dev.handshake()
        cfg = get_keyconfig(dev)
        kc = parse_key_config(cfg)
        hits = [k for k in kc['keys'] if k['code'] == code]
        if not hits:
            print('key code 0x%08X not found; use `thresholds` to list them' % code, file=sys.stderr); return 2
        k = hits[0]
        old = (k['down'] or 0) // 100
        print('will change key 0x%08X: down threshold %s -> %d (firmware %d -> %d), up -> 2' % (code, old, value, k['down'] or 0, value*100))
        if not args.yes:
            try: ok = input('type YES to apply: ')
            except EOFError: ok = ''
            if ok.strip().lower() not in ('y', 'yes'): print('cancelled'); return 1
        new_entry = set_key_threshold(k, value)
        # rebuild KeyConfigurationMessage with only that repeated entry replaced
        f = decode_fields(cfg); out = bytearray(); replaced = False
        for fn, wt, val in f:
            if fn == 1 and wt == 2 and val == k['raw'] and not replaced:
                val = new_entry; replaced = True
            out += field_key(fn, wt) + (varint(val) if wt == 0 else varint(len(val)) + val if wt == 2 else val.to_bytes(4 if wt == 5 else 8, 'little'))
        newcfg = bytes(out)
        dev.message(1, 8, newcfg)
        time.sleep(1.0)
        back = get_keyconfig(dev)
        k2 = [x for x in parse_key_config(back)['keys'] if x['code'] == code][0]
        ok = k2['down'] == value * 100 and k2['up'] == 200
        print('readback: down=%s up=%s -> %s' % ((k2['down'] or 0)//100, k2['up'], 'OK' if ok else 'MISMATCH'))
        return 0 if ok else 1

def cmd_monitor(args):
    src = args.source
    with connect(args) as dev:
        dev.handshake()
        if src == 'keydata':
            orig = u(decode_fields(get_field(dev.request(13), 13) or b''), 1)
            dev.message(1, 13, f_varint(1, args.interval)); time.sleep(0.05)
            now = u(decode_fields(get_field(dev.request(13), 13) or b''), 1)
            # consume both replies / stale
            dev.other_messages.clear()
        else:
            orig = u(decode_fields(get_field(dev.request(5), 5) or b''), 1)
            dev.message(1, 5, f_varint(1, args.interval)); time.sleep(0.05)
            now = u(decode_fields(get_field(dev.request(5), 5) or b''), 1)
            dev.other_messages.clear()
        if now != args.interval:
            print('failed to start streaming (interval now %d)' % now, file=sys.stderr)
            try: dev.message(1, 5 if src == 'sensor' else 13, f_varint(1, orig))
            except Exception: pass
            return 1
        print('streaming %s at %d ms for %d s (original interval %d)' % (src, args.interval, args.duration, orig), file=sys.stderr)
        end = time.time() + args.duration
        n = 0; peak = {}; total = 0
        try:
            while time.time() < end:
                dev._pump(0.02)
                if src == 'keydata':
                    while dev.other_messages:
                        m = dev.other_messages.pop(0)
                        kd = get_field(m, 14)
                        if kd is None: continue
                        n += 1; total += 1
                        keys = parse_keydata(kd)
                        for k in keys:
                            peak[k['code']] = max(peak.get(k['code'], 0), k['level'])
                        if args.live:
                            active = ' '.join('0x%X=%d%%' % (k['code'], k['level']) for k in keys if k['level'] > 0)
                            if active: print(active)
                else:
                    while dev.sensor_frames:
                        p = dev.sensor_frames.pop(0); n += 1
                        sd = parse_sensor(p)
                        if args.live: print('n=%d count=%d mean=%.1f' % (n, len(sd['values']), statistics.mean(sd['values']) if sd['values'] else 0))
                        if n == 1 and args.raw: print(json.dumps(sd))
        finally:
            dev.message(1, 13 if src == 'keydata' else 5, f_varint(1, orig))
            time.sleep(0.15)
            # verify restored
            try:
                back = get_field(dev.request(13 if src == 'keydata' else 5), 13 if src == 'keydata' else 5) or b''
                print('restored interval:', u(decode_fields(back), 1), file=sys.stderr)
            except Exception as e: print('restore verify failed:', e, file=sys.stderr)
        print('frames:', n)
        if src == 'keydata' and peak:
            print('peak pressure per key:')
            for c, v in sorted(peak.items(), key=lambda x: -x[1])[:args.top]:
                print('  0x%08X  %3d%%' % (c, v))

def cmd_dump(args):
    with connect(args) as dev:
        info = device_from_sub(get_field(dev.handshake(), 3) or b'')
        kc = parse_key_config(get_keyconfig(dev))
        cal_raw = get_field(dev.request(15), 15) or b''
        cal = decode_fields(cal_raw)
        calvals = []
        for v in subs(cal, 1):
            vf = decode_fields(v)
            pts = [{'weight': u(decode_fields(p), 1), 'value': u(decode_fields(p), 2)} for p in subs(vf, 1)]
            ft = get_field(v, 4) or b''
            calvals.append({'sensor_index': u(vf, 3), 'points': pts, 'force_tuning': v[4:].hex() if ft else None})
        doc = {'device': info, 'key_config': {k: v for k, v in kc.items() if k not in ('raw',)},
               'calibration': calvals, 'calibration_raw': base64.b64encode(cal_raw).decode()}
        doc['key_config']['keys'] = [{k: v for k, v in k.items() if k != 'raw'} for k in kc['keys']]
        text = json.dumps(doc, ensure_ascii=False, indent=2)
        if args.output: pathlib.Path(args.output).write_text(text); print('wrote', args.output)
        else: print(text)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--port', help='serial device, default auto-detect')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('info'); p.add_argument('--json', action='store_true'); p.set_defaults(func=cmd_info)
    p = sub.add_parser('thresholds'); p.set_defaults(func=cmd_thresholds)
    p = sub.add_parser('set-threshold'); p.add_argument('key'); p.add_argument('value'); p.add_argument('--yes', action='store_true'); p.set_defaults(func=cmd_set_threshold)
    p = sub.add_parser('monitor'); p.add_argument('--source', choices=['keydata', 'sensor'], default='keydata');
    p.add_argument('--duration', type=float, default=10); p.add_argument('--interval', type=int, default=10)
    p.add_argument('--live', action='store_true'); p.add_argument('--raw', action='store_true'); p.add_argument('--top', type=int, default=15); p.set_defaults(func=cmd_monitor)
    p = sub.add_parser('dump'); p.add_argument('-o', '--output'); p.set_defaults(func=cmd_dump)
    a = ap.parse_args()
    try: sys.exit(a.func(a) or 0)
    except KeyboardInterrupt: sys.exit(130)
    except Exception as e:
        print('error:', e, file=sys.stderr); sys.exit(1)

if __name__ == '__main__': main()
