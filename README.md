# NML Force 95 — macOS 社区驱动原型

状态：**已在本机实测跑通**（2026-12-15，30+ 轮迭代）：握手/信息、KeyData 与 Sensor/ADC、阈值与双模式阈值表、灯光(模式/速度)、零点校准、快速触发、SOCD、压力动作（多 union KeyMacro / 压力自锁 / AnalogMacro / 手柄 KeyMacro / 区间高级选项）、ProfileMemory 校验、备份恢复、恢复出厂、配置预设库、自动模式、官方内置配置 7 个、设备能力、震动测试。完整覆盖见 **[FEATURES.md](FEATURES.md)**。

已加入 **Tkinter GUI (Force95 Control.app)** 与 **本地网页驱动 (webdriver.py, 127.0.0.1:8765)**。

已知未做/限制：CFU 固件刷写（version 已可读）、社区/AI教练/训练场。多事件宏与抬起触发已支持。

## 一句话结论

- 官方只有 **Windows 10/11 x64** 驱动（页面展示 1.2.30.0；页面内嵌数据里最新是 **1.2.46.0**，2026-12-02，154.1 MB）。
  `nmlgo.com` 的「网页版驱动」目前只是 **“即将上线”** 占位页。
- 键盘的普通按键在 macOS 上是标准 HID 键盘，**系统自带驱动即可打字**（本机已看到 AppleUserHIDEventDriver 接管）。
- 配置/压感数据走另一个 **CDC-ACM USB 串口**（1152000 8N1，DTR/RTS）。
- 我把官方安装包解包、反编译，还原了这套串口协议，并在本机用 Python 成功完成官方同款握手：
  设备回 `Force95` / revision `AA5` / firmware `1.0.9` / 16 字节序列号 `cdabf1f5e6bda45f39e339e320016805`。
- 所以：**macOS 用户态驱动可行，不需要写内核驱动**。下面这些脚本就是原型。

## 你的设备（本机实测）

```
USB: NML Force Sensor   VID 0483  PID 5740   (STM32 CDC)
  interface 0/1 : CDC ACM  -> /dev/cu.usbmodem21101 (1152000 8N1, DTR+RTS)
  interface 2   : HID keyboard (boot) + mouse + consumer + vendor page 0xFA00 (CFU 固件升级)
OS: macOS 27.3 (26C60) arm64
```

官方 `appsettings.json` 里的 DeviceDiscovery 也能对上：
`BaudRate=1152000`, `SupportedVidPids=[VID_0483:PID_5740]`, `ReadBufferSize=65000`, `HandshakeTimeoutMilliseconds=2000`。

## 还原出来的串口协议

### 封帧

```
[1 字节 frameType] [int32 little-endian payload 长度] [payload] [1 字节 XOR 校验 = 前面所有字节异或]

frameType: 0x50=Protocol  0x53=Sensor  0x54=Touch
```

### Protocol 帧的 payload = protobuf `PTMessage`

| 字段 | 含义 |
|---|---|
| 1 | MsgType: 0=Get 1=Set 2=Response 3=Error |
| 2 | Xid（自己生成，响应带回同一个值） |
| 3 | Device |
| 5 | Streaming { 1: Interval(ms) } —— **Sensor 矩阵流** |
| 6 | Heartbeat { 1: Timeout, 2: DeviceStatus } |
| 8 | KeyConfigurationMessage { 1: repeated KeyMessage, 2: Name, 3-5: 版本, 6: Mode } |
| 13 | KeyDataStreaming { 1: Interval(ms) } —— **每键压力流** |
| 14 | KeyDataMessage { 1: repeated KeyStateMessage { 1: PtHidKeyCode, 2: Force } } |
| 15 | CalibrationTableMessage { 1: repeated CalibrationValuesMessage { 1: Point{1 Weight,2 Value}, 3 SensorIndex, 4 ForceTuning } } |
| 9 | ProfileMessage（按键动作/压力分区等，未动） |
| 50 | DeviceControl（RestoreSettings / ProfileApply / 基线校准） |

`KeyMessage`: 1 PtHidKeyCode, 2 repeated SensorIndexes, 4 PtHidSecondaryKeyCode, 5 KeyDownThreshold, 6 KeyUpThreshold。

### 握手（已实测成功）

```
PTMessage{ Type=0(GetMessage), Xid=随机数, Device={} }  → 0x50 帧
设备回 PTMessage{ Type=2, Xid=同, Device={ Name:'Force95', Revision 'AA'+5, Fw 1.0.9, ... , SerialNumber: 16 bytes } }
```

### 压力数据两种流

- **KeyData（推荐）**：SET 字段13 `{Interval:10}` → GET 字段13 验证；设备开始推 Protocol 帧里的字段 14 PTMessage。
  `KeyStateMessage.Force` 是打包值：**低16位 raw force，高16位 tuned force**；`level = round(tuned/100)`，夹在 0..100，即百分比。
- **Sensor（原始 ADC 矩阵）**：SET 字段5 `{Interval:10}` → 设备推 0x53 帧，payload 是 `SensorData`：
  field1 packed repeated uint32 `sensorValues`，2 resolution，3 driveLines，4 senseLines，5 scanDevice，6 scanDeviceId，7 scanUnit，8 acquisitionTime。
  这些值用 `KeyConfigurationMessage` 的 SensorIndexes 映射到按键。
- 停止流：把同一个 Interval 设回 `0`。官方切流后都会 GET 一次确认，我们也这么做。

### 阈值

- 界面显示 3..100 → 固件值 ×100（`DeviceKeyThresholdScale`）。KeyUpThreshold 固定 2（固件 200）。
- 官方 UI 的 `PressureThresholdPolicy`：dead zone=10，最小可设 11、最大 100。本工具强制 11..100。
- 写回：SET 字段8 整个 KeyConfigurationMessage；官方等 0.8–2s 后 GET 读回比对。
- 模式：`KeyConfigurationMessage.Mode` (6) 0=Normal / 1=Berserk。官方是两张阈值表 → `threshold_mode_switch(mode)`：
  切走前把当前阈值表存入 `threshold_mode_presets.json`（按 mode），切到目标时恢复它；无记录用默认 Normal 20 / Berserk 11。
  一次 SET 改 Mode + 全 95 键阈值 → 读回验证。网页阈值页「模式」下拉+切换按钮，GUI 同。
  另保留 `set_threshold_mode(mode)`（仅改 Mode 不动阈值）。实测 0→1 downs [11] → 0 [20]。
