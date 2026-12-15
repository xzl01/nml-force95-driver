#!/usr/bin/env python3
"""Auto mode: apply a named preset when a foreground app stays active (macOS NSWorkspace)."""
import os, sys, json, time, threading, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(HERE, 'auto_profiles.json')
FRONTAPP = os.path.join(HERE, 'frontapp')

STATUS = {'last_app': None, 'since': None, 'applied': None, 'result': None, 'error': None}
_watcher = None

def frontmost_app():
    if sys.platform.startswith('linux'):
        try:
            r = subprocess.run(['xdotool', 'getactivewindow', 'getwindowclassname'], capture_output=True, text=True, timeout=2)
            cls = (r.stdout or '').strip()
            if cls: return {'bundle_id': cls, 'name': cls}
        except Exception: pass
        return None
    try:
        out = subprocess.run([FRONTAPP], capture_output=True, text=True, timeout=2).stdout.strip()
        parts = out.split('\t', 1); bid = parts[0] if parts else ''; name = parts[1] if len(parts) > 1 else ''
        return {'bundle_id': bid, 'name': name}
    except Exception:
        return None

def get_config():
    try:
        c = json.load(open(BASE, encoding='utf-8'))
        c.setdefault('enabled', False); c.setdefault('bindings', {})
        return c
    except Exception:
        return {'enabled': False, 'bindings': {}}

def _save(c):
    with open(BASE, 'w', encoding='utf-8') as fh: json.dump(c, fh, ensure_ascii=False, indent=1)

def set_enabled(enabled):
    c = get_config(); c['enabled'] = bool(enabled); _save(c); return {'ok': True, 'enabled': c['enabled']}

def bind(bundle_id, app_name, preset):
    c = get_config()
    c['bindings'][bundle_id] = {'app_name': app_name, 'preset': preset}
    _save(c); return {'ok': True, 'bundle_id': bundle_id, 'preset': preset}

def unbind(bundle_id):
    c = get_config(); c['bindings'].pop(bundle_id, None); _save(c)
    return {'ok': True, 'bundle_id': bundle_id}

class AutoAppWatcher(threading.Thread):
    def __init__(self): super().__init__(daemon=True); self.stop_event = threading.Event()
    def run(self):
        last = None; since = 0.0; applied = None
        while not self.stop_event.is_set():
            time.sleep(0.5)
            try:
                c = get_config()
                if not c.get('enabled'): last = None; applied = None; continue
                f = frontmost_app()
                if not f: continue
                key = f['bundle_id'] or f['name']
                now = time.time()
                if key != last: last = key; since = now; STATUS['last_app'] = f; STATUS['since'] = now; continue
                if now - since < 1.0: continue
                b = c['bindings'].get(f['bundle_id'])
                if not b: continue
                if applied == (key, b['preset']): continue
                import nml_library as L
                r = L.load_profile(b['preset'])
                applied = (key, b['preset'])
                STATUS['applied'] = key
                STATUS['result'] = {'ok': bool(r.get('ok')), 'time': time.strftime('%H:%M:%S'), 'preset': b['preset'], 'bundle_id': key}
            except Exception as e:
                STATUS['error'] = repr(e)

def start_watcher():
    global _watcher
    if _watcher is None or not _watcher.is_alive():
        _watcher = AutoAppWatcher(); _watcher.start()
    return _watcher

def snapshot():
    return {'enabled': get_config()['enabled'], 'bindings': get_config()['bindings'],
            'frontmost': frontmost_app(), 'status': STATUS}
