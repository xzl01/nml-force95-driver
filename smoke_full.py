#!/usr/bin/env python3
"""Full device regression smoke for the NML Force 95 macOS driver (round 29)."""
import time
import nml_api as A, nml_pressure as P, nml_rapid as R, nml_socd as S, nml_backup as B

def chk(name, cond, extra=''):
    print(('PASS ' if cond else 'FAIL ') + name + (' ' + str(extra) if extra else ''))
    if not cond: raise SystemExit(1)

P.pressure_clear(); A.set_all_thresholds(20); A.light_apply('off', store=True)
s = A.status_snapshot(); chk('status', s.get('connected') and s['heartbeat']['status'] == 'NORMAL', s['heartbeat']['status'])

r = A.set_threshold(458793, 25)
chk('threshold 25', r.get('ok') and [k['down'] for k in A.threshold_snapshot()['keys'] if k['label']=='Esc']==[25])
A.set_threshold(458793, 20)
chk('threshold 20', [k['down'] for k in A.threshold_snapshot()['keys'] if k['label']=='Esc']==[20])

r = A.light_apply('set', mode=2, brightness=51, rgb='#00ffff', store=False)
chk('light breathing', r.get('ok') and r['state']['mode_name']=='BREATHING')
A.light_apply('off', store=True)
chk('light off', A.light_snapshot()['state']['mode_name']=='OFF')

r = P.pressure_set_key(458793, [{'start':0,'end':0.5,'out':458756},{'start':0.5,'end':1,'out':458759}])
chk('keymacro set', r.get('ok') and len(P.pressure_snapshot()['keys'])==1)
P.pressure_clear()
chk('keymacro clear', len(P.pressure_snapshot()['keys'])==0)

r = R.rapid_trigger_apply([{'code':458810,'threshold':50,'delta_down':5,'delta_up':5}])
chk('rt apply', r.get('ok') and len(R.rapid_trigger_snapshot()['keys'])==1)
A.set_all_thresholds(20); P.pressure_clear()
chk('rt clear', len(R.rapid_trigger_snapshot()['keys'])==0)

r = S.socd_set(458756, 458759, 1, True)
g = S.socd_get(458756, 458759)
chk('socd set', g.get('found') and g.get('enabled') and g.get('strategy')==1, g)
S.socd_off(458756, 458759)
g = S.socd_get(458756, 458759)
chk('socd off', (not g.get('enabled')) if g.get('found') else True, g)

d = B.export_settings()
chk('backup export', all(k in d for k in ('keyconfig_b64','calibration_b64','profile_b64','lamp_state_b64')))

r = P.gamepad_auto_config()
chk('gamepad auto', r.get('ok') and len(P.pressure_snapshot()['keys'])==25)
P.pressure_clear()

time.sleep(0.3)
t = A.threshold_snapshot(); mem = A.profile_memory_snapshot()
chk('final state', t['mode']==0 and sorted(set(k['down'] for k in t['keys']))==[20]
    and len(P.pressure_snapshot()['keys'])==0 and A.light_snapshot()['state']['mode_name']=='OFF'
    and mem['used']==0 and A.status_snapshot()['heartbeat']['status']=='NORMAL')
print('SMOKE OK')