- 批量：`set_all_thresholds(value)` 一次 SET 整个 KeyConfiguration 将 95 键 down 阈值统一设为 value (11..100) 并读回验证；
  网页阈值页「全键阈值」输入 + 批量应用，GUI 同。官方默认 Normal=20、Berserk=11。

### 灯光（LampArray，2026-12-15 实测）

`GetLampArrayCapabilities`(field47) 回：LedCount 13 / KeyRgbCount 0 / BacklightCount 13 / MaxColorsPerFrame 13 /
MaxFrameBytes 282 / MinUpdateIntervalMs 20 / SupportsOwnerLease 1 → **只支持「装饰背光」role**（无 per-key RGB）。

- 初始 profile：`GK_Default` Id=1，Mode=1 Static，Rgb=0xFFFFFF，Speed=20，Brightness=51，Selector Role=Backlight；
- 灯光模式：除 OFF(0)/STATIC(1) 外，已实测 BREATHING(2)、WAVE(4) → SET Mode → GET 读回一致；[0..13] 全部 14 种（5 RIPPLE / 6 RAIN / 7 SNAKE / 8 FOLLOW / 10 LASER 也实测读回）。接口 `light_apply('set', mode=N, brightness=..., rgb=...)`；
  网页/ GUI 灯光页都有模式下拉（CUSTOM/MUSIC 未实测，可能需要主控帧数据）。
  已加支持但实测 EffectParam(8) 设置 50 后读回 0 → 设备忽略该字段。
- Speed (field5)：`light_apply(..., speed=N)` 已支持；实测 STATIC speed=80 读回一致，再恢复 20。web/GUI 灯光页有速度控件。
  State(field48).ActiveOwner=3 (Local)。
- **关背光做法**：SET field44 `KeyboardLampArrayProfileMessage`——复制原 profile，`Mode=0`（LAMP_ARRAY_MODE_OFF，
  注意必须显式编码 field3=0）、Brightness=0，Selector 改成 Target=Role(1)+Role=Backlight(1)。
  设置后 State.ActiveOwner=2(Profile)，读回 profile mode=0、brightness=0。
- **持久化**：SET field49 `KeyboardLampArrayStoreMessage{SaveActiveProfile=true, ProfileId=1}` → LastStatus=0(OK)；
  重连后仍为 OFF。脚本：`backlight_off.py`；关灯前状态备份 `captures/lamp_state_before_off.bin`。

### 逐灯自定义 frame（LampArrayFrame 45，2026-12-15 实测）

- `nml_api.light_frame(colors)`: 先发 KeyboardLampArrayOwner(46) {Owner=1 Host, OwnerId=1, LeaseTimeout=5000}，
  再发 KeyboardLampArrayFrame(45):
   Selector=Role/Backlight, Colors=13×{Index,Rgb,Brightness255}, GlobalBrightness255, FrameId=last+1, Commit=1, OwnerId=1。
  读回 KeyboardLampArrayState(48) field4 LastFrameId == frame_id → 验证。
- 实测：frame1 fid2 → last_frame_id 2 owner1 Host；frame2 fid3 ✓；之后 light_apply(“off”) 恢复。
- web 灯光页「逐灯自定义颜色（13 LED）」13 个 color picker + 应用 → POST /api/light-frame。
- 注意：这是 live frame（owner lease 5s）；profile 状态仍显示原 mode。

### 零点校准（ADC baseline，2026-12-15 实测）

官方 `AdcBaselineCalibrationPolicy(StableRangeAdc=99, StableStdDevAdc=40.0, MinStableFrames=30,
MinCaptureFrames=60, MinRetainedCaptureFrames=50, AllowedMissedFrames=5, OutlierTolerance=8.0)`。
实现：`nml_calibration.calibrate_zero()`；网页 `POST /api/calibrate`；GUI 工具页「零点校准」。

1. preflight: 心跳状态必须 `NORMAL`；读 KeyConfiguration + CalibrationTable；sensor→HID 必须一一对应；
   校验每 sensor 恰好 1 个 weight=0 点、有 weight>0 点、无重复 weight。
2. 读原 KeyData interval → SET KeyData=0 → SET Sensor Streaming=10ms → GET 确认 → 第一帧后 warmup 500ms。
3. **stability 1.5s**：≥30 帧、missed≤5；任一采样 < 最小正 weight 点的值 → 视为按下；
   range>99 或 stddev>40 → 忽略该 sensor（允许部分成功）。
4. **capture 2.5s**：eligible sensor 的样本需 ≥60；median ±8 过滤后需保留 ≥50；zero = round(mean(kept))。
5. 把 weight=0 的 value 改成 zero；按 weight 排序必须严格递减（单调校验）。
6. 停 Sensor 流；SET CalibrationTable (field15) → 等 2s → GET 回读比较；若 GET 超时就重连 handshake 再 GET。
7. 恢复原 KeyData interval。

实测：稳定窗 150–151 帧、capture 251 帧、**95/95 校准、0 ignored、readback OK**；
零值从 ~3937 变为 ~4089（当前静置 ADC 读数）。设备在 SET 校准表后短暂不响应 GET，重连后正常（代码已处理）。
备份：`captures/calibration_before_zero.bin` / `calibration_after_zero_attempt.bin`。

### 快速触发 (Rapid Trigger / S-RT，2026-12-15 实测)

设备侧结构：`ProfileMessage{Name(1), Id(2), repeated KeyForceZonesUnions(3)}` →
`KeyForceZonesUnionMessage{PtHidKeyCode(4), repeated ForceZones(2)}` → `ForceZoneMessage{ZoneStart(1,double),
ZoneEnd(2,double), Action(4)}` → `ForceActionMessage{Id(1)=1337, RapidTrigger(7)}` →
`RapidTriggerMessage{TriggerDeltaDown(1), TriggerVelocity(2)=0, PtHidKeyCode(3), TriggerDeltaUp(4)}`。

