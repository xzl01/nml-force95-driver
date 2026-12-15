#!/usr/bin/env python3
"""ADC baseline / zero-point calibration for NML Force 95 (ported from official NML 1.2.46 logic)."""
import math, time
from nml_core import *
import force95ctl as ctl

POLICY = dict(stable_range=99, stable_stddev=40.0, min_stable_frames=30,
              min_capture_frames=60, min_retained_frames=50, allowed_missed_frames=5, outlier_tolerance=8.0)

def _u(fs, n, d=0):
    for a, b, c in fs:
        if a == n and b == 0: return c
    return d

def _median(vals_sorted):
    n = len(vals_sorted); m = n // 2
    if n & 1: return float(vals_sorted[m])
    return (vals_sorted[m-1] + vals_sorted[m]) / 2.0

def _stddev(vals):
    if not vals: return 0.0
    mean = sum(vals) / len(vals)
    return math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))

def compute_zero(samples):
    """Returns (zero or None, reason). Mirrors AdcBaselineCalibrationAlgorithm.ComputeZeroAdc."""
    if len(samples) < POLICY['min_capture_frames']:
        return None, 'raw sample count %d below min %d' % (len(samples), POLICY['min_capture_frames'])
    s = sorted(samples); med = _median(s)
    kept = [x for x in samples if abs(x - med) <= POLICY['outlier_tolerance']]
    if len(kept) < POLICY['min_retained_frames']:
        return None, 'only %d/%d samples retained after outlier filter' % (len(kept), len(samples))
    mean = sum(kept) / len(kept)
    return int(math.floor(mean + 0.5)), None

def _table_entries(cal):
    fields = decode_fields(cal)
    entries = []
    for n, w, v in fields:
        if n != 1 or w != 2: continue
        ef = decode_fields(v)
        pts = []
        for a, b, c in ef:
            if a == 1 and b == 2:
                pf = decode_fields(c)
                pts.append({'weight': _u(pf, 1), 'value': _u(pf, 2)})
        entries.append({'sensor': _u(ef, 3), 'points': pts, 'raw': v})
    return entries

def _set_zero_in_entry(entry_raw, newval):
    fs = decode_fields(entry_raw); out = bytearray()
    for n, w, v in fs:
        if n == 1 and w == 2:
            pf = decode_fields(v)
            if _u(pf, 1) == 0:
                found = False; npf = []
                for a, b, c in pf:
                    if a == 2 and b == 0: c = newval; found = True
                    npf.append((a, b, c))
                if not found: npf.append((2, 0, newval))
                v = ctl.encode_fields(npf)
        out += field_key(n, w)
        if w == 0: out += varint(v)
        elif w == 2: out += varint(len(v)) + v
        elif w == 5: out += v.to_bytes(4, 'little')
        elif w == 1: out += v.to_bytes(8, 'little')
        else: raise ValueError('wire %d' % w)
    return bytes(out)

def _validate_structure(entries):
    errs = []
    seen = set()
    for e in entries:
        s = e['sensor']
        if s in seen: errs.append('duplicate sensor %d' % s)
        seen.add(s)
        z = [p for p in e['points'] if p['weight'] == 0]
        if len(z) != 1: errs.append('sensor %d: need exactly one weight=0 point, got %d' % (s, len(z)))
        if not any(p['weight'] != 0 for p in e['points']): errs.append('sensor %d: no positive weight point' % s)
        wts = [p['weight'] for p in e['points']]
        if len(set(wts)) != len(wts): errs.append('sensor %d: duplicate weights' % s)
    return errs

def _monotonic_errors(entries):
    errs = []
    for e in entries:
        pts = sorted(e['points'], key=lambda p: p['weight'])
        for i in range(len(pts) - 1):
            if pts[i]['value'] <= pts[i+1]['value']:
                errs.append('sensor %d: weight %d value %d not > weight %d value %d' % (
                    e['sensor'], pts[i]['weight'], pts[i]['value'], pts[i+1]['weight'], pts[i+1]['value']))
    return errs

def _same_table(a_entries, b_entries):
    am = {e['sensor']: e for e in a_entries}; bm = {e['sensor']: e for e in b_entries}
    if set(am) != set(bm): return False
    for s in am:
        pa = sorted((p['weight'], p['value']) for p in am[s]['points'])
        pb = sorted((p['weight'], p['value']) for p in bm[s]['points'])
        if pa != pb: return False
    return True

