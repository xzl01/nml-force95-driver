#!/usr/bin/env python3
"""Force95 Control - native macOS Tkinter GUI for the NML Force 95 (community, unofficial)."""
import queue, threading, time, statistics, json, traceback
import tkinter as tk
from tkinter import ttk, messagebox, colorchooser, filedialog
import nml_api as A
import nml_rapid as R
import nml_socd as S
import nml_pressure as P
import nml_backup as B
import nml_restore as RS
import nml_core as C
import force95ctl as ctl

BG = '#0d1015'; PANEL = '#151a23'; PANEL2 = '#1b2230'; BORDER = '#283141'
FG = '#e7ecf3'; MUTED = '#8a94a6'; ACCENT = '#4fd8c8'

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('NML Force 95 — Mac 驱动')
        self.geometry('1180x860')
        self.minsize(980, 640)
        self.configure(bg=BG)
        self._style()
        self.ps_thread = None; self.ps_stop = threading.Event(); self.psq = queue.Queue()
        self._uiq = queue.Queue()
        self.after(50, self._pump_ui)
        self.th_data = None; self.th_by_code = {}
        self.ps_items = []; self.light_state = None; self.light_rgb = '#ffffff'
        self._header()
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill='both', expand=True, padx=14, pady=(8, 12))
        self._tab_overview(); self._tab_pressure(); self._tab_thresholds()
        self._tab_light(); self._tab_rapid(); self._tab_actions(); self._tab_socd(); self._tab_tools(); self._tab_about()
        self.protocol('WM_DELETE_WINDOW', self._on_close)
        self.after(120, self.refresh_overview)
        self.after(400, self.load_thresholds)
        self.after(800, self.load_light)
        self.after(1100, self.load_rapid)
        self.after(1300, self.load_socd)
        self.after(1500, self.load_actions)

    def _style(self):
        s = ttk.Style(self)
        try: s.theme_use('clam')
        except Exception: pass
        s.configure('TFrame', background=BG)
        s.configure('TLabel', background=BG, foreground=FG)
        s.configure('TLabelframe', background=BG, foreground=MUTED)
        s.configure('TLabelframe.Label', background=BG, foreground=MUTED)
        s.configure('TNotebook', background=BG, borderwidth=0)
        s.configure('TNotebook.Tab', background=PANEL, foreground=MUTED, padding=(14, 7))
        s.map('TNotebook.Tab', background=[('selected', PANEL2)], foreground=[('selected', ACCENT)])
        s.configure('Treeview', background='#121924', fieldbackground='#121924', foreground=FG, rowheight=24)
        s.map('Treeview', background=[('selected', '#29475a')])
        s.configure('Treeview.Heading', background=PANEL2, foreground=MUTED)
        s.configure('TButton', background=PANEL2, foreground=FG, borderwidth=1)
        s.map('TButton', background=[('active', '#29394a')])
        s.configure('TEntry', fieldbackground='#0e131b', foreground=FG)
        s.configure('TCombobox', fieldbackground='#0e131b', foreground=FG)

    def _header(self):
        f = tk.Frame(self, bg=BG)
        f.pack(fill='x', padx=16, pady=(12, 0))
        left = tk.Label(f, text='NML  Force 95', bg=BG, fg=FG, font=('Helvetica', 20, 'bold'))
        left.pack(side='left')
        tk.Label(f, text=' · macOS 社区驱动', bg=BG, fg=MUTED, font=('Helvetica', 12)).pack(side='left')
        self.conn_var = tk.StringVar(value='连接中…')
        tk.Label(f, textvariable=self.conn_var, bg=BG, fg=ACCENT, font=('Helvetica', 12)).pack(side='right')

    def _tab(self, title):
        f = ttk.Frame(self.nb, padding=14); self.nb.add(f, text=title); return f

    # --------------------------------------------------------------- threading helpers
    def bg(self, fn, cb):
        def run():
            try: r = fn()
            except Exception as e: r = e
            self._uiq.put((cb, r))
        threading.Thread(target=run, daemon=True).start()

    def _pump_ui(self):
        try:
            while True:
                cb, r = self._uiq.get_nowait()
                try: cb(r)
                except Exception:
                    traceback.print_exc()
        except queue.Empty: pass
        self.after(50, self._pump_ui)

    # --------------------------------------------------------------- overview
    def _tab_overview(self):
        f = self._tab('总览')
        self.ov_vars = {}
        fields = [('name', '型号'), ('fw', '固件'), ('rev', 'Revision'), ('serial', '序列号'),
                  ('port', '串口'), ('status', '心跳状态'), ('lib', 'Library / Protocol'), ('intervals', '流间隔 Sensor / KeyData'), ('pmem', 'Profile 内存')]
        for i, (key, label) in enumerate(fields):
            tk.Label(f, text=label, bg=BG, fg=MUTED, font=('Helvetica', 12)).grid(row=i, column=0, sticky='w', padx=(4, 18), pady=5)
            v = tk.StringVar(value='—'); self.ov_vars[key] = v
            tk.Label(f, textvariable=v, bg=BG, fg=FG, font=('Helvetica', 14)).grid(row=i, column=1, sticky='w', pady=5)
        ttk.Button(f, text='刷新设备信息', command=self.refresh_overview).grid(row=len(fields)+1, column=0, sticky='w', pady=(16, 0))
        tk.Label(f, text='官方 NML 驱动仅支持 Windows。这是社区 macOS 驱动原型：通过 USB CDC 串口 (1152000 8N1) 与键盘通信。',
                 bg=BG, fg=MUTED, font=('Helvetica', 11)).grid(row=len(fields)+2, column=0, columnspan=2, sticky='w', pady=(16, 0))
        f.columnconfigure(1, weight=1)

    def refresh_overview(self):
        self.bg(A.status_snapshot, self._show_overview)
        self.bg(A.profile_memory_snapshot, self._show_pmem)

    def _show_pmem(self, r):
        if isinstance(r, Exception): self.ov_vars['pmem'].set('—'); return
        self.ov_vars['pmem'].set('%d / %d blocks used (%d free)' % (r['used'], r['total'], r['free']))

    def _show_overview(self, s):
        if isinstance(s, Exception): self.conn_var.set('错误: ' + str(s)); return
        if not s.get('connected'):
            self.conn_var.set('未连接'); self.ov_vars['status'].set(s.get('error', '未连接')); return
        d = s['device']
        self.conn_var.set('● 已连接 · ' + d['name'])
        self.ov_vars['name'].set(d['name']); self.ov_vars['fw'].set(d['firmware']); self.ov_vars['rev'].set(d['revision'])
        self.ov_vars['serial'].set(d['serial_hex']); self.ov_vars['port'].set(s.get('port') or '')
        self.ov_vars['status'].set(s['heartbeat']['status'])
        self.ov_vars['lib'].set(d['lib'] + ' / ' + d['protocol'])
        self.ov_vars['intervals'].set('%d ms / %d ms' % (s['intervals']['sensor_ms'], s['intervals']['keydata_ms']))

    # --------------------------------------------------------------- pressure
    def _tab_pressure(self):
        f = self._tab('压感')
        bar = ttk.Frame(f); bar.pack(fill='x', pady=(0, 8))
        self.ps_btn = ttk.Button(bar, text='▶ 开始压感监控', command=self.toggle_pressure); self.ps_btn.pack(side='left')
        self.ps_info = tk.StringVar(value='未开始 · KeyData 10ms (≈100Hz) · 0–100%')
        tk.Label(bar, textvariable=self.ps_info, bg=BG, fg=MUTED).pack(side='left', padx=12)
        self.cv = tk.Canvas(f, width=13*86, height=8*54, bg=BG, highlightthickness=0)
        self.cv.pack(anchor='nw')

    def build_pressure_cells(self, keys):
        self.cv.delete('all'); self.ps_items = []
        for i, k in enumerate(keys):
            r, c = divmod(i, 13)
            x = c*86 + 4; y = r*54 + 4; w = 78
            self.cv.create_text(x+2, y+2, text=str(k['label'])[:11], anchor='nw', fill=FG, font=('Helvetica', 9))
            self.cv.create_rectangle(x, y+20, x+w, y+30, fill='#232c3b', outline='')
            bar = self.cv.create_rectangle(x, y+20, x, y+30, fill='#38bdf8', outline='')
            val = self.cv.create_text(x+w, y+2, text='0', anchor='ne', fill=MUTED, font=('Helvetica', 9))
            self.ps_items.append({'code': k['code'], 'x': x, 'y': y, 'w': w, 'bar': bar, 'val': val})

    def toggle_pressure(self):
        if self.ps_thread and self.ps_thread.is_alive(): self.stop_pressure()
        else: self.start_pressure()

    def start_pressure(self):
        if not self.ps_items:
            messagebox.showinfo('压感', '阈值数据还没加载完，稍等再试。'); return
        self.ps_stop.clear(); self.psq = queue.Queue()
        self.ps_thread = threading.Thread(target=self._ps_worker, daemon=True); self.ps_thread.start()
        self.ps_btn.config(text='■ 停止压感监控')
        self.after(33, self._ps_poll)

    def stop_pressure(self):
        self.ps_stop.set()
        t = self.ps_thread
        if t: t.join(2)
        self.ps_thread = None
        self.ps_btn.config(text='▶ 开始压感监控')
        self.ps_info.set('未开始 · KeyData 10ms (≈100Hz) · 0–100%')
        for it in self.ps_items:
            self.cv.coords(it['bar'], it['x'], it['y']+20, it['x'], it['y']+30)
            self.cv.itemconfigure(it['val'], text='0')

    def _ps_worker(self):
        dev = None; orig = 0; started = False
        try:
            dev = C.NmlDevice(); dev.handshake()
            orig = next((v for n, w, v in C.decode_fields(C.get_field(dev.request(13), 13) or b'') if n == 1), 0)
            dev.message(1, 13, C.f_varint(1, 10)); time.sleep(0.05)
            now = next((v for n, w, v in C.decode_fields(C.get_field(dev.request(13), 13) or b'') if n == 1), 0)
            dev.other_messages.clear()
            if now != 10: raise RuntimeError('could not start keydata stream')
            started = True; n = 0
            while not self.ps_stop.is_set():
                dev._pump(0.02)
                while dev.other_messages:
                    m = dev.other_messages.pop(0)
                    kd = C.get_field(m, 14)
                    if kd is None: continue
                    n += 1
                    ks = ctl.parse_keydata(kd)
                    self.psq.put({'n': n, 'keys': {k['code']: k['level'] for k in ks}})
        except Exception as e:
            self._uiq.put((lambda v: self.ps_info.set('错误: ' + str(v)), e))
        finally:
            if dev is not None:
                try:
                    if started:
                        dev.other_messages.clear()
                        dev.message(1, 13, C.f_varint(1, orig)); time.sleep(0.05); dev.request(13)
                except Exception: pass
                dev.close()

    def _ps_poll(self):
        if not self.ps_thread: return
        last = None
        while True:
            try: last = self.psq.get_nowait()
            except queue.Empty: break
        if last is not None:
            active = last['keys']
            for it in self.ps_items:
                lv = active.get(it['code'], 0)
                self.cv.coords(it['bar'], it['x'], it['y']+20, it['x'] + it['w']*max(0, min(100, lv))/100.0, it['y']+30)
                self.cv.itemconfigure(it['val'], text=str(lv))
            self.ps_info.set('帧 %d · %s · 0–100%%' % (last['n'], time.strftime('%H:%M:%S')))
        if self.ps_thread: self.after(33, self._ps_poll)

    # --------------------------------------------------------------- thresholds
    def _tab_thresholds(self):
        f = self._tab('压力阈值')
        top = ttk.Frame(f); top.pack(fill='x', pady=(0, 6))
        self.th_meta = tk.StringVar(value='读取中…')
        tk.Label(top, textvariable=self.th_meta, bg=BG, fg=MUTED).pack(side='left')
        ttk.Button(top, text='重新读取', command=self.load_thresholds).pack(side='right')
        self.th_mode = ttk.Combobox(top, state='readonly', width=16, values=['0 Normal 常规', '1 Berserk 狂暴'])
        self.th_mode.current(0); self.th_mode.pack(side='right', padx=6)
        ttk.Button(top, text='切换模式', command=self.apply_threshold_mode).pack(side='right')
        ttk.Button(top, text='全键设阈值', command=self.apply_all_thresholds).pack(side='right')
        self.th_all = tk.StringVar(value='20'); tk.Entry(top, textvariable=self.th_all, width=4, bg='#0e131b', fg=FG, insertbackground=FG).pack(side='right')
        wrap = ttk.Frame(f); wrap.pack(fill='both', expand=True)
        cols = ('label', 'code', 'sensors', 'down')
        self.tv = ttk.Treeview(wrap, columns=cols, show='headings', height=22, selectmode='browse')
        for c, t in zip(cols, ('按键', 'HID code', '传感器', '按下阈值')):
            self.tv.heading(c, text=t); self.tv.column(c, width=100 if c != 'code' else 130)
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tv.yview); self.tv.configure(yscrollcommand=sb.set)
        self.tv.pack(side='left', fill='both', expand=True); sb.pack(side='right', fill='y')
        self.tv.bind('<<TreeviewSelect>>', self._th_select)
        ed = ttk.Frame(f); ed.pack(fill='x', pady=(8, 0))
        self.th_edit_label = tk.StringVar(value='选择一行来修改阈值')
        tk.Label(ed, textvariable=self.th_edit_label, bg=BG, fg=FG).pack(side='left')
        self.th_entry = tk.StringVar(value='20')
        tk.Entry(ed, textvariable=self.th_entry, width=6, bg='#0e131b', fg=FG, insertbackground=FG).pack(side='left', padx=(12, 4))
        tk.Label(ed, text='（11–100，%. display） ', bg=BG, fg=MUTED).pack(side='left')
        ttk.Button(ed, text='写入并读回验证', command=self.apply_threshold).pack(side='left')
        self.th_edit_code = None

    def load_thresholds(self):
        def cb(r):
            if isinstance(r, Exception): self.th_meta.set('错误: ' + str(r)); return
            self.th_data = r; self.th_by_code = {k['code']: k for k in r['keys']}
            self.th_mode.current(int(r.get('mode') or 0))
            self.tv.delete(*self.tv.get_children())
            for k in r['keys']:
                self.tv.insert('', 'end', iid=str(k['code']), values=(k['label'], '0x%08X' % k['code'], ','.join(map(str, k['sensors'])), k['down']))
            self.th_meta.set('共 %d 键 · %s v%s' % (len(r['keys']), r['name'], '.'.join(map(str, r['version']))))
            self.build_pressure_cells(r['keys']); self._rt_refresh_choices(); self._socd_refresh_choices(); self._ac_refresh_choices()
        self.bg(A.threshold_snapshot, cb)

    def apply_all_thresholds(self):
        try: v = int(self.th_all.get())
        except Exception: messagebox.showerror('全键阈值', '请输入整数 11–100'); return
        if not (11 <= v <= 100): messagebox.showerror('全键阈值', '需 11–100'); return
        if not messagebox.askyesno('全键阈值', '把全部 95 键的下压阈值都设为 %d？' % v): return
        def cb(r):
            if isinstance(r, Exception): messagebox.showerror('全键阈值', str(r)); return
            messagebox.showinfo('全键阈值', '✓ 全部 %d 键已设为 %d' % (r.get('count', 0), r.get('value', v)) if r.get('ok') else ('失败: ' + str(r)))
            self.load_thresholds()
        self.bg(lambda: A.set_all_thresholds(v), cb)

    def apply_threshold_mode(self):
        mode = self.th_mode.current()
        def cb(r):
            if isinstance(r, Exception): messagebox.showerror('阈值模式', str(r)); return
            if r.get('ok'):
                messagebox.showinfo('阈值模式', '✓ 已切换为 ' + ('Berserk 狂暴' if r.get('mode') == 1 else 'Normal 常规') + '（已套用该模式阈值预设）')
            else:
                messagebox.showerror('阈值模式', '切换失败：' + str(r))
            self.load_thresholds()
        self.bg(lambda: A.threshold_mode_switch(mode), cb)

    def _th_select(self, _ev=None):
        sel = self.tv.selection()
        if not sel: return
        code = int(sel[0]); k = self.th_by_code.get(code)
        if not k: return
        self.th_edit_code = code
        self.th_edit_label.set('%s  (0x%08X)' % (k['label'], code))
        self.th_entry.set(str(k['down'] if k['down'] is not None else 20))

    def apply_threshold(self):
        if self.th_edit_code is None: return
        try: value = int(self.th_entry.get())
        except Exception: messagebox.showerror('阈值', '请输入整数 11–100'); return
        if not (11 <= value <= 100): messagebox.showerror('阈值', '阈值需在 11–100 之间'); return
        code = self.th_edit_code
        def cb(r):
            if isinstance(r, Exception): messagebox.showerror('阈值', str(r)); return
            if r['ok']: messagebox.showinfo('阈值', '✓ %s：%s → %s（读回验证通过）' % (r['label'], r['before'], r['after']))
            else: messagebox.showwarning('阈值', '读回不匹配：' + str(r))
            self.load_thresholds()
        self.bg(lambda: A.set_threshold(code, value), cb)

    # --------------------------------------------------------------- light
    def _tab_light(self):
        f = self._tab('灯光')
        self.li_vars = {}
        for i, (key, label) in enumerate([('mode', '模式'), ('br', '亮度'), ('rgb', '颜色'), ('owner', 'Owner'), ('profile', 'Profile'), ('cap', '能力')]):
            tk.Label(f, text=label, bg=BG, fg=MUTED).grid(row=i, column=0, sticky='w', padx=(4, 16), pady=4)
            v = tk.StringVar(value='—'); self.li_vars[key] = v
            tk.Label(f, textvariable=v, bg=BG, fg=FG, font=('Helvetica', 13)).grid(row=i, column=1, sticky='w', pady=4)
        ctl = ttk.Frame(f); ctl.grid(row=7, column=0, columnspan=2, sticky='w', pady=(14, 4))
        ttk.Button(ctl, text='关闭背光', command=lambda: self.light_action('off')).pack(side='left', padx=(0, 8))
        ttk.Button(ctl, text='开启背光 (Static)', command=lambda: self.light_action('on')).pack(side='left', padx=(0, 16))
        self.li_scale = tk.Scale(ctl, from_=0, to=255, orient='horizontal', length=200, bg=BG, fg=FG,
                                 highlightthickness=0, troughcolor=PANEL2, activebackground=ACCENT)
        self.li_scale.set(51); self.li_scale.pack(side='left')
        self.li_color_btn = ttk.Button(ctl, text='选择颜色…', command=self.pick_color); self.li_color_btn.pack(side='left', padx=6)
        self.li_color_sw = tk.Label(ctl, text='   ', bg='#ffffff'); self.li_color_sw.pack(side='left')
        tk.Label(ctl, text=' 速度 ', bg=BG, fg=MUTED).pack(side='left')
        self.li_speed = tk.Scale(ctl, from_=0, to=255, orient='horizontal', length=110, bg=BG, fg=FG, highlightthickness=0, troughcolor=PANEL2, activebackground=ACCENT)
        self.li_speed.set(20); self.li_speed.pack(side='left')
        tk.Label(ctl, text=' 模式 ', bg=BG, fg=MUTED).pack(side='left')
        self.li_mode = ttk.Combobox(ctl, state='readonly', width=16, values=['%d %s' % (i, n) for i, n in enumerate(A.MODE_NAMES)])
        self.li_mode.pack(side='left')
        ttk.Button(ctl, text='应用模式 / 亮度 / 颜色', command=lambda: self.light_action('set')).pack(side='left', padx=8)
        self.li_msg = tk.StringVar(value='')
        tk.Label(f, textvariable=self.li_msg, bg=BG, fg=MUTED).grid(row=8, column=0, columnspan=2, sticky='w', pady=(10, 0))
        tk.Label(f, text='此键盘只有 13 颗装饰背光 (KeyRgbCount=0)，对应官方驱动的「装饰背光」。', bg=BG, fg=MUTED).grid(row=9, column=0, columnspan=2, sticky='w', pady=(10, 0))

    def load_light(self):
        def cb(r):
            if isinstance(r, Exception): self.li_msg.set('错误: ' + str(r)); return
            self._show_light(r)
        self.bg(A.light_snapshot, cb)

    def _show_light(self, r):
        s = r['state']; c = r['capabilities']; self.light_state = s; self.light_rgb = s['rgb']
        self.li_vars['mode'].set(s['mode_name']); self.li_vars['br'].set(str(s['brightness']))
        self.li_vars['rgb'].set(s['rgb']); self.li_vars['owner'].set(s['owner_name'])
        self.li_vars['profile'].set('%s · Id %s · %s' % (s['name'], s['id'], s['role_name']))
        self.li_vars['cap'].set('LED %d · 背光 %d · KeyRGB %d · 最大帧 %d B' % (c['led_count'], c['backlight_count'], c['key_rgb_count'], c['max_frame_bytes']))
        self.li_scale.set(s['brightness'] or 51)
        self.li_color_sw.configure(bg=s['rgb'])
        self.li_speed.set(s.get('speed') or 20)
        self.li_mode.current(s['mode'])

    def pick_color(self):
        col = colorchooser.askcolor(color=self.light_rgb, title='背光颜色')
        if col and col[1]: self.light_rgb = col[1]; self.li_color_sw.configure(bg=col[1])

    def light_action(self, action):
        rgb = self.light_rgb; br = int(self.li_scale.get())
        def cb(r):
            if isinstance(r, Exception): self.li_msg.set('失败: ' + str(r)); return
            self.li_msg.set('✓ ' + action + ' → ' + r['state']['mode_name'] + ' / 亮度 ' + str(r['state']['brightness']) if r['ok'] else '✗ 状态校验失败')
            self.load_light()
        mode = self.li_mode.current() if action == 'set' else None
        sp = int(self.li_speed.get())
        self.bg(lambda: A.light_apply(action, brightness=br, rgb=rgb, mode=mode, speed=sp), cb)

    # --------------------------------------------------------------- SOCD
    def _tab_socd(self):
        f = self._tab('SOCD')
        self.socd_choices = {}
        top = ttk.Frame(f); top.pack(fill='x', pady=(0, 8))
        tk.Label(top, text='主键', bg=BG, fg=MUTED).pack(side='left')
        self.socd_a = ttk.Combobox(top, state='readonly', width=20); self.socd_a.pack(side='left', padx=(4, 10))
        tk.Label(top, text='副键', bg=BG, fg=MUTED).pack(side='left')
        self.socd_b = ttk.Combobox(top, state='readonly', width=20); self.socd_b.pack(side='left', padx=(4, 10))
        tk.Label(top, text='策略', bg=BG, fg=MUTED).pack(side='left')
        self.socd_strategy = ttk.Combobox(top, state='readonly', width=20,
            values=['Off', 'Last Win', 'First Win', 'Neutral', 'Max Priority']); self.socd_strategy.current(1); self.socd_strategy.pack(side='left', padx=(4, 10))
        self.socd_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text='启用', variable=self.socd_enabled).pack(side='left')
        ttk.Button(top, text='读取', command=self.load_socd).pack(side='left', padx=6)
        ttk.Button(top, text='应用 SOCD', command=self.apply_socd).pack(side='left', padx=4)
        tk.Label(f, text='先 SET 再 GET 验证。之前未创建的 pair GET 会回 pair not found；点「应用 SOCD」即创建。Last Win=后按优先，First Win=先按优先，Neutral=中和，Max Priority=优先键优先。',
                 bg=BG, fg=MUTED, wraplength=1000, justify='left').pack(anchor='w', pady=(0, 6))
        self.socd_msg = tk.StringVar(value='')
        tk.Label(f, textvariable=self.socd_msg, bg=BG, fg=MUTED).pack(anchor='w', pady=(4, 4))
        self.socd_text = tk.Text(f, height=12, bg='#0e131b', fg=FG, insertbackground=FG, relief='flat')
        self.socd_text.pack(fill='both', expand=True)

    def _socd_refresh_choices(self):
        if not hasattr(self, 'socd_a') or not self.th_data: return
        vals = []; self.socd_choices = {}
        for k in self.th_data['keys']:
            disp = '%s · 0x%08X' % (k['label'], k['code'])
            vals.append(disp); self.socd_choices[disp] = k['code']
        self.socd_a['values'] = vals; self.socd_b['values'] = vals
        if not self.socd_a.get() and vals:
            for k in self.th_data['keys']:
                disp = '%s · 0x%08X' % (k['label'], k['code'])
                if k['label'] == 'A' and not self.socd_a.get(): self.socd_a.set(disp)
                if k['label'] == 'D' and not self.socd_b.get(): self.socd_b.set(disp)
            if not self.socd_a.get(): self.socd_a.current(0)
            if not self.socd_b.get(): self.socd_b.current(1 if len(vals) > 1 else 0)

    def _socd_show(self, r):
        if isinstance(r, Exception): self.socd_msg.set('错误: ' + str(r)); return
        self.socd_text.delete('1.0', 'end'); self.socd_text.insert('end', json.dumps(r, ensure_ascii=False, indent=2))
        if r.get('found') or r.get('ok'):
            c = r.get('config', r)
            self.socd_msg.set(('SOCD: ' + ('启用' if c.get('enabled') else '未启用') + ' / ' +
                               ['Off', 'Last Win', 'First Win', 'Neutral', 'Max Priority'][c.get('strategy', 0)]) +
                              ('  ✓' if r.get('ok') else ''))
            if c.get('strategy') is not None and 0 <= c.get('strategy') < 5: self.socd_strategy.current(c['strategy'])
            self.socd_enabled.set(bool(c.get('enabled')))
        else:
            self.socd_msg.set('pair not found — 点「应用 SOCD」创建这个 pair（' + str(r.get('error', '')) + '）')

    def load_socd(self):
        a = self.socd_choices.get(self.socd_a.get()); b = self.socd_choices.get(self.socd_b.get())
        if a is None or b is None: return
        self.bg(lambda: S.socd_get(a, b), self._socd_show)

    def apply_socd(self):
        a = self.socd_choices.get(self.socd_a.get()); b = self.socd_choices.get(self.socd_b.get())
        if a is None or b is None: messagebox.showwarning('SOCD', '请先选择两个按键'); return
        strategy = self.socd_strategy.current(); enabled = bool(self.socd_enabled.get())
        self.bg(lambda: S.socd_set(a, b, strategy, enabled), self._socd_show)

    # --------------------------------------------------------------- pressure actions
    def _tab_actions(self):
        f = self._tab('压力动作')
        self.ac_snap = None; self.ac_choices = {}
        tk.Label(f, text='压力分区 (KeyMacro)：给源键设两段压力区间 → 输出不同按键。✅ 支持多个 union（每键一条）；可与快速触发混用（memory block 验证）。',
                 bg=BG, fg=MUTED, wraplength=1000, justify='left').pack(anchor='w', pady=(0, 6))
        self.ac_list = tk.Listbox(f, height=12, bg='#0e131b', fg=FG, selectbackground='#29475a', highlightthickness=0)
        self.ac_list.pack(fill='both', expand=True)
        frm = ttk.Frame(f); frm.pack(fill='x', pady=(10, 0))
        tk.Label(frm, text='类型 ', bg=BG, fg=MUTED).pack(side='left')
        self.ac_type = ttk.Combobox(frm, state='readonly', width=22, values=['KeyMacro 两段压力分区', 'Pressure Toggle 压力自锁', 'Analog 模拟输入 (手柄轴)', 'Gamepad 手柄按钮'])
        self.ac_type.current(0); self.ac_type.pack(side='left')
        self.ac_axis = ttk.Combobox(frm, state='readonly', width=12, values=['GAMEPAD_X','GAMEPAD_Y','GAMEPAD_Z','GAMEPAD_RX','GAMEPAD_RY','GAMEPAD_RZ'])
        self.ac_axis.current(1); self.ac_axis.pack(side='left')
        self.ac_dir = ttk.Combobox(frm, state='readonly', width=8, values=['+ 正向','− 反向'])
        self.ac_dir.current(0); self.ac_dir.pack(side='left')
        self.ac_gp = ttk.Combobox(frm, state='readonly', width=10, values=['A','B','X','Y','LB','RB','Back','Start','L3','R3','Guide','DPAD_UP','DPAD_RIGHT','DPAD_DOWN','DPAD_LEFT'])
        self.ac_gp.current(0); self.ac_gp.pack(side='left')
        tk.Label(frm, text=' 源键 ', bg=BG, fg=MUTED).pack(side='left')
        self.ac_key = ttk.Combobox(frm, state='readonly', width=20); self.ac_key.pack(side='left')
        tk.Label(frm, text=' 分割% ', bg=BG, fg=MUTED).pack(side='left')
        self.ac_split = tk.StringVar(value='50'); tk.Entry(frm, textvariable=self.ac_split, width=4, bg='#0e131b', fg=FG, insertbackground=FG).pack(side='left')
        tk.Label(frm, text=' 低输出 ', bg=BG, fg=MUTED).pack(side='left')
        self.ac_low = ttk.Combobox(frm, state='readonly', width=16); self.ac_low.pack(side='left')
        tk.Label(frm, text=' 高输出 ', bg=BG, fg=MUTED).pack(side='left')
        self.ac_high = ttk.Combobox(frm, state='readonly', width=16); self.ac_high.pack(side='left')
        ttk.Button(frm, text='应用两段压力动作', command=self.ac_apply).pack(side='left', padx=6)
        ttk.Button(frm, text='手柄默认映射', command=self.ac_gamepad_default).pack(side='left', padx=3)
        ttk.Button(frm, text='移除选中', command=self.ac_remove).pack(side='left', padx=3)
        ttk.Button(frm, text='清空 profile', command=self.ac_clear).pack(side='left', padx=3)
        ttk.Button(frm, text='刷新', command=self.load_actions).pack(side='left', padx=3)
        optf = ttk.Frame(f); optf.pack(fill='x', pady=(6, 0))
        tk.Label(optf, text='稳定延迟(ms) ', bg=BG, fg=MUTED).pack(side='left')
        self.ac_settle = tk.StringVar(value='0'); tk.Entry(optf, textvariable=self.ac_settle, width=6, bg='#0e131b', fg=FG, insertbackground=FG).pack(side='left')
        self.ac_excl = tk.BooleanVar(value=False); ttk.Checkbutton(optf, text='独占执行', variable=self.ac_excl).pack(side='left', padx=10)
        self.ac_vib = tk.BooleanVar(value=False); ttk.Checkbutton(optf, text='震动反馈', variable=self.ac_vib).pack(side='left')
        self.ac_msg = tk.StringVar(value='')
        tk.Label(f, textvariable=self.ac_msg, bg=BG, fg=MUTED).pack(anchor='w', pady=(6, 0))

    def _ac_refresh_choices(self):
        if not hasattr(self, 'ac_key') or not self.th_data: return
        vals = []; self.ac_choices = {}
        for k in self.th_data['keys']:
            disp = '%s · 0x%08X' % (k['label'], k['code'])
            vals.append(disp); self.ac_choices[disp] = k['code']
        for cb in (self.ac_key, self.ac_low, self.ac_high): cb['values'] = vals
        if not self.ac_key.get():
            for k in self.th_data['keys']:
                disp = '%s · 0x%08X' % (k['label'], k['code'])
                if k['label'] == 'Esc' and not self.ac_key.get(): self.ac_key.set(disp)
                if k['label'] == 'A' and not self.ac_low.get(): self.ac_low.set(disp)
                if k['label'] == 'D' and not self.ac_high.get(): self.ac_high.set(disp)
            if not self.ac_key.get(): self.ac_key.current(0)
            if not self.ac_low.get(): self.ac_low.current(0)
            if not self.ac_high.get(): self.ac_high.current(min(1, len(vals)-1))

    def load_actions(self):
        def cb(r):
            if isinstance(r, Exception): self.ac_msg.set('错误: ' + str(r)); return
            self.ac_snap = r
            self.ac_list.delete(0, 'end')
            for u in r.get('keys', []):
                parts = []
                for z in u.get('zones', []):
                    a = round((z.get('start') or 0) * 100); b = round((z.get('end') if z.get('end') is not None else 1) * 100)
                    if z.get('kind') == 'keymacro': what = 'KeyMacro→' + ('/'.join(z.get('out_labels') or ['?']))
                    elif z.get('kind') == 'rapid_trigger': what = 'RapidTrigger Δ%s/%s' % (z['rt'].get('down'), z['rt'].get('up'))
                    elif z.get('kind') == 'pressure_toggle': what = 'PressureToggle 锁%d%%' % round((z.get('end') if z.get('end') is not None else 1) * 100)
                    elif z.get('kind') == 'analog':
                        an = z.get('analog') or {}
                        nm = {4278255664:'GAMEPAD_X', 4278255665:'GAMEPAD_Y', 4278255666:'GAMEPAD_Z', 4278255667:'GAMEPAD_RX', 4278255668:'GAMEPAD_RY', 4278255669:'GAMEPAD_RZ'}.get(an.get('code'), '0x%X' % (an.get('code') or 0))
                        what = 'Analog %s %s' % (nm, '+' if an.get('positive') else '−')
                    elif z.get('kind') == 'gamepad':
                        gn = {4278255617:'A',4278255618:'B',4278255619:'X',4278255620:'Y',4278255621:'LB',4278255622:'RB',4278255623:'Back',4278255624:'Start',4278255625:'L3',4278255626:'R3',4278255627:'Guide',4278255680:'DPAD_UP',4278255681:'DPAD_RIGHT',4278255682:'DPAD_DOWN',4278255683:'DPAD_LEFT'}
                        what = 'Gamepad ' + '/'.join(gn.get(c, '0x%X' % c) for c in (z.get('gp_codes') or []))
                    else: what = z.get('kind', '?')
                    parts.append('%d–%d%% %s' % (a, b, what))
                self.ac_list.insert('end', '%s  0x%08X  |  %s' % (u.get('label', ''), u['code'], ' ; '.join(parts)))
            self.ac_msg.set('profile: %s · %d 个 union' % (r.get('name') or '(空)', len(r.get('keys', []))))
        self.bg(P.pressure_snapshot, cb)

    def ac_apply(self):
        typ = self.ac_type.current()
        code = self.ac_choices.get(self.ac_key.get())
        low = self.ac_choices.get(self.ac_low.get()); high = self.ac_choices.get(self.ac_high.get())
        if code is None: messagebox.showwarning('压力动作', '请选择源键'); return
        try: split = int(self.ac_split.get())
        except Exception: messagebox.showerror('压力动作', '请输入整数（11–100）'); return
        if not (11 <= split <= 100): messagebox.showerror('压力动作', '需 11–100'); return
        def cb(r):
            self.ac_msg.set('✓ 已应用（读回验证通过）' if r.get('ok') else ('✗ ' + str(r.get('error'))))
            self.load_actions()
        try: settle = int(self.ac_settle.get() or 0)
        except Exception: messagebox.showerror('压力动作', '稳定延迟需 0–5000 整数'); return
        if not (0 <= settle <= 5000): messagebox.showerror('压力动作', '稳定延迟需 0–5000'); return
        opts = {'settling': settle, 'exclusive': bool(self.ac_excl.get()), 'vibration': bool(self.ac_vib.get())}
        if typ == 1:
            self.bg(lambda: P.pressure_set_toggle(code, split, opts=opts), cb)
        elif typ == 2:
            ax = [4278255664, 4278255665, 4278255666, 4278255667, 4278255668, 4278255669][self.ac_axis.current()]
            pos = self.ac_dir.current() == 0
            self.bg(lambda: P.pressure_set_analog(code, code=ax, positive=pos, value=0, dev_id=0, opts=opts), cb)
        elif typ == 3:
            gpc = [4278255617,4278255618,4278255619,4278255620,4278255621,4278255622,4278255623,4278255624,4278255625,4278255626,4278255627,4278255680,4278255681,4278255682,4278255683][self.ac_gp.current()]
            self.bg(lambda: P.pressure_set_gamepad(code, gpc, opts=opts), cb)
        else:
            if low is None or high is None: messagebox.showwarning('压力动作', '请选择两个输出键'); return
            if not (split <= 99): messagebox.showerror('压力动作', 'KeyMacro 分割点需 11–99'); return
            zones = [{'start': 0.0, 'end': split / 100.0, 'out': low}, {'start': split / 100.0, 'end': 1.0, 'out': high}]
            for zz in zones: zz.update(opts)
            self.bg(lambda: P.pressure_set_key(code, zones), cb)

    def ac_gamepad_default(self):
        if not messagebox.askyesno('手柄模式', '应用推荐的手柄默认映射？WASD 摇杆 / J K L I → ABXY / Q E → LB RB / Enter Esc → Start Back'): return
        def cb(r):
            self.ac_msg.set('✓ 已应用手柄默认映射' if r.get('ok') else ('✗ ' + str(r.get('error'))))
            self.load_actions()
        self.bg(P.gamepad_auto_config, cb)

    def ac_remove(self):
        sel = self.ac_list.curselection()
        if not sel or not self.ac_snap: return
        code = self.ac_snap['keys'][sel[0]]['code']
        def cb(r):
            self.ac_msg.set('✓ 已移除' if r.get('ok') else ('✗ ' + str(r.get('error'))))
            self.load_actions()
        self.bg(lambda: P.pressure_remove_key(code), cb)

    def ac_clear(self):
        if not messagebox.askyesno('压力动作', '清空整个 profile？'): return
        def cb(r):
            self.ac_msg.set('✓ profile 已清空' if r.get('ok') else ('✗ ' + str(r.get('error'))))
            self.load_actions()
        self.bg(P.pressure_clear, cb)

    # --------------------------------------------------------------- rapid trigger
    def _tab_rapid(self):
        f = self._tab('快速触发')
        self.rt_snap = None; self.rt_choices = {}
        top = ttk.Frame(f); top.pack(fill='x')
        self.rt_info = tk.StringVar(value='读取中…')
        tk.Label(top, textvariable=self.rt_info, bg=BG, fg=MUTED).pack(side='left')
        ttk.Button(top, text='刷新', command=self.load_rapid).pack(side='right')
        tk.Label(f, text='快速触发：单区域 0–100% · Δ按下/Δ抬起 1–50 · 阈值 11–100。应用时按官方流程：protection(ForceCancel) → reset profile → SET union → SRT 阈值 patch → protection off。',
                 bg=BG, fg=MUTED, wraplength=1000, justify='left').pack(anchor='w', pady=(4, 8))
        wrap = ttk.Frame(f); wrap.pack(fill='both', expand=True)
        cols = ('label', 'code', 'threshold', 'dd', 'du')
        self.rt_tv = ttk.Treeview(wrap, columns=cols, show='headings', height=14, selectmode='browse')
        for c, t, w in zip(cols, ('按键', 'HID code', '阈值', 'Δ按下', 'Δ抬起'), (130, 130, 70, 70, 70)):
            self.rt_tv.heading(c, text=t); self.rt_tv.column(c, width=w)
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.rt_tv.yview); self.rt_tv.configure(yscrollcommand=sb.set)
        self.rt_tv.pack(side='left', fill='both', expand=True); sb.pack(side='right', fill='y')
        frm = ttk.Frame(f); frm.pack(fill='x', pady=(10, 0))
        self.rt_combo = ttk.Combobox(frm, state='readonly', width=24); self.rt_combo.pack(side='left')
        tk.Label(frm, text=' 阈值 ', bg=BG, fg=MUTED).pack(side='left')
        self.rt_th = tk.StringVar(value='20'); tk.Entry(frm, textvariable=self.rt_th, width=5, bg='#0e131b', fg=FG, insertbackground=FG).pack(side='left')
        tk.Label(frm, text=' Δ按下 ', bg=BG, fg=MUTED).pack(side='left')
        self.rt_dd = tk.StringVar(value='5'); tk.Entry(frm, textvariable=self.rt_dd, width=4, bg='#0e131b', fg=FG, insertbackground=FG).pack(side='left')
        tk.Label(frm, text=' Δ抬起 ', bg=BG, fg=MUTED).pack(side='left')
        self.rt_du = tk.StringVar(value='5'); tk.Entry(frm, textvariable=self.rt_du, width=4, bg='#0e131b', fg=FG, insertbackground=FG).pack(side='left')
        ttk.Button(frm, text='设为快速触发', command=self.rt_add).pack(side='left', padx=8)
        ttk.Button(frm, text='移除选中', command=self.rt_remove).pack(side='left', padx=4)
        ttk.Button(frm, text='清空快速触发', command=self.rt_clear).pack(side='left', padx=4)
        self.rt_msg = tk.StringVar(value=''); tk.Label(f, textvariable=self.rt_msg, bg=BG, fg=MUTED).pack(anchor='w', pady=(8, 0))

    def _rt_refresh_choices(self):
        if not hasattr(self, 'rt_combo'): return
        used = {k['code'] for k in (self.rt_snap or {}).get('keys', [])}
        vals = []; self.rt_choices = {}
        if self.th_data:
            for k in self.th_data['keys']:
                if k['code'] in used: continue
                disp = '%s · 0x%08X' % (k['label'], k['code'])
                vals.append(disp); self.rt_choices[disp] = k['code']
        self.rt_combo['values'] = vals
        if vals: self.rt_combo.current(0)
        else: self.rt_combo.set('')

    def load_rapid(self):
        def cb(r):
            if isinstance(r, Exception): self.rt_msg.set('错误: ' + str(r)); return
            self.rt_snap = r
            self.rt_tv.delete(*self.rt_tv.get_children())
            for k in r.get('keys', []):
                self.rt_tv.insert('', 'end', iid=str(k['code']), values=(k['label'], '0x%08X' % k['code'], k['threshold'], k['delta_down'], k['delta_up']))
            self.rt_info.set('profile: %s · %d 个快速触发键%s' % (r.get('profile_name') or '(空)', len(r.get('keys', [])), ' · ⚠ 含非RT配置' if r.get('has_other') else ''))
            if r.get('has_other'): self.rt_msg.set('当前 profile 还含非快速触发配置（应用 RT 时会保留）。')
            self._rt_refresh_choices()
        self.bg(R.rapid_trigger_snapshot, cb)

    def _rt_apply(self, items):
        def cb(r):
            if isinstance(r, Exception): self.rt_msg.set('错误: ' + str(r)); self.load_rapid(); return
            if r.get('ok'): self.rt_msg.set('✓ 已应用 %d 个快速触发键（读回验证通过）' % len(r.get('keys', [])))
            else: self.rt_msg.set('✗ ' + str(r.get('error')))
            self.load_rapid()
        self.bg(lambda: R.rapid_trigger_apply(items), cb)

    def rt_add(self):
        if not self.rt_snap: return
        code = self.rt_choices.get(self.rt_combo.get())
        if code is None: messagebox.showwarning('快速触发', '没有可选按键'); return
        try:
            threshold = int(self.rt_th.get()); dd = int(self.rt_dd.get()); du = int(self.rt_du.get())
        except Exception: messagebox.showerror('快速触发', '请输入整数'); return
        if not (11 <= threshold <= 100): messagebox.showerror('快速触发', '阈值需 11–100'); return
        if not (1 <= dd <= 50 and 1 <= du <= 50): messagebox.showerror('快速触发', 'Δ按下/Δ抬起 需 1–50'); return
        items = [{'code': k['code'], 'threshold': k['threshold'], 'delta_down': k['delta_down'], 'delta_up': k['delta_up']} for k in self.rt_snap.get('keys', []) if k['code'] != code]
        items.append({'code': code, 'threshold': threshold, 'delta_down': dd, 'delta_up': du})
        self._rt_apply(items)

    def rt_remove(self):
        sel = self.rt_tv.selection()
        if not sel or not self.rt_snap: return
        code = int(sel[0])
        items = [{'code': k['code'], 'threshold': k['threshold'], 'delta_down': k['delta_down'], 'delta_up': k['delta_up']} for k in self.rt_snap.get('keys', []) if k['code'] != code]
        self._rt_apply(items)

    def rt_clear(self):
        if not messagebox.askyesno('快速触发', '清空所有快速触发配置？会重置设备 profile。'): return
        def cb(r):
            if isinstance(r, Exception): self.rt_msg.set('错误: ' + str(r))
            elif r.get('ok'): self.rt_msg.set('✓ 快速触发配置已清空')
            else: self.rt_msg.set('✗ ' + str(r.get('error')))
            self.load_rapid()
        self.bg(R.rapid_trigger_clear, cb)

    # --------------------------------------------------------------- tools
    def _tab_tools(self):
        f = self._tab('工具')
        top = ttk.Frame(f); top.pack(fill='x')
        ttk.Button(top, text='读取 Sensor ADC 快照', command=self.sensor_snapshot).pack(side='left')
        ttk.Button(top, text='SOCD 探测', command=self.socd_probe).pack(side='left', padx=8)
        self.cal_btn = ttk.Button(top, text='零点校准（约10秒）', command=self.run_zero_calibration)
        self.cal_btn.pack(side='left', padx=8)
        ttk.Button(top, text='导出设置…', command=self.backup_export).pack(side='left', padx=8)
        ttk.Button(top, text='导入设置…', command=self.backup_import).pack(side='left', padx=4)
        ttk.Button(top, text='恢复默认设置…', command=self.restore_defaults).pack(side='left', padx=4)
        self.tool_text = tk.Text(f, height=22, bg='#0e131b', fg=FG, insertbackground=FG, relief='flat')
        self.tool_text.pack(fill='both', expand=True, pady=(10, 0))
        self.tool_text.insert('end', 'Sensor 快照: 120 个 ADC (10×12, 12-bit)，原始值 = value & 0xFFFF\n')

    def backup_export(self):
        path = filedialog.asksaveasfilename(defaultextension='.json', filetypes=[('JSON', '*.json')], initialfile='nml-force95-backup.json')
        if not path: return
        def job():
            d = B.export_settings()
            with open(path, 'w', encoding='utf-8') as fh: json.dump(d, fh, ensure_ascii=False, indent=2)
            return path
        def cb(r):
            if isinstance(r, Exception): messagebox.showerror('导出设置', str(r)); return
            self._tool_write('已导出设置 → ' + str(r))
        self.bg(job, cb)

    def backup_import(self):
        path = filedialog.askopenfilename(filetypes=[('JSON', '*.json')])
        if not path: return
        if not messagebox.askyesno('导入设置', '会覆盖当前阈值/校准/profile/灯光，继续？'): return
        try:
            with open(path, encoding='utf-8') as fh: doc = json.load(fh)
        except Exception as e:
            messagebox.showerror('导入设置', '无法读取 JSON: ' + str(e)); return
        def cb(r):
            if isinstance(r, Exception): messagebox.showerror('导入设置', str(r)); return
            self._tool_write(json.dumps(r, ensure_ascii=False, indent=2)[:6000])
            messagebox.showinfo('导入设置', '✓ 设置已恢复' if r.get('ok') else '部分步骤失败')
            self.load_thresholds(); self.load_light(); self.load_actions(); self.load_rapid(); self.load_socd(); self.refresh_overview()
        self.bg(lambda: B.import_settings(doc), cb)

    def restore_defaults(self):
        if not messagebox.askyesno('恢复默认设置', '会重置校准/灯光/阈值配置，设备将重启重连（约10秒）。继续？'): return
        self._tool_write('正在恢复设备默认设置… 设备将重启，请稍候')
        def cb(r):
            if isinstance(r, Exception): self._tool_write('错误: ' + str(r)); return
            self._tool_write(json.dumps(r, ensure_ascii=False, indent=2)[:4000])
            messagebox.showinfo('恢复默认设置', '✓ 已恢复' if r.get('ok') else ('失败: ' + str(r.get('error'))))
            self.load_thresholds(); self.load_light(); self.load_actions(); self.load_rapid(); self.load_socd(); self.refresh_overview()
        self.bg(RS.restore_default_settings, cb)

    def _tool_write(self, txt):
        self.tool_text.delete('1.0', 'end'); self.tool_text.insert('end', txt)

    def sensor_snapshot(self):
        def cb(r):
            if isinstance(r, Exception): self._tool_write('错误: ' + str(r)); return
            if r is None: self._tool_write('没有读到 Sensor 帧'); return
            vals = r['values']
            self._tool_write('Sensor snapshot: %d values, %dx%d, %d-bit, frames=%d\nmin=%s max=%s mean=%s\nfirst 30: %s\n\nraw: %s' % (
                r['count'], r['drive_lines'], r['sense_lines'], r['resolution'], r['frames'], r['min'], r['max'], r['mean'], vals[:30], vals))
        self.bg(lambda: A.capture_sensor(duration=0.3), cb)

    def socd_probe(self):
        def cb(r):
            self._tool_write(str(r))
        self.bg(A.socd_probe, cb)

    def run_zero_calibration(self):
        if not messagebox.askyesno('零点校准', '校准约需 10 秒。\n请确认键盘静止、没有按键被按下。\n\n开始零点校准？'):
            return
        self.cal_btn.config(state='disabled')
        self._tool_write('零点校准中… 请不要按键、不要移动键盘（约10秒）')
        def cb(r):
            self.cal_btn.config(state='normal')
            if isinstance(r, Exception):
                self._tool_write('零点校准失败: ' + str(r)); return
            self._tool_write(json.dumps(r, ensure_ascii=False, indent=2)[:6000])
            if r.get('ok'):
                messagebox.showinfo('零点校准', '✓ 已校准 %d 个传感器，忽略 %d 个（读回验证通过）' % (r.get('calibrated', 0), len(r.get('ignored', {}))))
            else:
                messagebox.showerror('零点校准', '未完成 [%s]: %s' % (r.get('phase'), r.get('error')))
        import nml_calibration as CAL
        self.bg(lambda: CAL.calibrate_zero(), cb)

    # --------------------------------------------------------------- about
    def _tab_about(self):
        f = self._tab('功能对照')
        t = tk.Text(f, bg='#0e131b', fg=FG, relief='flat', wrap='word')
        t.pack(fill='both', expand=True)
        t.insert('end', '对照官方驱动 (NML Windows 1.2.46.0) 的已实现功能\n\n'
                       '✅ 已实现\n'
                       '  • 设备识别 / 握手 / 心跳状态\n'
                       '  • 实时压力（KeyData 100Hz，每键 0–100%）\n'
                       '  • 压力阈值：95 键，逐键修改 + 读回验证\n'
                       '  • 装饰背光：开关 / 亮度 / 颜色 / Store 持久化\n'
                       '  • 原始 Sensor ADC 快照（工具页）\n'
                       '  • 零点校准：稳定窗+采样→写校准表→回读验证（工具页）\n'
                       '  • 快速触发 (Rapid Trigger)：单区域 + Δdown/Δup + S-RT 阈值\n'
                       '  • SOCD：按键对 + 策略 (LastWin 等) + Enabled\n'
                       '  • 压力分区动作 (KeyMacro)：两段压力区间 → 不同输出键\n'
                       '\n— 未实现（v1）\n'
                       '  • 配置文件 / 游戏自动切换 / 社区 / AI 教练\n'
                       '  • 固件升级 (CFU HID)\n'
                       '\n协议：0x50 Protocol + int32LE 长度 + protobuf PTMessage + XOR 校验；\n'
                       'CDC 1152000 8N1 DTR/RTS，VID 0483 PID 5740。\n')
        t.configure(state='disabled')

    def _on_close(self):
        try:
            self.ps_stop.set()
        except Exception: pass
        self.destroy()

def main():
    App().mainloop()

if __name__ == '__main__':
    main()