- 约束（官方 ProfileRapidTriggerValidator）：单 union 只能 1 个 zone，ZoneStart=0、ZoneEnd=1；Δdown/Δup 1..50；
  S-RT 阈值 11..100。S-RT 阈值通过 KeyConfiguration patch 写：`KeyMessage{PtHidKeyCode, KeyDownThreshold=x*100, KeyUpThreshold=200}`。
- 官方 apply 顺序（已实测）：
  1. SET `DeviceControl.ProfileApply{Enabled=true}` → GET heartbeat 应变成 `ForceCancel(1)`
  2. SET `Profile{Id=0, Name="Default"}`（reset）
  3. 每个 RT 键一条 SET Profile `{Name, Id, 一个 union}`（官方 BuildMessages 就是每 union 一条）
  4. SET KeyConfigurationMessage（只带 Configuration，**不带 Mode**）
  5. SET `ProfileApply{Enabled=false}` → GET heartbeat 应回 `Normal(0)`
  6. GET Profile + KeyConfiguration 读回验证
- 实测：Esc 0x00070029 → RapidTrigger（Δ5/5，阈值 20）读回一致；GUI、网页 `/api/rapid` 均可 apply/clear；
  clear 走保护流程 reset profile，读回 profile 为空。`nml_rapid.py` 中 snapshot / apply / clear。
- 注意：该 profile 方案 = 官方「按 profile 存 S-RT 阈值」的模型；apply 会重建整个 profile（若 profile 含非 RT 配置会拒绝）。

### SOCD（2026-12-15 实测）

`PTMessage` field 42 → `SOCDConfigMessage{1 PrimaryKeyCode, 2 SecondaryKeyCode,
3 Strategy(0 Off / 1 LastWin / 2 FirstWin / 3 Neutral / 4 MaxPriority), 4 PriorityKeyCode, 5 Enabled}`。

- 之前直接 GET A/D 对返回 ErrorMessage code 400 `SOCD pair not found` — 设备是 **第一次 SET 才创建 pair**。
- 流程：SET SOCDConfig → sleep 150ms → GET（带 primary/secondary）→ 比对 Enabled/Strategy/Priority → 读回一致 = OK。
- 实测：A(458756)/D(458759) → Strategy=1 LastWin, Enabled=1 → GET 一致 → 再 SET 0/Off,Enabled=0 → GET 一致。
- 接口：`nml_socd.py`（socd_get/set/off），网页 `/api/socd`（GET 参数 primary,secondary；POST {primary,secondary,strategy,enabled}），
  GUI「SOCD」标签（主/副键下拉、策略、启用、读取/应用）。目前一次配置一个 pair；策略值同官方枚举。

### 压力动作 / KeyMacro（2026-12-15 实测，部分）

- `ForceActionMessage{Id(1), KeyMacro(3)}` → `KeyMacroMessage{EnterEvents(5), ExitEvents(6)}` →
  `MacroEventMessage` oneof: Analog(1) / Button(2) / Delay(3)；
  Button=`BinaryInputMessage{HidDevice(1), PtHidKeyCode(2), Set(3)}`。
  实测样本：Enter=Button{key=A,set=1}，Exit=Button{key=A}（set 缺省=0 即抬键）。
- `ForceZoneMessage{ZoneStart(1,double), ZoneEnd(2,double), Action(4), ...}`；官方限制：
  active union ≤30、总 zone ≤90、每键 zone ≤3、macro enter/exit events ≤40。
- 实测：Esc → zone 0–50% → KeyMacro 输出 A；50–100% → 输出 D。读回 snapshot 解码 `out_labels: ['A'],['D']` 正确；
  网页 `GET/POST /api/pressure` 与 GUI「压力动作」标签均已测：set → readback → remove → profile 空。
- **多 union 已打通（2026-12-15 更正）**：早前「固件只接受 1 个 union」是误判。`GetProfile(9)` response 只返回第一个 union，
  但设备实际接受所有 union：
  - 证据：ProfileMemory used blocks 随 union 累加（2-zone KeyMacro 412、Analog 32、Toggle 32；两 union 444）
  - 证据：union0=KeyMacro + union1=Analog 后 5.0s 出现 Analog 才触发的 USB 重枚举 → union1 生效
  - `_verify_after` 改为「total − `_blocks_cost(expect_unions)` == free」(ProfileMemory)；不再比对 GetProfile 列表
  - `.union_cache.json` 存 commit 的 unions + total/free（footprint 匹配时 snapshot 用它显示全部 union）
  - `pressure_set_key` 现在保留其它 union、只替换本 key 的 union；混合 KeyMacro Esc + RapidTrigger F1 实测通过
- **多事件宏 / 抬起触发（更正）**：早前「只接受 1+1 事件」是因为 ExitEvents 为空被拒。用 memory 校验重测后：enter 2 / exit 1、exit [B down,B up]、enter A down → exit B down（不同键）都 ok；enter 空 / 仅 delay 被拒。
  **抬起触发** build_release_trigger_union(key,out)：enter=[out up]（无害），exit=[out down,out up] → 松开时敲 out 一次；pressure_set_release_trigger(...) / web 类型「抬起触发」。
- **压力自锁 (Pressure Toggle)**：`ForceAction Id=1338` + field10 `PressureToggle{1 LockForceZone, 2 UnlockForceZone, 3 HidKeyCode}`。
  官方 BuildProfilePayloads 归一化：ZoneEnd=lock%/100，LockForceZone→0（省略），UnlockForceZone→255，HidKeyCode=源键。
  实测 Esc lock=50% → 读回 zone end=0.5，toggle={lock:0, unlock:255, key:Esc}；网页/GUI 压力动作页「类型」可选。
  它和 KeyMacro 共用同一个 union（二选一）。

### ProfileMemory / 限制校验（2026-12-15 实测）

