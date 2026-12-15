#!/usr/bin/env python3
"""Factory restore (DeviceControl.RestoreSettings) for the NML Force 95."""
import time
from nml_core import *

RESTORE_PENDING, RESTORE_DONE, RESTORE_FAILED = 5, 6, 7
BASELINE_PENDING, BASELINE_DONE, NORMAL = 2, 3, 0

def _hb_status(dev):
    hf = decode_fields(get_field(dev.request(6), 6) or b'')
    return next((v for n, w, v in hf if n == 2), 0)

def restore_default_settings(port=None, log=None, timeout=60):
    import nml_api as A
    def L(m):
        if log: log(m)
    with A.DEVICE_LOCK:
        t0 = time.time(); sts = []
        dev = NmlDevice(port=port); dev.handshake()
        try:
            dev.message(1, 50, f_bytes(2, b''))  # DeviceControl.RestoreSettings
            L('RestoreSettings sent')
            while time.time() - t0 < 20:
                try: st = _hb_status(dev)
                except TimeoutError: break
                except Exception: break
                if not sts or sts[-1] != st: sts.append(st); L('status %d' % st)
                if st == RESTORE_FAILED: return {'ok': False, 'phase': 'restore', 'statuses': sts, 'error': 'RestoreSettingsFailed'}
                if st == RESTORE_DONE: break
                time.sleep(0.2)
            if RESTORE_DONE not in sts: return {'ok': False, 'error': 'did not reach RestoreSettingsDone', 'statuses': sts}
        except Exception as e:
            return {'ok': False, 'error': repr(e), 'statuses': sts}
        finally:
            try: dev.close()
            except Exception: pass
        # device reboots / re-enumerates; it may appear briefly then re-enumerate again.
        # So each poll iteration opens a fresh device instead of holding a stale session.
        t1 = time.time(); got_normal = False
        while time.time() - t1 < timeout:
            try:
                dev = NmlDevice(port=port); dev.handshake()
            except Exception:
                time.sleep(0.5); continue
            try:
                st = _hb_status(dev)
                if not sts or sts[-1] != st: sts.append(st); L('status %d' % st)
                if st == NORMAL:
                    got_normal = True; L('reconnected/NORMAL after %.1fs' % (time.time() - t1))
            except Exception:
                pass
            finally:
                try: dev.close()
                except Exception: pass
            if got_normal:
                return {'ok': True, 'statuses': sts, 'elapsed': round(time.time() - t0, 1)}
            time.sleep(0.3)
        return {'ok': False, 'error': 'device did not return to NORMAL', 'statuses': sts}

