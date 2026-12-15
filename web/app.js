(function () {
  'use strict';
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const esc = (s) => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const setTxt = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };

  async function api(path, opts) {
    opts = opts || {};
    const h = Object.assign({'Content-Type': 'application/json'}, opts.headers || {});
    const r = await fetch(path, Object.assign({}, opts, {headers: h}));
    let d = null;
    try { d = await r.json(); } catch (e) {}
    if (!r.ok) throw new Error(d && d.error ? d.error : ('HTTP ' + r.status));
    return d;
  }

  let activeTab = 'overview', TH = null, LIGHT = null;

  function switchTab(name) {
    if (activeTab === 'pressure' && name !== 'pressure') stopPressure();
    activeTab = name;
    $$('#tabs button').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
    $$('.tab').forEach(s => s.classList.toggle('show', s.id === 'tab-' + name));
  }
  $$('#tabs button').forEach(b => b.addEventListener('click', () => switchTab(b.dataset.tab)));

  // ---------------- status ----------------
  let lastStatus = null;
  async function loadStatus() {
    const pill = $('#conn');
    try {
      const s = await api('/api/status');
      lastStatus = s;
      if (!s.connected) {
        pill.textContent = '未连接'; pill.className = 'pill err';
        setTxt('ov-status', s.error || '未连接');
        return s;
      }
      pill.textContent = '● 已连接 · ' + s.device.name; pill.className = 'pill ok';
      setTxt('ov-name', s.device.name);
      setTxt('ov-fw', s.device.firmware);
      setTxt('ov-status', s.heartbeat.status);
      setTxt('ov-serial', s.device.serial_hex);
      setTxt('ov-port', s.port || '');
      setTxt('ov-rev', s.device.revision);
      setTxt('ov-lib', s.device.lib + ' / ' + s.device.protocol);
      setTxt('ov-intervals', s.intervals.sensor_ms + ' ms / ' + s.intervals.keydata_ms + ' ms');
      try { const pm = await api('/api/profile-memory'); setTxt('ov-pmem', pm.used + ' / ' + pm.total + ' blocks used (' + pm.free + ' free)'); } catch (e) {}
      return s;
    } catch (e) {
      pill.textContent = '无法连接'; pill.className = 'pill err';
      setTxt('ov-status', String(e.message || e));
      return null;
    }
  }
  $('#ov-refresh').addEventListener('click', () => loadStatus());

  // ---------------- settings backup / restore ----------------
  $('#bk-export').addEventListener('click', async () => {
    try {
      const d = await api('/api/settings/export');
      const blob = new Blob([JSON.stringify(d, null, 2)], {type: 'application/json'});
      const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
      a.download = 'nml-force95-backup-' + Date.now() + '.json'; a.click(); URL.revokeObjectURL(a.href);
      setMsg('bk-msg', '✓ 已导出设置文件', 'ok');
    } catch (e) { setMsg('bk-msg', '导出失败：' + e.message, 'err'); }
  });
  $('#bk-import').addEventListener('change', async (ev) => {
    const f = ev.target.files[0]; if (!f) return;
    try {
      let doc; try { doc = JSON.parse(await f.text()); } catch (e) { setMsg('bk-msg', '不是合法 JSON', 'err'); return; }
      if (!confirm('导入设置会覆盖当前阈值/校准/profile/灯光，继续？')) return;
      setMsg('bk-msg', '正在导入设置…');
      const r = await api('/api/settings/import', {method: 'POST', body: JSON.stringify(doc)});
      setMsg('bk-msg', r.ok ? '✓ 设置已恢复（读回验证通过）' : ('✗ 部分步骤失败：' + JSON.stringify(r.steps || r.error)), r.ok ? 'ok' : 'err');
      await loadStatus(); await loadThresholds(); await loadLight(); await loadActions(); await loadRapid();
    } catch (e) { setMsg('bk-msg', '导入失败：' + e.message, 'err'); }
  });

  $('#rs-restore').addEventListener('click', async () => {
    if (!confirm('恢复设备默认设置？会重置校准/灯光/阈值配置，并让设备重启重连（约 10 秒）。')) return;
    setMsg('rs-msg', '正在恢复设备默认设置… 设备会重启（约10秒）');
    try {
      const r = await api('/api/restore-defaults', {method: 'POST', body: '{}'});
      if (r.ok) { setMsg('rs-msg', '✓ 已恢复默认设置：' + (r.statuses || []).join('→'), 'ok'); setTimeout(() => location.reload(), 800); }
      else setMsg('rs-msg', '✗ ' + (r.error || JSON.stringify(r)), 'err');
    } catch (e) { setMsg('rs-msg', '失败：' + e.message, 'err'); }
  });

  // ---------------- thresholds ----------------
  function renderThresholdTable() {
    const tb = $('#th-table tbody');
    const q = ($('#th-search').value || '').trim().toLowerCase();
    tb.innerHTML = '';
    if (!TH) return;
    let shown = 0;
    for (const k of TH.keys) {
      const hay = (k.label + ' ' + k.code + ' ' + ('0x' + k.code.toString(16))) .toLowerCase();
      if (q && !hay.includes(q)) continue;
      shown++;
      const tr = document.createElement('tr');
      tr.dataset.code = k.code;
      tr.innerHTML = '<td>' + esc(k.label) + '</td>' +
        '<td class="mono">0x' + k.code.toString(16).toUpperCase().padStart(8, '0') + '</td>' +
        '<td>' + k.sensors.join(', ') + '</td>' +
        '<td>' + (k.down === null ? '—' : k.down) + '</td>' +
        '<td>' + (k.up === null ? '—' : k.up) + '</td>' +
        '<td><input type="number" min="11" max="100" value="' + (k.down === null ? 20 : k.down) + '"> ' +
        '<button class="th-apply">应用</button></td>';
      tb.appendChild(tr);
    }
    setTxt('th-meta', '共 ' + TH.keys.length + ' 键' + (q ? '，匹配 ' + shown : '') + ' · ' + TH.name + ' v' + TH.version.join('.'));
  }
  async function loadThresholds() {
    TH = await api('/api/thresholds');
    const tm = $('#th-mode'); if (tm) tm.value = String(TH.mode || 0);
    renderThresholdTable();
    buildPressureGrid();
    if ($('#ps-light-key')) fillSelFromKeys($('#ps-light-key'));
  }
  $('#th-mode-apply').addEventListener('click', async () => {
    try {
      setMsg('th-msg', '正在切换阈值模式…');
      const r = await api('/api/threshold-mode', {method: 'POST', body: JSON.stringify({mode: Number($('#th-mode').value)})});
      setMsg('th-msg', r.ok ? ('✓ 模式已切换为 ' + (r.mode === 1 ? 'Berserk 狂暴' : 'Normal 常规') + '（已套用该模式阈值预设）') : ('✗ ' + (r.error || '失败')), r.ok ? 'ok' : 'err');
      await loadThresholds();
    } catch (e) { setMsg('th-msg', '切换失败：' + e.message, 'err'); }
  });
  $('#th-search').addEventListener('input', renderThresholdTable);
  $('#th-reload').addEventListener('click', () => loadThresholds().catch(e => setMsg('th-msg', e.message, 'err')));
  $('#th-all-apply').addEventListener('click', async () => {
    const v = Number($('#th-all').value);
    if (!(v >= 11 && v <= 100)) { setMsg('th-msg', '全键阈值需 11–100', 'err'); return; }
    if (!confirm('把全部 95 键的下压阈值都设为 ' + v + '？')) return;
    try {
      const r = await api('/api/thresholds-all', {method: 'POST', body: JSON.stringify({value: v})});
      setMsg('th-msg', r.ok ? ('✓ 全部 ' + r.count + ' 键阈值已设为 ' + r.value + '（读回验证通过）') : ('✗ ' + JSON.stringify(r)), r.ok ? 'ok' : 'err');
      await loadThresholds();
    } catch (e) { setMsg('th-msg', '失败：' + e.message, 'err'); }
  });
  function setMsg(id, text, cls) {
    const m = document.getElementById(id); m.textContent = text; m.className = 'msg' + (cls ? ' ' + cls : '');
  }
  $('#th-table').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('button.th-apply');
    if (!btn) return;
    const tr = btn.closest('tr');
    const code = Number(tr.dataset.code);
    const value = Number(tr.querySelector('input').value);
    if (!(value >= 11 && value <= 100)) { setMsg('th-msg', '阈值需在 11–100 之间', 'err'); return; }
    btn.disabled = true;
    setMsg('th-msg', '正在写入 ' + (tr.children[0].textContent) + ' → ' + value + ' …');
    try {
      const r = await api('/api/thresholds', {method: 'POST', body: JSON.stringify({code, value})});
      if (r.ok) setMsg('th-msg', '✓ ' + r.label + '：' + r.before + ' → ' + r.after + '（读回验证通过）', 'ok');
      else setMsg('th-msg', '✗ 读回不匹配：' + r.label + ' now ' + r.after, 'err');
      await loadThresholds();
    } catch (e) { setMsg('th-msg', '写入失败：' + e.message, 'err'); }
    btn.disabled = false;
  });

  // ---------------- pressure ----------------
  const PCELLS = new Map();
  let plLast = 0, plBusy = false;
  function hsl2hex(h, s, l) {
    s /= 100; l /= 100;
    const am = s * Math.min(l, 1 - l);
    const f = n => {
      const k = (n + h / 30) % 12;
      const x = l - am * Math.max(-1, Math.min(k - 3, Math.min(9 - k, 1)));
      return Math.round(255 * x).toString(16).padStart(2, '0');
    };
    return '#' + f(0) + f(8) + f(4);
  }
  function buildPressureGrid() {
    const grid = $('#ps-grid'); grid.innerHTML = ''; PCELLS.clear();
    if (!TH) { grid.textContent = '没有阈值表，先打开「压力阈值」页刷新。'; return; }
    for (const k of TH.keys) {
      const el = document.createElement('div'); el.className = 'pk'; el.dataset.code = k.code;
      el.innerHTML = '<span class="pl">' + esc(k.label) + '</span><div class="pbar"><i></i></div><span class="pv">0</span>';
      grid.appendChild(el);
      PCELLS.set(k.code, {bar: el.querySelector('i'), val: el.querySelector('.pv')});
    }
  }
  let es = null;
  function startPressure() {
    if (es) es.close();
    es = new EventSource('/api/stream?source=keydata');
    es.onmessage = (ev) => {
      let d; try { d = JSON.parse(ev.data); } catch (e) { return; }
      const active = new Map();
      for (const k of (d.keys || [])) active.set(k[0], k[1]);
      for (const [code, cell] of PCELLS) {
        const lv = active.get(code) || 0;
        cell.bar.style.width = Math.max(0, Math.min(100, lv)) + '%';
        cell.val.textContent = lv;
      }
      if ($('#ps-light').checked && $('#ps-light-key').value) {
        const pcode = Number($('#ps-light-key').value);
        const plv = Math.max(0, Math.min(100, active.get(pcode) || 0));
        const now = Date.now();
        if (now - plLast >= 60 && !plBusy) {
          plLast = now; plBusy = true;
          const col = hsl2hex(210 - 2.1 * plv, 100, 30 + 25 * plv / 100);
          fetch('/api/light-frame', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({colors: Array(13).fill(col)})})
            .catch(() => {}).finally(() => { plBusy = false; });
        }
      }
      setTxt('ps-meta', '帧 ' + d.n + ' · ' + new Date(d.t * 1000).toLocaleTimeString());
    };
    es.onerror = () => { if (es) setTxt('ps-meta', '连接中断，正在重试…'); };
    $('#ps-toggle').textContent = '停止压感监控';
    $('#ps-toggle').classList.add('danger');
  }
  function stopPressure() {
    if (es) { es.close(); es = null; }
    if (PCELLS.size) for (const cell of PCELLS.values()) { cell.bar.style.width = '0%'; cell.val.textContent = '0'; }
    $('#ps-toggle').textContent = '开始压感监控';
    $('#ps-toggle').classList.remove('danger');
    setTxt('ps-meta', '未开始');
  }
  $('#ps-toggle').addEventListener('click', () => { if (es) stopPressure(); else startPressure(); });

  // ---------------- lighting ----------------
  let lightBusy = false;
  async function loadLight() {
    LIGHT = await api('/api/light');
    const s = LIGHT.state, c = LIGHT.capabilities;
    setTxt('li-mode', s.mode_name);
    setTxt('li-br', String(s.brightness));
    setTxt('li-rgb', s.rgb);
    setTxt('li-owner', s.owner_name);
    setTxt('li-profile', s.name + ' · Id ' + s.id + ' · role ' + s.role_name);
    setTxt('li-cap', 'LED ' + c.led_count + ' · 背光 ' + c.backlight_count + ' · KeyRGB ' + c.key_rgb_count + ' · 最大帧 ' + c.max_frame_bytes + ' B · ' + c.min_update_interval_ms + ' ms');
    const br = $('#light-br'); if (br) br.value = s.brightness || 51;
    const bv = $('#light-brval'); if (bv) bv.textContent = br.value;
    const co = $('#light-color'); if (co) co.value = s.rgb || '#ffffff';
    const mo = $('#light-mode'); if (mo) mo.value = String(s.mode || 0);
    const spd = $('#light-speed'); if (spd) spd.value = s.speed || 20;
  }
  async function lightAction(action) {
    if (lightBusy) return; lightBusy = true;
    setMsg('li-msg', '正在发送 ' + action + ' …');
    try {
      const body = {action: action, store: true};
      if (action !== 'off') {
        body.brightness = Number($('#light-br').value);
        body.rgb = $('#light-color').value;
        body.speed = Number($('#light-speed').value);
        if (action === 'set') body.mode = Number($('#light-mode').value);
      }
      const r = await api('/api/light', {method: 'POST', body: JSON.stringify(body)});
      setMsg('li-msg', r.ok ? '✓ ' + action + ' 成功：' + r.state.mode_name + ' / 亮度 ' + r.state.brightness : '✗ 状态校验失败', r.ok ? 'ok' : 'err');
      await loadLight();
    } catch (e) { setMsg('li-msg', '失败：' + e.message, 'err'); }
    lightBusy = false;
  }
  $('#light-off').addEventListener('click', () => lightAction('off'));
  $('#light-on').addEventListener('click', () => lightAction('on'));
  $('#light-apply').addEventListener('click', () => lightAction('set'));
  $('#light-br').addEventListener('input', e => setTxt('light-brval', e.target.value));

  // ---------------- pressure actions (KeyMacro zones) ----------------
  let AC = null;
  function fillSelFromKeys(sel) {
    if (!sel) return; const cur = sel.value; sel.innerHTML = '';
    for (const k of TH.keys) {
      const o = document.createElement('option'); o.value = k.code; o.textContent = k.label + ' · 0x' + k.code.toString(16).toUpperCase();
      sel.appendChild(o);
    }
    if (cur) sel.value = cur;
  }
  function renderActions() {
    const box = $('#ac-list'); if (!box) return; box.innerHTML = '';
    if (!AC || !AC.keys.length) { box.innerHTML = '<p class="note">当前没有压力动作 union（profile 为空）。</p>'; return; }
    for (const u of AC.keys) {
      const div = document.createElement('div'); div.className = 'acrow'; div.dataset.code = u.code;
      let zs = '';
      for (const z of u.zones) {
        const l = Math.round((z.start || 0) * 100), r = Math.round((z.end == null ? 1 : z.end) * 100);
        let what = z.kind;
        if (z.kind === 'keymacro') what = 'KeyMacro → ' + (z.out_labels && z.out_labels.length ? z.out_labels.join(' / ') : '?');
        if (z.kind === 'pressure_toggle') what = 'PressureToggle 锁' + Math.round((z.end == null ? 1 : z.end) * 100) + '%';
        if (z.kind === 'gamepad') { const gn = {4278255617:'A',4278255618:'B',4278255619:'X',4278255620:'Y',4278255621:'LB',4278255622:'RB',4278255623:'Back',4278255624:'Start',4278255625:'L3',4278255626:'R3',4278255627:'Guide',4278255680:'DPAD_UP',4278255681:'DPAD_RIGHT',4278255682:'DPAD_DOWN',4278255683:'DPAD_LEFT'}; what = 'Gamepad ' + (z.gp_codes || []).map(c => gn[c] || ('0x' + c.toString(16))).join(' / '); }
        if (z.kind === 'analog') { const an = z.analog || {}; const anames = {4278255664:'GAMEPAD_X', 4278255665:'GAMEPAD_Y', 4278255666:'GAMEPAD_Z', 4278255667:'GAMEPAD_RX', 4278255668:'GAMEPAD_RY', 4278255669:'GAMEPAD_RZ'}; what = 'Analog ' + (anames[an.code] || ('0x' + Number(an.code || 0).toString(16))) + (an.positive ? ' +' : ' −'); }
        if (z.kind === 'rapid_trigger') what = 'RapidTrigger Δ' + z.rt.down + '/' + z.rt.up;
        zs += '<span class="zone">' + l + '–' + r + '% : ' + esc(what) + '</span> ';
      }
      div.innerHTML = '<b>' + esc(u.label) + '</b> <span class="mono">0x' + u.code.toString(16).toUpperCase() + '</span> ' +
        zs + ' <button class="ac-remove danger">移除</button>';
      box.appendChild(div);
    }
  }
  async function loadActions() {
    AC = await api('/api/pressure');
    renderActions();
    for (const id of ['#ac-key', '#ac-low', '#ac-high', '#ac-release-out']) fillSelFromKeys($(id));
  }
  $('#ac-reload').addEventListener('click', () => loadActions().catch(e => setMsg('ac-msg', e.message, 'err')));
  $('#ac-apply').addEventListener('click', async () => {
    try {
      const typ = $('#ac-type').value;
      const key = Number($('#ac-key').value); const split = Number($('#ac-split').value);
      const low = Number($('#ac-low').value), high = Number($('#ac-high').value);
      if (!(split >= 11 && split <= 100)) { setMsg('ac-msg', '分割点/锁定 % 需 11–100', 'err'); return; }
      let body;
      const zopts = {settling: Number($('#ac-settle').value) || 0, exclusive: $('#ac-excl').checked, vibration: $('#ac-vib').checked};
      if (typ === 'toggle') {
        body = {action: 'toggle', key: key, lock: split, opts: zopts};
      } else if (typ === 'analog') {
        body = {action: 'analog', key: key, code: Number($('#ac-axis').value), positive: $('#ac-dir').value === '1', opts: zopts};
      } else if (typ === 'gamepad') {
        body = {action: 'gamepad', key: key, code: Number($('#ac-gp').value), opts: zopts};
      } else if (typ === 'release') {
        body = {action: 'release', key: key, out: Number($('#ac-release-out').value), opts: zopts};
      } else if (typ === 'case') {
        body = {action: 'case', key: key, out: low, split: split / 100};
      } else if (typ === 'media') {
        body = {action: 'media', key: key, code: Number($('#ac-media').value), opts: zopts};
      } else if (typ === 'mouse') {
        body = {action: 'mouse', key: key, code: Number($('#ac-mouse').value), opts: zopts};
      } else if (typ === 'case_release') {
        body = {action: 'case_release', key: key, out: low, split: split / 100};
      } else if (typ === 'sequence') {
        const toks = ($('#ac-seq').value || '').split(/[\s,]+/).filter(Boolean);
        const items = []; let gap = 30;
        for (const t of toks) {
          if (/^\d+$/.test(t)) { gap = Number(t); continue; }
          const kk = (TH && TH.keys || []).find(k => (k.label || '').toUpperCase() === t.toUpperCase());
          if (!kk) { setMsg('ac-msg', '未知键：' + t, 'err'); return; }
          items.push({code: kk.code, gap: gap});
        }
        if (!items.length) { setMsg('ac-msg', '请输入序列（如 A 30 B）', 'err'); return; }
        body = {action: 'sequence', key: key, items: items};
      } else {
        if (!(split <= 99)) { setMsg('ac-msg', 'KeyMacro 分割点需 11–99', 'err'); return; }
        const zones = [{start: 0, end: split / 100, out: low}, {start: split / 100, end: 1, out: high}].map(z => Object.assign({}, z, zopts));
        body = {action: 'set', key: key, zones: zones};
      }
      setMsg('ac-msg', '正在应用压力动作…');
      const r = await api('/api/pressure', {method: 'POST', body: JSON.stringify(body)});
      setMsg('ac-msg', r.ok ? '✓ 已应用（读回验证通过）' : ('✗ ' + (r.error || '失败')), r.ok ? 'ok' : 'err');
      await loadActions();
    } catch (e) { setMsg('ac-msg', '失败：' + e.message, 'err'); }
  });
  $('#ac-list').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button.ac-remove'); if (!b) return;
    const code = Number(b.closest('.acrow').dataset.code);
    const r = await api('/api/pressure', {method: 'POST', body: JSON.stringify({action: 'remove', key: code})});
    setMsg('ac-msg', r.ok ? '✓ 已移除该键的 union' : ('✗ ' + (r.error || '失败')), r.ok ? 'ok' : 'err');
    await loadActions();
  });
  $('#ac-clear').addEventListener('click', async () => {
    if (!confirm('清空整个 profile？（当前 profile 会重置成默认）')) return;
    const r = await api('/api/pressure', {method: 'POST', body: JSON.stringify({action: 'clear'})});
    setMsg('ac-msg', r.ok ? '✓ profile 已清空' : ('✗ ' + (r.error || '失败')), r.ok ? 'ok' : 'err');
    await loadActions();
  });

  // ---------------- rapid trigger (S-RT) ----------------
  let RT = null;
  function rtKeyOptions() {
    const sel = $('#rt-key'); if (!sel || !TH) return;
    const cur = sel.value; sel.innerHTML = '';
    for (const k of TH.keys) {
      if (RT && (RT.keys || []).some(x => x.code === k.code)) continue;
      const o = document.createElement('option');
      o.value = k.code; o.textContent = k.label + ' · 0x' + k.code.toString(16).toUpperCase();
      sel.appendChild(o);
    }
    if (cur) sel.value = cur;
  }
  function renderRapid() {
    const tb = $('#rt-table tbody'); if (!tb) return; tb.innerHTML = '';
    if (!RT) return;
    setTxt('rt-prof', RT.profile_name ? RT.profile_name : '(空)');
    setTxt('rt-count', String((RT.keys || []).length));
    for (const k of (RT.keys || [])) {
      const tr = document.createElement('tr'); tr.dataset.code = k.code;
      tr.innerHTML = '<td>' + esc(k.label) + '</td>' +
        '<td class="mono">0x' + k.code.toString(16).toUpperCase().padStart(8, '0') + '</td>' +
        '<td>' + k.threshold + '</td><td>' + k.delta_down + '</td><td>' + k.delta_up + '</td>' +
        '<td><button class="rt-remove danger">移除</button></td>';
      tb.appendChild(tr);
    }
    rtKeyOptions();
  }
  async function loadRapid() {
    RT = await api('/api/rapid');
    renderRapid();
    if (RT.has_other) setMsg('rt-msg', '当前 profile 还含非快速触发配置（应用 RT 时会保留）。', 'ok');
  }
  async function rtApply(items) {
    setMsg('rt-msg', '正在应用快速触发配置…');
    try {
      const r = await api('/api/rapid', {method: 'POST', body: JSON.stringify({items})});
      if (r.ok) setMsg('rt-msg', '✓ 已应用 ' + (r.keys || []).length + ' 个快速触发键（读回验证通过）', 'ok');
      else setMsg('rt-msg', '✗ ' + (r.error || '失败'), 'err');
      await loadRapid();
    } catch (e) { setMsg('rt-msg', '失败：' + e.message, 'err'); }
  }
  $('#rt-add').addEventListener('click', async () => {
    if (!RT) return;
    const code = Number($('#rt-key').value);
    const threshold = Number($('#rt-threshold').value);
    const dd = Number($('#rt-ddown').value), du = Number($('#rt-dup').value);
    if (!code) { setMsg('rt-msg', '没有可选的键（可能都已设为快速触发）', 'err'); return; }
    if (!(threshold >= 11 && threshold <= 100)) { setMsg('rt-msg', '阈值需 11–100', 'err'); return; }
    if (!(dd >= 1 && dd <= 50 && du >= 1 && du <= 50)) { setMsg('rt-msg', 'Δ按下/Δ抬起 需 1–50', 'err'); return; }
    const items = (RT.keys || []).filter(k => k.code !== code).map(k => ({code: k.code, threshold: k.threshold, delta_down: k.delta_down, delta_up: k.delta_up}));
    items.push({code, threshold, delta_down: dd, delta_up: du});
    await rtApply(items);
  });
  $('#rt-table').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button.rt-remove'); if (!b || !RT) return;
    const code = Number(b.closest('tr').dataset.code);
    const items = (RT.keys || []).filter(k => k.code !== code).map(k => ({code: k.code, threshold: k.threshold, delta_down: k.delta_down, delta_up: k.delta_up}));
    await rtApply(items);
  });
  $('#rt-clear').addEventListener('click', async () => {
    if (!confirm('清空所有快速触发配置？（会重置设备 profile）')) return;
    try {
      const r = await api('/api/rapid', {method: 'POST', body: JSON.stringify({clear: true})});
      setMsg('rt-msg', r.ok ? '✓ 快速触发配置已清空' : '✗ ' + (r.error || '失败'), r.ok ? 'ok' : 'err');
      await loadRapid();
    } catch (e) { setMsg('rt-msg', '失败：' + e.message, 'err'); }
  });
  $('#rt-reload').addEventListener('click', () => loadRapid().catch(e => setMsg('rt-msg', e.message, 'err')));

  // ---------------- SOCD ----------------
  let socdChoices = [];
  function fillSocdSelects() {
    const a = $('#socd-primary'), b = $('#socd-secondary');
    if (!a || !b || socdChoices.length) return;
    if (!TH) return;
    socdChoices = TH.keys.map(k => ({code: k.code, label: k.label}));
    for (const sel of [a, b]) {
      sel.innerHTML = '';
      for (const k of socdChoices) {
        const o = document.createElement('option'); o.value = k.code; o.textContent = k.label + ' · 0x' + k.code.toString(16).toUpperCase();
        sel.appendChild(o);
      }
    }
    const ka = socdChoices.find(k => k.label === 'A'), kd = socdChoices.find(k => k.label === 'D');
    if (ka) a.value = ka.code; if (kd) b.value = kd.code;
  }
  async function loadSocd() {
    fillSocdSelects();
    try {
      const p = $('#socd-primary').value || '458756', s = $('#socd-secondary').value || '458759';
      const r = await api('/api/socd?primary=' + p + '&secondary=' + s);
      $('#socd-state').textContent = JSON.stringify(r, null, 2);
      if (r.found) {
        setMsg('socd-msg', '已读取：' + (r.enabled ? '启用 ' : '未启用 ') + (['Off','Last Win','First Win','Neutral','Max Priority'][r.strategy] || r.strategy), 'ok');
        $('#socd-strategy').value = String(r.strategy); $('#socd-enabled').checked = !!r.enabled;
      } else {
        setMsg('socd-msg', 'pair not found — 点「应用 SOCD」会创建这个 pair。 ' + (r.error || ''), 'err');
      }
    } catch (e) { setMsg('socd-msg', '读取失败：' + e.message, 'err'); }
  }
  $('#socd-read').addEventListener('click', loadSocd);
  $('#socd-apply').addEventListener('click', async () => {
    try {
      const body = {primary: Number($('#socd-primary').value), secondary: Number($('#socd-secondary').value),
                    strategy: Number($('#socd-strategy').value), enabled: $('#socd-enabled').checked};
      const r = await api('/api/socd', {method: 'POST', body: JSON.stringify(body)});
      setMsg('socd-msg', r.ok ? '✓ SOCD 已应用（读回验证通过）' : ('✗ ' + (r.error || '失败')), r.ok ? 'ok' : 'err');
      $('#socd-state').textContent = JSON.stringify(r, null, 2);
    } catch (e) { setMsg('socd-msg', '应用失败：' + e.message, 'err'); }
  });

  // ---------------- zero calibration ----------------
  $('#calib-start').addEventListener('click', async () => {
    const btn = $('#calib-start'); if (btn.disabled) return;
    btn.disabled = true;
    setMsg('calib-msg', '校准中… 请勿按键 / 移动键盘（约10秒）');
    $('#calib-result').textContent = '';
    try {
      const r = await api('/api/calibrate', {method: 'POST', body: '{}'});
      if (r.ok) setMsg('calib-msg', '✓ 已校准 ' + r.calibrated + ' 个传感器，忽略 ' + Object.keys(r.ignored || {}).length + ' 个（读回验证通过）', 'ok');
      else setMsg('calib-msg', '✗ 校准未完成 [' + r.phase + ']: ' + (r.error || ''), 'err');
      $('#calib-result').textContent = JSON.stringify(r, null, 2);
    } catch (e) { setMsg('calib-msg', '校准失败：' + e.message, 'err'); }
    btn.disabled = false;
  });

  // ---------------- boot ----------------
  window.addEventListener('DOMContentLoaded', async () => {
    $('#foot-url').textContent = location.origin;
    await loadStatus();
    try { await loadThresholds(); } catch (e) { setMsg('th-msg', '读取阈值失败：' + e.message, 'err'); }
    try { await loadLight(); } catch (e) { setMsg('li-msg', '读取灯光失败：' + e.message, 'err'); }
    try { await loadRapid(); } catch (e) { setMsg('rt-msg', '读取快速触发失败：' + e.message, 'err'); }
    fillSocdSelects(); loadSocd();
    try { await loadActions(); } catch (e) { setMsg('ac-msg', '读取压力动作失败：' + e.message, 'err'); }
    setInterval(() => { if (activeTab === 'overview' && !es) loadStatus(); }, 5000);
  });
})();

  // ---------------- raw ADC sensor matrix ----------------
  $('#adc-refresh').addEventListener('click', async () => {
    setTxt('adc-meta', '读取中…');
    try {
      const a = await api('/api/sensor?duration=0.3');
      if (!a) { setTxt('adc-meta', '未读到 Sensor 帧'); return; }
      setTxt('adc-meta', a.count + ' 值 · ' + a.drive_lines + '×' + a.sense_lines + ' · ' + a.resolution + '-bit · frames ' + a.frames + ' · min ' + a.min + ' max ' + a.max + ' mean ' + a.mean);
      const g = $('#adc-grid'); g.innerHTML = '';
      const mx = Math.max(1, a.max);
      a.values.forEach((v, i) => {
        const d = document.createElement('div'); d.className = 'adccell';
        const t = Math.min(1, v / mx);
        d.style.background = 'rgba(79,216,200,' + (0.08 + 0.6 * t).toFixed(3) + ')';
        d.textContent = v;
        d.title = '#' + i + ' ADC=' + v + ' flags=' + a.flags[i];
        g.appendChild(d);
      });
    } catch (e) { setTxt('adc-meta', '读取失败：' + (e.message || e)); }
  });

  // ---------------- config preset library ----------------
  async function loadProfiles() {
    try {
      const r = await api('/api/profiles');
      const el = $('#pf-list'); el.innerHTML = '';
      if (!r.profiles || !r.profiles.length) { el.innerHTML = '<span class="note">还没有预设。</span>'; return; }
      r.profiles.forEach(p => {
        const row = document.createElement('div'); row.className = 'toolbar';
        const nm = document.createElement('span'); nm.className = 'meta';
        nm.textContent = p.name + (p.saved_at ? ' · ' + p.saved_at : '');
        const lb = document.createElement('button'); lb.textContent = '载入'; lb.dataset.act = 'load'; lb.dataset.name = p.name;
        const db = document.createElement('button'); db.textContent = '删除'; db.className = 'danger'; db.dataset.act = 'delete'; db.dataset.name = p.name;
        row.appendChild(nm); row.appendChild(lb); row.appendChild(db); el.appendChild(row);
      });
    } catch (e) { setMsg('pf-msg', '读取预设失败：' + e.message, 'err'); }
  }
  $('#pf-save').addEventListener('click', async () => {
    const name = $('#pf-name').value.trim();
    if (!name) { setMsg('pf-msg', '请输入预设名称', 'err'); return; }
    try {
      const r = await api('/api/profiles/save', {method: 'POST', body: JSON.stringify({name})});
      setMsg('pf-msg', r.ok ? '✓ 已保存预设：' + r.name : ('✗ ' + JSON.stringify(r)), r.ok ? 'ok' : 'err');
      await loadProfiles();
    } catch (e) { setMsg('pf-msg', '保存失败：' + e.message, 'err'); }
  });
  $('#pf-list').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button[data-act]'); if (!b) return;
    const name = b.dataset.name;
    if (b.dataset.act === 'load') {
      if (!confirm('载入预设「' + name + '」会覆盖当前阈值/校准/profile/灯光，继续？')) return;
      setMsg('pf-msg', '正在载入预设…');
      try {
        const r = await api('/api/profiles/load', {method: 'POST', body: JSON.stringify({name})});
        setMsg('pf-msg', r.ok ? '✓ 已载入预设：' + name : ('✗ ' + JSON.stringify(r.steps || r.error)), r.ok ? 'ok' : 'err');
        await loadStatus(); await loadThresholds(); await loadLight(); await loadActions(); await loadRapid();
      } catch (e) { setMsg('pf-msg', '载入失败：' + e.message, 'err'); }
    } else {
      if (!confirm('删除预设「' + name + '」？')) return;
      try {
        const r = await api('/api/profiles/delete', {method: 'POST', body: JSON.stringify({name})});
        setMsg('pf-msg', r.ok ? '已删除' : ('✗ ' + r.error), r.ok ? 'ok' : 'err');
        await loadProfiles();
      } catch (e) { setMsg('pf-msg', '删除失败：' + e.message, 'err'); }
    }
  });
  loadProfiles();

  // ---------------- auto mode (frontmost app -> preset) ----------------
  async function loadAuto() {
    try {
      const r = await api('/api/auto');
      $('#auto-enabled').checked = !!r.enabled;
      const f = r.frontmost || {};
      setTxt('auto-front', '前台: ' + (f.name || '?') + ' (' + (f.bundle_id || '') + ')');
      try {
        const pr = await api('/api/profiles'); const sel = $('#auto-preset'); const cur = sel.value;
        sel.innerHTML = ''; (pr.profiles || []).forEach(p => { const o = document.createElement('option'); o.value = p.name; o.textContent = p.name; sel.appendChild(o); });
        if (cur && Array.from(sel.options).some(o => o.value === cur)) sel.value = cur;
      } catch (e) {}
      const el = $('#auto-list'); el.innerHTML = '';
      const bs = r.bindings || {};
      Object.keys(bs).forEach(bid => {
        const row = document.createElement('div'); row.className = 'toolbar';
        const t = document.createElement('span'); t.className = 'meta';
        t.textContent = (bs[bid].app_name || '?') + ' (' + bid + ') → ' + bs[bid].preset;
        const u = document.createElement('button'); u.textContent = '解绑'; u.dataset.bid = bid;
        u.className = 'auto-unbind';
        row.appendChild(t); row.appendChild(u); el.appendChild(row);
      });
    } catch (e) { setMsg('auto-msg', '读取自动模式失败：' + e.message, 'err'); }
  }
  $('#auto-enabled').addEventListener('change', async (ev) => {
    try {
      const r = await api('/api/auto', {method: 'POST', body: JSON.stringify({action: 'enable', enabled: ev.target.checked})});
      setMsg('auto-msg', r.ok ? ('自动模式已' + (r.enabled ? '启用' : '停用')) : ('✗ ' + JSON.stringify(r)), r.ok ? 'ok' : 'err');
      await loadAuto();
    } catch (e) { setMsg('auto-msg', '切换失败：' + e.message, 'err'); }
  });
  $('#auto-bind').addEventListener('click', async () => {
    const preset = $('#auto-preset').value;
    if (!preset) { setMsg('auto-msg', '请先在配置预设库保存一个预设', 'err'); return; }
    try {
      const r = await api('/api/auto', {method: 'POST', body: JSON.stringify({action: 'bind', preset})});
      setMsg('auto-msg', r.ok ? ('✓ 已绑定 ' + preset) : ('✗ ' + (r.error || '失败')), r.ok ? 'ok' : 'err');
      await loadAuto();
    } catch (e) { setMsg('auto-msg', '绑定失败：' + e.message, 'err'); }
  });
  $('#auto-list').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button.auto-unbind'); if (!b) return;
    try {
      const r = await api('/api/auto', {method: 'POST', body: JSON.stringify({action: 'unbind', bundle_id: b.dataset.bid})});
      setMsg('auto-msg', r.ok ? '已解绑' : ('✗ ' + r.error), r.ok ? 'ok' : 'err');
      await loadAuto();
    } catch (e) { setMsg('auto-msg', '解绑失败：' + e.message, 'err'); }
  });
  loadAuto();

  $('#ac-gp-default').addEventListener('click', async () => {
    if (!confirm('应用推荐的手柄默认映射？WASD 摇杆 / J K L I → ABXY / Q E → LB RB / Enter Esc → Start Back')) return;
    try {
      const r = await api('/api/pressure', {method: 'POST', body: JSON.stringify({action: 'gamepad_auto'})});
      setMsg('ac-msg', r.ok ? '✓ 已应用手柄默认映射' : ('✗ ' + (r.error || JSON.stringify(r))), r.ok ? 'ok' : 'err');
      await loadActions();
    } catch (e) { setMsg('ac-msg', '应用失败：' + e.message, 'err'); }
  });

  $('#vib-test').addEventListener('click', async () => {
    try {
      setMsg('vib-msg', '正在发送震动测试…');
      const r = await api('/api/vibration-test', {method: 'POST', body: JSON.stringify({enable: 1, duty: 30, frequency: 100, duration: 100})});
      setMsg('vib-msg', r.ok ? '✓ 已发送 100ms 震动测试（Duty30/Freq100）' : ('✗ ' + (r.error || '失败')), r.ok ? 'ok' : 'err');
    } catch (e) { setMsg('vib-msg', '失败：' + e.message, 'err'); }
  });

  $('#cap-refresh').addEventListener('click', async () => {
    try {
      const c = await api('/api/capabilities');
      const hs = (c.hid_support || []).map(x => x.type + (x.reporting ? '✓' : '')).join(', ');
      setTxt('ov-cap', 'HID 支持: ' + hs + (c.hid_state ? ' | 当前: ' + c.hid_state.type : ''));
    } catch (e) { setTxt('ov-cap', '读取失败: ' + (e.message || e)); }
  });

  async function loadBuiltinProfiles() {
    try {
      const r = await api('/api/builtin-profiles'); const sel = $('#bp-select'); sel.innerHTML = '';
      (r.profiles || []).forEach(p => {
        const o = document.createElement('option'); o.value = p.id;
        o.textContent = (p.name || p.id) + ' · ' + p.unions + ' union · ' + p.cost + ' blocks' + (p.socd ? ' · SOCD' : '');
        sel.appendChild(o);
      });
    } catch (e) { setMsg('bp-msg', '读取内置配置失败：' + e.message, 'err'); }
  }
  $('#bp-apply').addEventListener('click', async () => {
    const id = $('#bp-select').value; if (!id) return;
    if (!confirm('应用官方内置配置「' + $('#bp-select').selectedOptions[0].textContent + '」？会覆盖当前 profile' + '，SRT 阈值会被 patch。')) return;
    try {
      setMsg('bp-msg', '正在应用内置配置…');
      const r = await api('/api/builtin-profiles/apply', {method: 'POST', body: JSON.stringify({id})});
      setMsg('bp-msg', r.ok ? ('✓ 已应用 ' + r.name + ' · ' + r.unions + ' unions') : ('✗ ' + (r.error || JSON.stringify(r))), r.ok ? 'ok' : 'err');
      await loadStatus(); await loadThresholds(); await loadLight(); await loadActions(); await loadRapid();
    } catch (e) { setMsg('bp-msg', '应用失败：' + e.message, 'err'); }
  });
  loadBuiltinProfiles();

  // ---------------- per-LED custom colors (13 backlight LEDs) ----------------
  (function () {
    const box = $('#lf-colors');
    for (let i = 0; i < 13; i++) {
      const c = document.createElement('input'); c.type = 'color'; c.id = 'lf-c-' + i;
      c.value = '#ffffff'; c.title = 'LED ' + i; box.appendChild(c);
    }
    $('#lf-apply').addEventListener('click', async () => {
      const colors = [];
      for (let i = 0; i < 13; i++) colors.push($('#lf-c-' + i).value);
      try {
        setMsg('lf-msg', '正在发送逐灯 frame…');
        const r = await api('/api/light-frame', {method: 'POST', body: JSON.stringify({colors})});
        setMsg('lf-msg', r.ok ? ('✓ 已应用逐灯颜色 (frame ' + r.frame_id + ')') : ('✗ 失败：' + (r.error || JSON.stringify(r))), r.ok ? 'ok' : 'err');
        await loadLight();
      } catch (e) { setMsg('lf-msg', '失败：' + e.message, 'err'); }
    });
  })();

  // ---------------- official action library (read-only) ----------------
  let LIB = null;
  function renderLib() {
    if (!LIB) return;
    const q = ($('#lib-search').value || '').toLowerCase();
    const rows = LIB.actions.filter(a => !q || (a.name + ' ' + a.category + ' ' + a.description).toLowerCase().includes(q));
    setTxt('lib-meta', rows.length + ' / ' + LIB.count + ' 个动作 · 分类: ' + LIB.categories.join(', '));
    const el = $('#lib-list'); el.innerHTML = '';
    const tb = document.createElement('table'); tb.className = 'kv';
    rows.forEach(a => {
      const tr = document.createElement('tr');
      const c1 = document.createElement('td'); c1.textContent = a.category;
      const c2 = document.createElement('td'); c2.innerHTML = '<b>' + a.name.replace(/[<>&]/g, '') + '</b><br><span class="note">' + (a.description || '').replace(/[<>&]/g, '') + '</span>';
      tr.appendChild(c1); tr.appendChild(c2); tb.appendChild(tr);
    });
    el.appendChild(tb);
  }
  async function loadActionLibrary() {
    try { LIB = await api('/api/action-library'); renderLib(); }
    catch (e) { setTxt('lib-meta', '读取失败: ' + e.message); }
  }
  $('#lib-search').addEventListener('input', renderLib);
  loadActionLibrary();

  $('#cfu-ver').addEventListener('click', async () => {
    try {
      setMsg('cfu-msg', '正在读 CFU version report…');
      const r = await api('/api/cfu/version');
      setMsg('cfu-msg', r.ok ? ('✓ CFU fw ' + r.firmware_version + ' (protocol ' + r.protocol_version + ', components ' + r.component_count + ')') : ('✗ ' + r.error), r.ok ? 'ok' : 'err');
    } catch (e) { setMsg('cfu-msg', '失败：' + e.message, 'err'); }
  });

  $('#ac-case-batch').addEventListener('click', async () => {
    if (!confirm('给 A–N 14 个字母应用手机式大小写（轻按小写 / 重按大写）？受 ProfileMemory 限制只能 14 个（每个 436 blocks）。')) return;
    try {
      const r = await api('/api/pressure', {method: 'POST', body: JSON.stringify({action: 'case_batch', split: 0.5})});
      setMsg('ac-msg', r.ok ? '✓ 已应用 A–N 批量手机大小写' : ('✗ ' + (r.error || JSON.stringify(r))), r.ok ? 'ok' : 'err');
      await loadActions();
    } catch (e) { setMsg('ac-msg', '失败：' + e.message, 'err'); }
  });

  $('#ps-light').addEventListener('change', (ev) => {
    if (ev.target.checked) { if (!es) startPressure(); }
    else fetch('/api/light', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({action: 'off'})});
  });

  $('#ac-case-half').addEventListener('click', async () => {
    if (!confirm('实验：给 A–Z 26 个字母设「只有 0.5–1.0 高压区 = Shift+字母」；0–0.5 低区留给设备默认（需实按确认是否小写）。每字母 236 blocks，26 个 6136 / 6480。')) return;
    try {
      const r = await api('/api/pressure', {method: 'POST', body: JSON.stringify({action: 'case_batch_half', split: 0.5})});
      setMsg('ac-msg', r.ok ? '✓ 已应用 26 字母半区大小写 (used 6136)' : ('✗ ' + (r.error || JSON.stringify(r))), r.ok ? 'ok' : 'err');
      await loadActions();
    } catch (e) { setMsg('ac-msg', '失败：' + e.message, 'err'); }
  });