- 官方 ProfileFirmwareLimits: MaxActiveKeyUnions=30、MaxZonesPerUnion=3、MaxTotalZones=90、MaxMacroEventsPerSide=40；
  `nml_pressure._limit_error(unions)` 实现了同样校验，`_commit` 写前先检查。
- `_blocks_cost`（union12/zone12/RT14/analog8/toggle8/keymacro164+binaryEvent12...）估算所需 blocks；need > total 时拒绝写入。
- `nml_api.profile_memory_snapshot()` → {total,free,used,blocks{...}}；web `GET /api/profile-memory`；
  总览页显示「Profile 内存: used / total blocks used (free)」；GUI 总览同。
- 实测：set Esc KeyMacro → used 0→412 → clear → 0。

### 自动模式（前台应用 → 预设，2026-12-15 实测）

- `frontapp.swift` → NSWorkspace.frontmostApplication（bundle id + 名称）; 不弹窗无需 TCC。
- `nml_autoapp.py`: `auto_profiles.json` {enabled, bindings{bundle_id:{app_name,preset}}}；`AutoAppWatcher` 0.5s 轮询，
  前台应用稳定 ≥1s 且 app 绑定 → `nml_library.load_profile(preset)`（对应官方 automatic mode）。
- webdriver main 启动 watcher；`GET /api/auto`、`POST /api/auto` {action:enable|bind|unbind}
- 总览「自动模式」: 启用 checkbox、前台应用、预设选择 + 绑定、bindings 解绑。
- 实测：save auto_test(20) → threshold 11 → bind com.deepseek.dsh → enable → wait → 阈值回 20, status result ok → 收尾 disable/unbind/delete。

### 动作库（只读，2026-12-15）

- `nml_api.action_library()` 读官方 DefaultActions.json → 94 个内置动作，分类 game/gamepad/macros/mouse/system。
- `GET /api/action-library`；web 新 tab「动作库」：搜索 + 列表（name/category/description）。
- 只读（录制 UI 未做；多事件 KeyMacro 已可用）。

### 官方内置配置（DefaultProfiles.json，2026-12-15 实测）

- `nml_builtin_profiles.list_profiles()` → 7 个：delta-force 三角洲(7 union/2616 blocks/2 SRT)、
  gamepad Xbox(25/3500)、rapid-trigger-profile 快速触发(30/1140)、user-2 原神(5/1776)、
  user-2-2 绝地潜兵2(7/3508)、user-2-3 办公WPS(14/6152)、valorant 无畏契约(4/896/1 SOCD)。
- `apply_profile(id)`: confirmedPayloadBase64 → P._commit(unions, srt from confirmedSrtKeyThresholds)；
  confirmedSocdPairs → S.socd_set(priorityKeyCode 传 0)。
- 修 block cost: KeyMacro 事件要按 field5/6 **occurrence** 计数（有的 event 里 Button+Delay 合在一个
  MacroEventMessage 里）→ delta-force cost 2616（之前误算 3084）。已改 `_blocks_cost`。
- Web 总览「官方内置配置」下拉 + 应用按钮；`GET /api/builtin-profiles`、`POST /api/builtin-profiles/apply`。
- 实测：delta-force → ok 7 unions；valorant → ok 4 unions + SOCD strategy1 enabled；清理后回到 union0/20/NORMAL。

### 配置预设库（2026-12-15 实测）

- `nml_library.py`: `profiles/` 目录下的命名 JSON 预设。
  `list_profiles() / save_profile(name) / load_profile(name) / delete_profile(name)`
- save = `nml_backup.export_settings()` + preset_name/saved_at；load = `nml_backup.import_settings()`（会覆盖阈值/校准/profile/灯光）
- web: `GET /api/profiles`、`POST /api/profiles/save|load|delete`；总览页「配置预设库」输入名字 → 保存当前设置 → 列表 载入/删除
- 实测：保存「测试预设」6752B → 阈值改 11 → 载入 → 回 20 → 删除 → 列表空

### 设置备份 / 恢复（2026-12-15 实测）

`nml_backup.py`：`export_settings()` → JSON `{schema:'nml-force95-mac.settings-backup.v1', keyconfig_b64,
calibration_b64, profile_b64, lamp_state_b64, created}`；`import_settings(doc)` 写回并读回验证：
KeyConfiguration(field8) → 等1.2s→GET 比较；CalibrationTable(field15) → 等2s→GET（超时重连）；Profile（全部 union；export 用 effective unions 合并完整 ProfileMessage，import 用 _commit 写回；
带 SRT 阈值，memory block 验证）；Lamp state → `light_apply('set',...)` + Store。
实测：导出 → 改 Esc 25 + mode1 → 导入 → 恢复 Esc20/mode0；非空 KeyMacro profile 的 导出→clear→导入 也成功。 多 union 备份：Esc KeyMacro + F1 RT → 导出 2 unions → clear → import → 两个 union 与 F1 阈值 50 都恢复。
网页：`GET /api/settings/export`、`POST /api/settings/import`（总览页 导出设置 JSON / 导入设置）；GUI 工具页 导出设置… / 导入设置…。

### 恢复设备默认设置（DeviceControl.RestoreSettings，2026-12-15 实测）

- 发送 `PTMessage{Type=Set}` field50 → `DeviceControl.RestoreSettings(2)`（空 `RestoreSettingsCommand`）。
- 状态机：heartbeat 5(RestoreSettingsPending) → 6(RestoreSettingsDone) → 设备断开重枚举（0.6–3s，可能短暂出现又消失）→
  重连后 2(SensorBaselinePending) → 3(Done) → 0(Normal)。全程约 9.5s。
- 效果：校准表 3133→3422（工厂校准）、灯光变 STATIC；keyconfig 回到默认（本来就是）。
- 实现 `nml_restore.restore_default_settings()`（每轮重新 open/handshake 应对重枚举）；网页总览按钮
  `POST /api/restore-defaults`（有确认）；GUI 工具页「恢复默认设置…」。
