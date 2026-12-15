#!/usr/bin/env python3
"""Named settings presets (profile library) for the NML Force 95 macOS driver."""
import os, json, time, re
import nml_backup as B

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'profiles')
_SAFE = re.compile(r'^[\w\u4e00-\u9fff .\-]{1,40}$')

def _name(name):
    n = (name or '').strip()
    if not _SAFE.match(n): raise ValueError('invalid preset name (1-40 chars: letters/digits/中文/space/._-)')
    return n

def _path(name): return os.path.join(DIR, _name(name) + '.json')

def list_profiles():
    os.makedirs(DIR, exist_ok=True)
    out = []
    for fn in sorted(os.listdir(DIR)):
        if not fn.endswith('.json'): continue
        p = os.path.join(DIR, fn)
        try:
            d = json.load(open(p)); out.append({'name': d.get('preset_name') or fn[:-5], 'saved_at': d.get('saved_at') or '', 'size': os.path.getsize(p)})
        except Exception:
            continue
    return out

def save_profile(name):
    n = _name(name); os.makedirs(DIR, exist_ok=True)
    d = B.export_settings()
    d['preset_name'] = n; d['saved_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
    with open(_path(n), 'w', encoding='utf-8') as fh: json.dump(d, fh, ensure_ascii=False)
    return {'ok': True, 'name': n, 'saved_at': d['saved_at']}

def load_profile(name):
    p = _path(name)
    if not os.path.exists(p): return {'ok': False, 'error': 'preset not found: ' + name}
    d = json.load(open(p, encoding='utf-8'))
    r = B.import_settings(d)
    r['name'] = name
    return r

def delete_profile(name):
    p = _path(name)
    if not os.path.exists(p): return {'ok': False, 'error': 'preset not found: ' + name}
    os.remove(p)
    return {'ok': True, 'name': name}