def _set_stream(dev, field, interval, log=None):
    dev.message(1, field, f_varint(1, interval))
    time.sleep(0.05)
    r = dev.request(field)
    got = _u(decode_fields(get_field(r, field) or b''), 1)
    if got != interval: raise RuntimeError('stream %d set %d but GET says %s' % (field, interval, got))
    dev.other_messages.clear()
    return got

def calibrate_zero(port=None, log=None):
    """Run the official-style ADC baseline calibration. Returns a result dict.
    NOTE: asks for the keyboard to be still and unpressed during the window.
    """
    def L(msg):
        if log: log(msg)
    import nml_api as A
    with A.DEVICE_LOCK:
        dev = NmlDevice(port=port)
        orig_key = 0; sensor_started = False
        try:
            dev.handshake()
            hf = decode_fields(get_field(dev.request(6), 6) or b'')
            status = _u(hf, 2)
            if status != 0: return {'ok': False, 'phase': 'preflight', 'error': 'device status is %d (need NORMAL)' % status}
            cfg = get_field(dev.request(8), 8); cal = get_field(dev.request(15), 15)
            entries = _table_entries(cal)
            errs = _validate_structure(entries)
            if errs: return {'ok': False, 'phase': 'preflight', 'error': '; '.join(errs[:5])}
            # sensor -> hid mapping (official BuildRequiredSensorToHidMapping)
            smap = {}; ambiguous = []
            for e in decode_fields(cfg):
                if e[0] != 1 or e[1] != 2: continue
                kf = decode_fields(e[2]); code = _u(kf, 1)
                sis = []
                for a, b, c in kf:
                    if a == 2:
                        if b == 2: sis.extend(packed_u32(c))
                        elif b == 0: sis.append(c)
                for s in set(sis):
                    if s in smap and smap[s] != code: ambiguous.append(s)
                    smap[s] = code
            table_sensors = {e['sensor'] for e in entries}
            missing = sorted(s for s in table_sensors if s not in smap)
            if ambiguous or missing:
                return {'ok': False, 'phase': 'preflight', 'error': 'mapping issues ambiguous=%s missing=%s' % (ambiguous[:5], missing[:5])}
            target = sorted(smap.keys())
            floor = {}; nopos = []
            for e in entries:
                pos = [p for p in e['points'] if p['weight'] != 0]
                if not pos: nopos.append(e['sensor']); continue
                floor[e['sensor']] = min(pos, key=lambda p: p['weight'])['value']
            if nopos: return {'ok': False, 'phase': 'preflight', 'error': 'no positive point: %s' % nopos[:5]}
            L('preflight ok: %d sensors, %d keys' % (len(target), len(cfg)))
            # ---- acquire streams
            orig_key = _u(decode_fields(get_field(dev.request(13), 13) or b''), 1)
            _set_stream(dev, 13, 0); time.sleep(0.35)
            dev.sensor_frames.clear()
            _set_stream(dev, 5, 10); sensor_started = True
            t0 = time.time()
            while not dev.sensor_frames and time.time() - t0 < 1.0: dev._pump(0.02)
            if not dev.sensor_frames: raise RuntimeError('no sensor frame after starting stream')
            t0 = time.time()
            while time.time() - t0 < 0.5: dev._pump(0.02)
            dev.sensor_frames.clear()
            L('streams ready (keydata stopped, sensor 10ms, warmup 500ms)')
            # ---- stability window 1.5s
            samples = {s: [] for s in target}; frames = 0; missed = 0
            end = time.time() + 1.5
            while time.time() < end:
                dev._pump(0.01)
                while dev.sensor_frames:
                    p = dev.sensor_frames.pop(0)
                    vals = ctl.parse_sensor(p)['values']
                    if len(vals) <= max(target): missed += 1; continue
                    frames += 1
                    for s in target: samples[s].append(vals[s] & 0xFFFF)
            while dev.sensor_frames:
                p = dev.sensor_frames.pop(0); vals = ctl.parse_sensor(p)['values']
                if len(vals) <= max(target): missed += 1; continue
                frames += 1
                for s in target: samples[s].append(vals[s] & 0xFFFF)
            L('stability window: frames=%d missed=%d' % (frames, missed))
            if frames < POLICY['min_stable_frames']: return {'ok': False, 'phase': 'stability', 'error': 'only %d stable frames' % frames}
            if missed > POLICY['allowed_missed_frames']: return {'ok': False, 'phase': 'stability', 'error': 'too many missed frames %d' % missed}
            ignored = {}
            for s in target:
                arr = samples[s]; mn = min(arr); mx = max(arr); rng = mx - mn; sd = _stddev(arr); reasons = []
                if any(x < floor[s] for x in arr): reasons.append('pressed_or_below_second_calibration_value')
                if rng > POLICY['stable_range']: reasons.append('unstable_range')
                if sd > POLICY['stable_stddev']: reasons.append('unstable_stddev')
                if reasons: ignored[s] = reasons
            eligible = [s for s in target if s not in ignored]
            L('eligible=%d ignored=%d' % (len(eligible), len(ignored)))
            if not eligible: return {'ok': False, 'phase': 'stability', 'error': 'all sensors unstable', 'ignored': ignored}
            # ---- capture window 2.5s
            cap = {s: [] for s in eligible}; cframes = 0; cmissed = 0
            end = time.time() + 2.5
            while time.time() < end:
                dev._pump(0.01)
                while dev.sensor_frames:
                    p = dev.sensor_frames.pop(0); vals = ctl.parse_sensor(p)['values']
                    if len(vals) <= max(target): cmissed += 1; continue
                    cframes += 1
                    for s in eligible: cap[s].append(vals[s] & 0xFFFF)
            while dev.sensor_frames:
                p = dev.sensor_frames.pop(0); vals = ctl.parse_sensor(p)['values']
                if len(vals) <= max(target): cmissed += 1; continue
                cframes += 1
                for s in eligible: cap[s].append(vals[s] & 0xFFFF)
            L('capture window: frames=%d missed=%d' % (cframes, cmissed))
            zeros = {}; failures = []
            for s in eligible:
                z, why = compute_zero(cap[s])
                if z is None: failures.append('%d: %s' % (s, why))
                else: zeros[s] = z
            if failures: return {'ok': False, 'phase': 'capture', 'error': '; '.join(failures[:5]), 'failures': failures}
            # ---- draft + monotonic check
            new_entries = []
            for e in entries:
                if e['sensor'] in zeros:
                    new_entries.append({'sensor': e['sensor'], 'points': [dict(p, value=(zeros[e['sensor']] if p['weight'] == 0 else p['value'])) for p in e['points']]})
                else:
                    new_entries.append({'sensor': e['sensor'], 'points': list(e['points'])})
            mons = _monotonic_errors(new_entries)
            if mons: return {'ok': False, 'phase': 'draft', 'error': '; '.join(mons[:5])}
            L('draft ok; stopping sensor stream and writing table')
            # ---- stop sensor stream, write draft
            _set_stream(dev, 5, 0); sensor_started = False; dev.sensor_frames.clear(); time.sleep(0.3)
            draft = bytearray()
            for e in entries:
                raw = _set_zero_in_entry(e['raw'], zeros[e['sensor']]) if e['sensor'] in zeros else e['raw']
                draft += f_bytes(1, raw)
            dev.message(1, 15, bytes(draft))
            time.sleep(2.0)
            try:
                back = get_field(dev.request(15), 15) or b''
            except TimeoutError:
                L('GET after calibration timed out; reconnecting to read back')
                try: dev.close()
                except Exception: pass
                time.sleep(0.5)
                dev = NmlDevice(port=port); dev.handshake()
                back = get_field(dev.request(15, timeout=3.0), 15) or b''
            back_entries = _table_entries(back)
            same = _same_table(new_entries, back_entries)
            L('readback %s' % ('OK' if same else 'MISMATCH'))
            if not same: return {'ok': False, 'phase': 'readback', 'error': 'calibration readback mismatch'}
            return {'ok': True, 'phase': 'done', 'calibrated': len(zeros), 'ignored': ignored,
                    'stable_frames': frames, 'capture_frames': cframes,
                    'zeros': {str(k): v for k, v in zeros.items()},
                    'zeros_old': {str(e['sensor']): next((p['value'] for p in e['points'] if p['weight'] == 0), None) for e in entries if e['sensor'] in zeros}}
        except Exception as e:
            return {'ok': False, 'phase': 'exception', 'error': repr(e)}
        finally:
            try:
                if sensor_started:
                    dev.message(1, 5, f_varint(1, 0)); time.sleep(0.05); dev.request(5)
            except Exception: pass
            try:
                if orig_key:
                    dev.message(1, 13, f_varint(1, orig_key)); time.sleep(0.05); dev.request(13)
            except Exception: pass
            try: dev.close()
            except Exception: pass

def _nullcontext():
    import contextlib; return contextlib.nullcontext()