- 风险：会重置设置——建议先 `export_settings()` 备份；我们测完已 `import_settings(backup)` 回滚。

- **多事件宏 / 抬起触发（2026-12-15 更正）**：官方 `KeyMacroMessage.EnterEvents/ExitEvents` 是数组，完全可用。
  之前“只接受 1+1 事件”的结论是因为当时 ExitEvents 为空 → 设备拒。改用 ProfileMemory 校验后重测：
  enter 2 事件/exit 1、exit [B down,B up]、enter A down→exit B down（不同键）都 accepted；
  enter 空、enter 只有一个 delay → 被拒。
  **抬起触发**：`build_release_trigger_union(key, out)` = enter [out up]（无害）+ exit [out down, out up]，
  松开源键时敲一下 out；`pressure_set_release_trigger(key, out)`；web 压力动作页类型「抬起触发 (松开时敲目标键)」。

### 手柄模式（键盘→手柄按钮，2026-12-15 实测，部分）

- 官方 gamepad mode = 部署保留的 "gamepad" profile，动作是 KeyMacro/AnalogMacro 且 HidDevice=Gamepad。
  我们实现了 KeyMacro 版本：`HIDDeviceMessage{Id=1, HidDeviceType=Gamepad(1)}` + PtHidKeyCode=GAMEPAD_*，Set 1/0 按下/松开。
- `action_gamepad / build_gamepad_union / pressure_set_gamepad`；decode_zone 新增 kind 'gamepad' + gp_codes。
- 支持 15 个按钮：A/B/X/Y/LB/RB/Back/Start/L3/R3/Guide/DPAD_UP/RIGHT/DOWN/LEFT
  (值 4278255617..4278255627, 4278255680..4278255683)。
- web 压力动作页类型「Gamepad 手柄按钮」+ 按钮下拉；GUI 第4类型同。
- 实测：Esc→A ok (kind gamepad, gp_codes [4278255617])；Esc→A + F1→B 多 union ok；GUI list 显示「Gamepad A」。
- 默认映射: 官方 WebApp auto-config（H=458752 offsets → gamepad template payloads）已对齐：
  W/A/S/D → 左摇杆；O/K/L/; → 右摇杆；Q/P → LB/RB；E/I → 左/右扳机；G/H/B/N → A/B/X/Y；
  X/, → 摇杆按下；Backspace/Enter// → Back/Start/Guide；方向键 → DPAD。
  25 unions（8 analog + 17 gamepad），used 3500 blocks。web 按钮「手柄默认映射」/ GUI 同。
- 未做：UI 的官方手柄模式开关状态（GamepadModeEnabled 只是官方本地偏好）。

### 宏序列（连招 / 连发，2026-12-15）

- `build_sequence_union(key, items)` / `pressure_set_sequence(key, items)`:
  items=[{'code','gap'}] → 每个键: down(无delay) → up+delay(gap)（官方 delta 宏同构，delay 与 Button 在同一条 MacroEventMessage）。
  ExitEvents = 一个无害的 last up。
- web 压力动作页类型「宏序列 (连招 / 连发)」+ 序列输入："A 30 B 30 C"（数字=等待 ms）。
  例如 "A 30 A 30 A" 可做连发。上限 40 个 enter event（N 键 → 2N events）。
- 实测 Esc→A/B/C gap30：ok，used 272，out_labels [A,B,C]。
- 注意：不能有「纯 delay」事件（会 readback mismatch）→ 这是之前 sequence 失败的原因；delay 必须附带在 Button 事件上。

### 手机式大小写（轻按小写 / 重按大写，2026-12-15）

- 默认 settling=50ms + ExclusiveExecution=True（照官方 multi-zone 默认：delta/valorant/user-2 都是 50ms、很多 exclusive=1）。稳定延时用于避免快速重按途中先触发低区小写。

- `build_case_union(key, letter_code, split=0.5, settling=50, exclusive=True)` / `pressure_set_case(key, letter, split)`:
  0–split zone: KeyMacro [letter down]/[letter up]（小写）
  split–1 zone: KeyMacro [LeftShift down, letter down]/[letter up, LeftShift up]（大写，LeftShift=458977）
- web 压力动作页类型「手机式大小写 (轻按小写 / 重按大写)」：低压力输出选字母 + 分割 %。
- 注意：多事件必须**每条 event 一个重复 field5/6 occurrence**；把多个 event 塞进一个 payload 会被当 1 个（cost 412 而非 436）。
- 实测 A：set ok，used 436，out_labels [A] / [A, LeftShift]。实际按压手感需真实验证。
#### 抬起触发版（2026-12-15）

- `build_case_union_release(key, letter, split=0.5, settling=0, exclusive=True)` / `pressure_set_case_release(...)`:
  EnterEvents = [letter up]（无害）；ExitEvents 才输出：低区 [letter down, letter up]（小写），高区 [Shift down, letter down, letter up, Shift up]（大写）。
- 按下时不输出，抬起时按所在区间输出（官方 Macro Library 把 ExitEvents 叫「抬起事件 / Run On Release」）。
- used 460（每区多 1 个无害 enter 事件；正常版 436）。web 类型「手机式大小写 · 抬起触发版」→ action case_release。
- 仍需实按验证固件对 ExitEvents/区间切换的行为；这是为解决「重按先小写」的备选方案。


### 压力区间高级选项（2026-12-15 实测）

`ForceZoneMessage` 还有 `ZoneSettlingTime(3)`（稳定延迟 0–5000ms）、`ExclusiveExecution(5)`（独占执行）、`VibrationFeedback(6)`（震动反馈）。
实测 KeyMacro 双 zone 设 settling=100 / exclusive=1 / vibration=1 → 读回一致；toggle / analog 也支持 opts 参数。
网页/GUI 压力动作页新增「稳定延迟(ms)」「独占执行」「震动反馈」。

### 模拟输入（AnalogMacro，field6，2026-12-15 实测）

