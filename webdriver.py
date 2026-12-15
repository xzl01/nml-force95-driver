#!/usr/bin/env python3
"""NML Force 95 local web driver: HTTP + JSON API + SSE pressure stream.

Usage: python3 webdriver.py [--port 8765] [--host 127.0.0.1] [--no-browser]
"""
import argparse, json, mimetypes, os, threading, time, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from pathlib import Path

import nml_api as A
from nml_core import (NmlDevice, decode_fields, get_field, f_varint, varint, pt_type)
import force95ctl as ctl

HERE = Path(__file__).resolve().parent
WEB = HERE / 'web'
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
        '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.json': 'application/json'}

def _jsonable_scalar(v):
    return v if isinstance(v, (int, float, str, bool)) or v is None else str(v)

class Handler(BaseHTTPRequestHandler):
    server_version = 'NMLWebDriver/1.0'

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, body=b'', ctype='application/json; charset=utf-8', extra=None):
        if isinstance(body, str): body = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        if extra:
            for k, v in extra.items(): self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status=200):
        self._send(status, json.dumps(obj, ensure_ascii=False))

    def _err(self, message, status=500):
        self._json({'error': str(message)}, status)

    def do_GET(self):
        u = urlparse(self.path); p = u.path
        try:
            if p.startswith('/api/'):
                return self._api_get(p, parse_qs(u.query))
            # static files
            if p == '/': p = '/index.html'
            fp = (WEB / p.lstrip('/')).resolve()
            if not str(fp).startswith(str(WEB.resolve())):
                return self._send(403, 'forbidden', 'text/plain')
            if not fp.is_file(): return self._send(404, 'not found', 'text/plain')
            ctype = MIME.get(fp.suffix, mimetypes.guess_type(str(fp))[0] or 'application/octet-stream')
            return self._send(200, fp.read_bytes(), ctype)
        except Exception as e:
            self._err(e)

    def _api_get(self, p, qs):
        if p == '/api/status':
            return self._json(A.status_snapshot())
        if p == '/api/thresholds':
            return self._json(A.threshold_snapshot())
        if p == '/api/light':
            return self._json(A.light_snapshot())
        if p == '/api/socd':
            import nml_socd as S
            try:
                primary = int(qs.get('primary', ['458756'])[0]); secondary = int(qs.get('secondary', ['458759'])[0])
            except Exception:
                primary, secondary = 458756, 458759
            return self._json(S.socd_get(primary, secondary))
        if p == '/api/rapid':
            import nml_rapid as R
            return self._json(R.rapid_trigger_snapshot())
        if p == '/api/pressure':
            import nml_pressure as P
            return self._json(P.pressure_snapshot())
        if p == '/api/auto':
            import nml_autoapp as AA
            return self._json(AA.snapshot())
        if p == '/api/profiles':
            import nml_library as L
            return self._json({'profiles': L.list_profiles()})
        if p == '/api/cfu/version':
            import nml_cfu as CF
            return self._json(CF.read_version())
        if p == '/api/action-library':
            return self._json(A.action_library())
        if p == '/api/builtin-profiles':
            import nml_builtin_profiles as BP
            return self._json({'profiles': BP.list_profiles()})
        if p == '/api/capabilities':
            return self._json(A.device_capabilities())
        if p == '/api/profile-memory':
            return self._json(A.profile_memory_snapshot())
        if p == '/api/settings/export':
            import nml_backup as B
            return self._json(B.export_settings())
        if p == '/api/sensor':
            try: dur = float(qs.get('duration', ['0.3'])[0])
            except Exception: dur = 0.3
            return self._json(A.capture_sensor(duration=max(0.05, min(2.0, dur))))
        if p == '/api/stream':
            return self._stream(qs)
        return self._send(404, '{"error":"unknown api"}')

    def do_POST(self):
        u = urlparse(self.path); p = u.path
        try:
            n = int(self.headers.get('Content-Length', '0') or '0')
            body = self.rfile.read(n) if n else b'{}'
            data = json.loads(body.decode('utf-8') or '{}')
            if p == '/api/thresholds':
                r = A.set_threshold(int(str(data['code']), 0), int(data['value']))
                return self._json(r)
            if p == '/api/light-frame':
                return self._json(A.light_frame(data.get('colors') or []))
            if p == '/api/light':
                r = A.light_apply(data.get('action', 'off'), data.get('brightness'), data.get('rgb'),
                                  bool(data.get('store', True)), mode=data.get('mode'), speed=data.get('speed'))
                return self._json(r)
            if p == '/api/calibrate':
                import nml_calibration as C
                return self._json(C.calibrate_zero())
            if p == '/api/rapid':
                import nml_rapid as R
                if data.get('clear'): return self._json(R.rapid_trigger_clear())
                return self._json(R.rapid_trigger_apply(data.get('items') or []))
            if p == '/api/socd':
                import nml_socd as S
                return self._json(S.socd_set(int(data['primary']), int(data['secondary']), int(data.get('strategy', 0)), bool(data.get('enabled', False)), data.get('priority')))
            if p == '/api/restore-defaults':
                import nml_restore as R
                return self._json(R.restore_default_settings())
            if p == '/api/vibration-test':
                return self._json(A.vibration_test(int(data.get('enable', 1)), int(data.get('duty', 30)),
                                                    int(data.get('frequency', 100)), int(data.get('duration', 100))))
            if p == '/api/builtin-profiles/apply':
                import nml_builtin_profiles as BP
                return self._json(BP.apply_profile(data.get('id')))
            if p == '/api/auto':
                import nml_autoapp as AA
                act = data.get('action')
                if act == 'enable': return self._json(AA.set_enabled(bool(data.get('enabled'))))
                if act == 'bind':
                    f = AA.frontmost_app() or {}
                    bid = data.get('bundle_id') or f.get('bundle_id')
                    nm = data.get('app_name') or f.get('name') or ''
                    if not bid: return self._json({'ok': False, 'error': 'no frontmost bundle id'})
                    return self._json(AA.bind(bid, nm, data.get('preset')))
                if act == 'unbind': return self._json(AA.unbind(data.get('bundle_id')))
                return self._json({'ok': False, 'error': 'unknown auto action'})
            if p == '/api/profiles/save':
                import nml_library as L
                return self._json(L.save_profile(data.get('name')))
            if p == '/api/profiles/load':
                import nml_library as L
                return self._json(L.load_profile(data.get('name')))
            if p == '/api/profiles/delete':
                import nml_library as L
                return self._json(L.delete_profile(data.get('name')))
            if p == '/api/settings/import':
                import nml_backup as B
                return self._json(B.import_settings(data))
            if p == '/api/thresholds-all':
                return self._json(A.set_all_thresholds(int(data['value'])))
            if p == '/api/threshold-mode':
                return self._json(A.threshold_mode_switch(int(data['mode'])))
            if p == '/api/pressure':
                import nml_pressure as P
                act = data.get('action')
                if act == 'set':
                    return self._json(P.pressure_set_key(int(data['key']), data.get('zones') or []))
                if act == 'analog':
                    return self._json(P.pressure_set_analog(int(data['key']), code=int(data.get('code', 4278255665)), positive=bool(data.get('positive', True)), value=int(data.get('value', 0)), dev_id=int(data.get('dev_id', 0)), opts=data.get('opts')))
                if act == 'sequence':
                    return self._json(P.pressure_set_sequence(int(data['key']), data.get('items') or [], opts=data.get('opts')))
                if act == 'case_release':
                    return self._json(P.pressure_set_case_release(int(data['key']), int(data['out']), float(data.get('split', 0.5))))
                if act == 'case_batch_half':
                    return self._json(P.pressure_set_case_batch_half(None, float(data.get('split', 0.5))))
                if act == 'case_batch':
                    return self._json(P.pressure_set_case_batch(None, float(data.get('split', 0.5))))
                if act == 'media':
                    return self._json(P.pressure_set_media(int(data['key']), int(data['code']), opts=data.get('opts')))
                if act == 'mouse':
                    return self._json(P.pressure_set_mouse(int(data['key']), int(data['code']), opts=data.get('opts')))
                if act == 'case':
                    return self._json(P.pressure_set_case(int(data['key']), int(data['out']), float(data.get('split', 0.5))))
                if act == 'release':
                    return self._json(P.pressure_set_release_trigger(int(data['key']), int(data['out']), opts=data.get('opts')))
                if act == 'gamepad_auto':
                    return self._json(P.gamepad_auto_config())
                if act == 'gamepad':
                    return self._json(P.pressure_set_gamepad(int(data['key']), int(data['code']), opts=data.get('opts')))
                if act == 'toggle':
                    return self._json(P.pressure_set_toggle(int(data['key']), int(data.get('lock', 50)), opts=data.get('opts')))
                if act == 'remove':
                    return self._json(P.pressure_remove_key(int(data['key'])))
                if act == 'clear':
                    return self._json(P.pressure_clear())
                return self._err('unknown pressure action')
            return self._send(404, '{"error":"unknown api"}')
        except Exception as e:
            self._err(e)

    # ---- SSE pressure stream -------------------------------------------------
    def _stream(self, qs):
        source = qs.get('source', ['keydata'])[0]
        try: seconds = float(qs.get('seconds', ['120'])[0])
        except Exception: seconds = 120.0
        if source != 'keydata':
            return self._send(400, '{"error":"only source=keydata is supported"}')
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'close')
        self.end_headers()
        try:
            self.wfile.write(b': NML Force 95 pressure stream\n\n'); self.wfile.flush()
        except Exception: return
        with A.DEVICE_LOCK:
            dev = None
            try:
                dev = NmlDevice(); dev.handshake()
                orig = next((v for n, w, v in decode_fields(get_field(dev.request(13), 13) or b'') if n == 1), 0)
                dev.message(1, 13, f_varint(1, 10)); time.sleep(0.05)
                now = next((v for n, w, v in decode_fields(get_field(dev.request(13), 13) or b'') if n == 1), 0)
                dev.other_messages.clear()
                if now != 10: raise RuntimeError('could not start keydata streaming')
                n = 0; last_sent = 0.0; t_end = time.time() + seconds
                while time.time() < t_end:
                    dev._pump(0.02)
                    got = False
                    while dev.other_messages:
                        m = dev.other_messages.pop(0)
                        kd = get_field(m, 14)
                        if kd is None: continue
                        n += 1; got = True
                        ks = ctl.parse_keydata(kd)
                        payload = {'n': n, 't': round(time.time(), 3),
                                   'keys': [[k['code'], k['level'], k['raw'], k['tuned']] for k in ks]}
                    if got and time.time() - last_sent >= 0.03:
                        last_sent = time.time()
                        try:
                            self.wfile.write(('data: ' + json.dumps(payload) + '\n\n').encode()); self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError): break
            except (BrokenPipeError, ConnectionResetError): pass
            except Exception as e:
                try: self.wfile.write(('event: error\ndata: ' + json.dumps({'error': str(e)}) + '\n\n').encode()); self.wfile.flush()
                except Exception: pass
            finally:
                if dev is not None:
                    try:
                        dev.other_messages.clear()
                        dev.message(1, 13, f_varint(1, orig)); time.sleep(0.05); dev.request(13)
                    except Exception: pass
                    dev.close()
        try: self.wfile.flush()
        except Exception: pass

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--no-browser', action='store_true')
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    url = 'http://%s:%d/' % (a.host, a.port)
    print('NML Force 95 web driver: ' + url)
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        import nml_autoapp as _AA; _AA.start_watcher()
    except Exception: pass
    try: srv.serve_forever()
    except KeyboardInterrupt: print('\nbye')

if __name__ == '__main__': main()

