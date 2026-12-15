#!/usr/bin/env python3
"""CFU (Component Firmware Update) HID read support for the NML Force 95.

Requires macOS Input Monitoring TCC permission for IOHIDDeviceOpen (via the compiled
hidcfu_probe Swift helper). Without permission it reports the permission error.
"""
import os, sys, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE = os.path.join(HERE, 'hidcfu_probe')

def parse_version_report(hexstr):
    """Parse a CFU GET_FIRMWARE_VERSION response (61 bytes incl. report id 0x20)."""
    hx = hexstr.split()
    b = bytes(int(x, 16) for x in hx)
    out = {'report_id': 0x20, 'raw_hex': ' '.join(hx), 'bytes': len(hx)}
    if len(b) >= 8:
        pl = b[1:]  # drop report id
        out['component_count'] = pl[0]
        out['protocol_version'] = pl[3] & 0x0F
        fw = int.from_bytes(pl[4:8], 'little')
        out['firmware_version_raw'] = '0x%08X' % fw
        out['firmware_version'] = '%d.%d.%d.%d' % (fw >> 24, (fw >> 16) & 255, (fw >> 8) & 255, fw & 255)
    return out

def read_version():
    """Read the CFU version feature report (report 0x20, 61 bytes) via hidcfu_probe."""
    if not sys.platform.startswith('darwin'):
        return {'ok': False, 'error': 'CFU HID read currently needs the macOS hidcfu_probe (would need /dev/hidraw mapping on Linux)'}
    try:
        p = subprocess.run([PROBE], capture_output=True, text=True, timeout=15)
        out = (p.stdout or '') + (p.stderr or '')
    except Exception as e:
        return {'ok': False, 'error': repr(e)}
    for line in out.splitlines():
        if line.startswith('open rc'):
            try: rc = int(line.split()[2])
            except Exception: rc = None
            if rc != 0:
                return {'ok': False, 'error': 'IOHIDDeviceOpen failed rc=%s (needs Input Monitoring permission)' % rc, 'rc': rc}
    hx = None
    for line in out.splitlines():
        if line.startswith('hex:'): hx = line.split(':', 1)[1].strip().split()
    if hx is None:
        return {'ok': False, 'error': 'no version report (probe output: %s)' % out[:200]}
    r = parse_version_report(' '.join(hx))
    r['ok'] = True
    return r