- `ForceZone.Action.field6 = AnalogInputMessage{HidDevice(1){Id(1),HidDeviceType(2)}, PtHidKeyCode(2), DirectionPositive(3), KeyMacroValue(4)}`
- `PTKeyCodes.HIDKeyCode`: 4278255664..69 = GAMEPAD_X/Y/Z/RX/RY/RZ（默认 profile 的 sample 是 GAMEPAD_Y 正向）
- 实测 Esc → GAMEPAD_Y + → SET 读回 ok: `kind=analog, action_id=7410, device_type=1, code=4278255665, positive=true`
- 重要：设备按 proto3 **省略零值字段**（dev_id=0 的 HIDDevice.Id、value=0 的 KeyMacroValue 不能显式编码 0）——
  否则字节不等 → readback mismatch（其实已被接受）。修 build 后通过。
- 设备在设/移除 AnalogMacro 后约 5.4s 会 **USB 重枚举**（usbmodem 号 21101→21103→21101，中间约 0.5s 无端口）。
  `NmlDevice.__init__` 已改成找不到端口/ open 失败时循环重试最多 8s。
- 网页压力动作页 类型「Analog 模拟输入 (手柄轴)」+ 轴下拉 + 方向 ±；GUI 同。物理手柄效果未验证（没有实测手柄输入）。

### CFU HID（version 读取已通，2026-12-15）

HID vendor page 0xFA00 / collection 0xF5 / reports 0x20–0x25 是 Component Firmware Update 的通道。
- HIDReportDescriptor (371B) → usage 映射：VERSION_FEATURE 0x42 → Feature report 0x20 (60B)；
  CONTENT_OUTPUT 0x31 → Output 0x20；CONTENT_RESPONSE 0x29 → Input 0x22；OFFER_OUTPUT 0x1e → Output 0x25；
  OFFER_RESPONSE 0x1a → Input 0x25。
- Input Monitoring 已授权（用户密码确认后 CGPreflightListenEventAccess=true；IOHIDDeviceOpen rc 0）。
- `nml_cfu.read_version()` 调 hidcfu_probe 读 feature report 0x20 (61B)。按 CFU spec 5.1.2 解码：
  component_count=1, protocol_version=2, firmware_version_raw=0x01000009 → 1.0.0.9（设备 info 的 Fw 1.0.9）。
  raw: 20 01 00 00 02 09 00 00 01 07 00 00 ...
- web `GET /api/cfu/version`；总览「读取 CFU 版本（需 Input Monitoring）」按钮。
- 未做：真正的固件刷写 (offer/content 流程) — 无本地固件镜像（需云端下载），风险高，没执行。

## smoke_full.py（2026-12-15）

`python3 smoke_full.py` 真实设备全量回归（约 20s）：status → 阈值 25/20 → 灯光 BREATHING/OFF →
KeyMacro set/clear → RT apply/clear → SOCD set/off → backup export → gamepad auto 25 unions → final state。

## selftest.py 扩展（2026-12-15）

`python3 selftest.py` 现在包含逻辑回归断言（无需设备）：
KeyMacro/Analog/Toggle/RT 的 block cost（412/32/32/38，混合 444）、`_limit_error`（4 zones / 31 unions）、
`decode_zone` 的 5 种 kind（keymacro/analog/pressure_toggle/gamepad/rapid_trigger）、`_union_key` 等。

## Web Serial 静态版（web-serial/，新）

纯静态网页驱动：不依赖本地 Python，浏览器用 Web Serial API 直接开串口。
- 目录：`web-serial/index.html` + `proto.js`（JS 版 frame/xid/protobuf）+ `hid_names.json`
- 已做：连接/握手/设备信息/读阈值/KeyData 实时压感（真机样本对照过 JS 解码）
- 需要桌面版 Chrome/Edge；HTTPS（GitHub Pages）或 localhost
- 部署说明见 `web-serial/README.md`

## Linux 支持（新增，未在真实 Linux 机器上实测）

除两处 macOS 专属代码外，协议/业务全是纯 Python，可在 Linux 上使用：
- `find_force_port()`: Linux 分支读 /sys 的 idVendor/idProduct（0483:5740）找 /dev/ttyACM*（/ttyUSB*），
  也可 `NML_FORCE_PORT=/dev/ttyACM0` 覆盖；无 udevadm 也行。
- `_configure()`: Linux 用 termios (B1152000 / termios2 BOTHER 兜底)，TIOCMBIS 设 DTR+RTS。
- 运行：`python3 webdriver.py --no-browser --port 8765`（web）或 `python3 force95gui.py`（Tk GUI，一样全功能）。
- 权限：用户需在 dialout 组 (Debian/Ubuntu: `sudo usermod -aG dialout $USER`，重新登录) 或用 udev 规则。
- 限制：CFU HID 版本读取 (macOS Swift hidcfu_probe) 未移植到 Linux；自动模式在 Linux 需 `xdotool`（否则 frontmost 为 None）。
  LampArray frame / 全部串口功能 都不依赖系统，Linux 同样可用。
- 未验证：这台机器是 macOS，Linux 分支是按 Linux API 写的，还没在真实 Linux 上跑过（需要你或 CI 试）。

## 用法（在普通 Terminal 里跑，不经 DSH 沙箱）

```bash
cd ~/nml-force95-mac
python3 force95ctl.py info            # 握手 + 设备信息/心跳/当前流间隔
python3 force95ctl.py thresholds      # 列出每键 mapping 和阈值（只读）
python3 force95ctl.py monitor --duration 10 --live   # 每键 0-100% 压力实时显示（KeyData 流）
python3 force95ctl.py monitor --source sensor --duration 2 --raw  # 原始 ADC 矩阵
python3 force95ctl.py set-threshold 0x00070029 25 --yes  # 写压力阈值（会提示确认；--yes 跳过）
python3 force95ctl.py dump -o force95-dump.json          # 导出键配置/校准表
```

`--port /dev/cu.usbmodem21101` 可以手动指定端口；默认通过 ioreg 的 USB 树自动找 Force Sensor。
`NML_FORCE_PORT` 环境变量也能覆盖。

## GUI：Force95 Control.app（Tkinter 原生窗口）

双击项目目录里的 `Force95 Control.app`，或者：

```bash
cd ~/nml-force95-mac
python3 force95gui.py
```

标签页：**总览 / 压感 / 压力阈值 / 灯光 / 工具 / 功能对照**。
压感页用 13×8 的格子实时显示 95 个键的 0–100%（KeyData，约 100Hz）。
阈值页选中一行 → 输入 11–100 → 「写入并读回验证」。灯光页有关灯/开灯、亮度、颜色、Store 持久化。

## 网页驱动（本地 HTTP + SSE）

```bash
cd ~/nml-force95-mac
python3 webdriver.py                 # 默认 http://127.0.0.1:8765/，自动开浏览器
python3 webdriver.py --port 8765 --no-browser
```

也可以双击 `Force95 Web.command`。浏览器标签页：**总览 / 压感 / 压力阈值 / 灯光 / 功能对照**。

本地 JSON API（只监听 127.0.0.1）：

- `GET  /api/status` → 设备信息、心跳状态、流间隔
- `GET  /api/thresholds` · `POST /api/thresholds {code,value}` → 读/写阈值（写后读回验证）
- `GET  /api/light` · `POST /api/light {action:"off"|"on"|"brightness", brightness, rgb, store}`
- `GET  /api/sensor?duration=0.3` → 120 个 ADC 快照
- `GET  /api/socd` → 当前返回 pair not found（空 profile）
- `GET  /api/stream?source=keydata` → SSE，10ms 采样、约 30fps 推浏览器

注意：同一时间只能有一个程序占用键盘的配置串口（CLI / GUI / 网页驱动 互斥）。

## 文件

| 文件 | 说明 |
|---|---|
| `nml_core.py` | 帧编解码 / varint / protobuf 编解码 / NmlDevice 会话 / 端口自动检测（纯标准库） |
| `force95ctl.py` | CLI：info / thresholds / set-threshold / monitor / dump |
| `nml_api.py` | 高层服务层：状态 / 阈值 / 灯光 / SOCD 探测 / Sensor 快照（GUI 与网页共用） |
| `nml_calibration.py` | 官方同款 ADC 零点校准（稳定窗→采样→写表→回读验证） |
| `nml_rapid.py` | 快速触发 / S-RT（ProfileApply protection → profile → SRT 阈值 patch） |
| `nml_socd.py` | SOCD 配置（SET→GET 验证，Strategy / Enabled） |
| `force95gui.py` + `Force95 Control.app` | Tkinter macOS GUI 与可双击 app bundle |
| `webdriver.py` + `web/` + `Force95 Web.command` | 本地 HTTP+SSE 网页驱动 |
| `probe.py` | 最小握手探针 —— **就是它在本机验证成功的** |
| `probe2.py` / `inspect_streams.py` / `timing_test.py` | 探针：配置/校准/开流抓帧、帧率与 ADC 解包 |
| `extracted/` | 官方 1.2.46.0 安装包解开后的 .NET 程序集（368MB） |
| `decompiled/` | ilspycmd 反编译得到的 Services / Contracts / Management 等 C# |
| `tools/` | innoextract 1.9 + PR210（自己编译）、.NET 8 runtime、ilspycmd |

## 实测结果（2026-12-15，macOS 27.3 arm64）

| 功能 | 结果 |
|---|---|
| `info` 握手 | ✅ Force95 / rev AA5 / fw 1.0.9 / serial `cdab…6805`（16B） |
| `thresholds` | ✅ 95 键，全部 down=20、up=2；mode 0 (Normal)；config `genera_key_map` v1.0.0 |
| `dump` | ✅ 95 条校准表，每传感器 3 个点（weight 0/200/400）；52KB JSON |
| `monitor`（KeyData） | ✅ 2s 收 201 帧（10ms/100Hz）；空载 4 个键 force=10（level 0） |
| `monitor --source sensor` | ✅ 120 值（10×12，12-bit ADC），2s 201 帧=100Hz；raw&0xFFFF |
| `set-threshold` | ✅ Esc 0x00070029：down 20→25（2000→2500）读回 OK；再改回 20，dump 与写前全等 |
| 状态机 | 初期心跳 `SENSOR_BASELINE_PENDING`→`DONE`→`NORMAL`；现在 NORMAL、流 interval=0 |
| 零点校准 | ✅ 95/95 校准、0 ignored、readback OK（150 稳定帧 / 251 捕获帧）；GUI/网页/CLI 模块实测 |
| 快速触发 | ✅ Esc → RT(Δ5/5, 阈值20) 读回一致；protection→reset→union→patch→off 流程实测，GUI/网页可 apply/clear |
| SOCD | ✅ A/D pair：SET 创建 → LastWin+Enabled 读回一致 → 改回 Off/Enabled=0；GUI/网页/模块全部实测 |
| 压力动作 | ✅ 多 union：Esc 两段分区 0–50%→A / 50–100%→D；KeyMacro+RT 混用实测；memory block 验证 |

**踩到的坑**：macOS 的 O_NONBLOCK 串口 `os.write` 会部分写——1.6KB 的 KeyConfiguration SET 只写进了
1024/1684 字节，剩下的丢了，设备没有任何报错、直接忽略。`nml_core.send_raw` 现已改成循环写满
（遇到 BlockingIOError 用 select 等可写）。修完以后阈值写入立刻成功。

测试副作用：只改过 Esc 阈值并已恢复原值；发过一次 `SET Profile{Id=0,Name="Default"}`（当时 GET profile
为空、本来就是默认态）及 protection on/off。最终 `force95-dump.after-restore.json` 与写前
`force95-dump.before-write.json` 完全相等，心跳 `NORMAL`、两条流 interval 均为 0。

## 没做 / 局限

- 没做内核驱动，也不需要：macOS 原生 HID 键盘 + 用户态串口工具就够。
- 有 Tkinter 窗口 GUI 和本地网页驱动；没有常驻菜单栏 App。
- 没做：宏、profile/动作、RGB LampArray、SOCD、固件升级（CFU）、模拟手柄等官方全功能。
- 这些高级配置目前仍建议用 Windows 电脑的官方 NML 驱动；官方 App 界面上的设置存在设备里，写在键盘上的阈值与固件逻辑本身不依赖 macOS 驱动。
- 不能和 Windows 版官方 App 同时占着同一个设备串口。

## 官方包溯源

- 页面：https://tapsynctech.com/drivers.html
- 页面内嵌最新版本：1.2.46.0 / 2026-12-02 / Windows 10-11 x64 / 154.1 MB
- 直链：https://tapsync-official-website.oss-cn-hangzhou.aliyuncs.com/products/nml/installers/nml-1.2.46.0-windows-x64.exe
- SHA-256（已核对一致）：`64f4227f58f0665498ad87a0b2f4f00400f785a8400bbe476c255f93b5fb2089`
- 安装器是 Inno Setup 6.7.0 → innoextract 1.9 读不了，用 GitHub dscharrer/innoextract PR #210 编译后解包。
- 解包出 .NET/WPF app：NML_Core.Services (设备协议)、NML_Core.Management (状态机/逻辑)、NML_Core.Contracts (protobuf 生成代码) 等。
- 用 ilspycmd 9.1（配 .NET 8 runtime）反编译。

## 下一步可做

- 解决多 union 限制、宏录制、profile 管理、CFU 固件升级（风险高，慎做）
- GUI 可继续打磨：阈值滑块、按官方布局排布键盘、托盘常驻

### 设备能力 (16-21，2026-12-15)

- `device_capabilities()` 读 HidDeviceState/Support(16/17)、ScanDeviceState/Support(18/19)、
  InputDeviceState/Support(20/21)。
- 17 的 SupportedHidDevices (repeated HIDDeviceStateMessage{HidDevice,Reporting}) 解出：
  keyboard / mouse / gamepad，reporting 都=1；16 hid_state=keyboard reporting=1。
- 18-21 返回 raw_hex（scan/input 结构复杂未完全解码）。
- `GET /api/capabilities`；总览页「设备能力」+「读取设备能力」按钮。
- 22 ResistanceCalibration → ErrorMessage: "Resistance calibration is not supported."

### 震动测试 (MotorControlMessage 41，2026-12-15)

- `MotorControlMessage{Enable(1), Duty(2), Frequency(3), Duration(4)}`；GET field41 返回错误
  "Get command not supported for this property" → 只支持 SET。
- `nml_api.vibration_test(enable=1, duty=30, frequency=100, duration=100)` 发一个 100ms 测试震动，
  检查无 error response；web 压力页「震动测试 100ms」按钮 → POST /api/vibration-test。
- 实测 ok，随后心跳 NORMAL。（是否真的震动未用仪器确认）
- 注：force zone 的 VibrationFeedback 已早前实现；这是独立的马达测试。

### 原始 ADC 矩阵（2026-12-15）

- 压力页新增「原始传感器 ADC（10×12，12-bit）」：按钮 GET /api/sensor?duration=0.3 → 120 格矩阵（按 max 着色，title 显示 index/ADC/flags）
- 修复 capture_sensor 的 stats bug：min/max/mean 之前用未 mask 的原值（含 high16 flags）→ mean 8.7M；
  现在都基于 v&0xFFFF。实测 count 120, resolution 12, 10×12, 31 frames, min 3643 max 4094 mean 3990.5。


### 压感媒体键 / 鼠标键（2026-12-15）

- 媒体键：`build_media_union / pressure_set_media` → keyboard-device KeyMacro，code 用 KEY_MEDIA_*（音量+ 786665、音量- 786666、静音 786658、播放暂停 786637、上一首 786614、下一首 786613）。
- 鼠标键：`build_mouse_union / pressure_set_mouse` → HIDDevice{Id=1, HidDeviceType=Mouse(2)} + MOUSE_BUTTON_LEFT 4278321153 / RIGHT 4278321154 / SCROLL(中键) 4278321155。
- web 压力动作页类型「媒体键 (音量/播放)」「鼠标键 (左/右/中键)」+ 下拉。实测各 212 blocks，设备接受。（鼠标移动 analog 未做）

### 批量手机式大小写（A–N，2026-12-15）

- `pressure_set_case_batch(codes=None, split=0.5)` 默认 A–N 14 个字母 → 14×436=6104 blocks（≤6480）。
  26 个字母需要 11336 blocks 放不下。web 按钮「批量手机大小写 (A–N 14字母)」→ action case_batch。
- 实测 ok：keys 14, used 6104；之后 clear。

### 压感灯效（2026-12-15）

- 压力页 checkbox「压感灯效」+ 选键。开始压感监控 (SSE KeyData) 后：每帧取所选键 level →
  HSL hue 210→0、Light 30..55 → 13 灯同色 → POST /api/light-frame（60ms 节流）。
- 取消勾选 → light off。视觉/真灯效果未验证。

### 半区版大小写（压缩实验，2026-12-15）

- 普通手机式大小写：436 blocks/字母（两个 zone，各一个 KeyMacro）。
- 压缩：`build_case_union_half(key, letter, split=0.5)` 只放 split..1.0 高压区（LeftShift+letter），**236 blocks/字母**。
  → 26 个字母 26×236=**6136 ≤ 6480**（余 344），`pressure_set_case_batch_half` 实测 ok (used 6136, keys 26)。
- 未验证点：压力在 0–0.5 没有配置 zone 时，设备是否回退走原 KeyConfiguration 的小写 → 需实按确认。
  官方校验没有强制覆盖 0–1（只查 0≤start≤end≤1）。
- web：实验按钮「半区版大小写 (26字母·实验)」→ action `case_batch_half`。



## 公开仓库说明（未包含官方文件）

- 本仓库不含 decompiled/ 与 extracted/（官方反编译代码/资源）以及官方安装包。
- 所以「官方内置配置」「动作库」「gamepad 默认映射」等要读取官方 DefaultProfiles/DefaultActions JSON 的功能，
  需要你从自己合法拥有的官方安装包里提取相应文件放到 extracted/app/data/resources/bundled/... 后才会工作。
  selftest 在这些文件缺失时会 SKIP 相关断言。
