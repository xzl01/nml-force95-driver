# NML Force 95 macOS 驱动 — 功能覆盖

更新：2026-12-15（round 32）。图例：✅ 实测通过 · ⚠️ 部分实现 / 有限制 · ❌ 未做

## ✅ 已实测通过

| 功能 | 说明 |
|---|---|
| 设备识别 / 握手 / 心跳 | Factory 名 Force95、Fw 1.0.9、serial、心跳 NORMAL |
| KeyData 压力流 | 100 Hz，0–100%，每键 |
| Sensor 原始 ADC | 120 值 10×12、flags、min/max/mean、UI 矩阵 |
| 压力阈值 | 95 键逐键 11–100，读回；全键批量 set_all_thresholds |
| 常规 / 狂暴 模式 | per-mode 阈值表（threshold_mode_presets.json）；无记录默认 20 / 11 |
| 灯光 LampArray | 开关 / 亮度 / 颜色 / 14 种模式全可设 / 速度 / Store / 逐灯自定义 frame (Owner lease, LastFrameId 验证) |
| 压感媒体键 / 鼠标键 | KeyMacro: media code、HIDDevice Mouse 左/右/中键 |
| 批量手机大小写 | A–N 14 字母（436×14=6104 blocks）|
| 压感灯效 | KeyData level → HSL → light-frame 13 灯（JS SSE）|
| 零点校准 | 稳定窗+采样→median→写表→读回 |
| 快速触发 RT | 0–100% 全区 + Δdown/Δup + S-RT 阈值；多键；与其它 union 混用 |
| SOCD | 一对键 + Strategy + Enabled；SET→GET |
| 宏序列（连招/连发） | build_sequence_union: down→up+delay 事件；web 序列输入 |
| 压力动作 KeyMacro | 单键 2 段分区（最多 3 zone）；多 union 多键 |
| Pressure Toggle 压力自锁 | Lock% → ZoneEnd=lock/100, Unlock=255, HidKeyCode=key |
| AnalogMacro 模拟输入 | GAMEPAD_X/Y/Z/RX/RY/RZ，方向 ±，dev/type/id |
| 手柄模式 | 15 个按钮 + 摇杆/扳机轴；官方 auto-config 25 键映射 |
| 区间高级选项 | ZoneSettlingTime 0–5000ms / ExclusiveExecution / VibrationFeedback |
| ProfileMemory | 限制校验（union≤30 zone≤90 每键≤3 macro≤40）+ used/free 显示 |
| 设置备份 / 恢复 | keyconfig+calibration+profile(全 union)+lamp JSON |
| 恢复设备默认设置 | RestoreSettings 状态机 5→6→2→3→0 + 重枚举 |
| 配置预设库 | 命名保存/载入/删除整机设置 |
| 自动模式 | 前台应用稳定 ≥1s → load 绑定预设（NSWorkspace frontapp） |
| 官方内置配置 | DefaultProfiles.json 7 个全部可应用（含 SRT / SOCD） |
| 设备能力 | HID support keyboard/mouse/gamepad；scan/input raw |
| CFU version 读取 | feature report 0x20 → fw 1.0.0.9, protocol 2；刷写未做 |
| 动作库（只读） | 官方 DefaultActions.json 94 个内置动作，web tab 搜索 |
| 震动测试 | MotorControlMessage 41 SET（100ms Duty30 Freq100） |
| 多 union | 同一 profile 多键并行；与 RT 混用；memory block 验证 |

- **Linux**：新增平台分支（/sys 端口发现 + termios 1152000）；未在真实 Linux 实测。

## ⚠️ 部分实现 / 固件限制

- **多事件宏**：已更正为可用（之前 ExitEvents 为空导致被拒）；抬起触发已支持。
- **手柄模式**：没有照搬官方 UI 的 GamepadModeEnabled 本地偏好开关。
- **EffectParam(8)**：设 50 读回 0 → 设备忽略。
- **闪念 ADC scan/input**：18–21 只返回 raw hex（未完全解码）。

## ❌ 未做

- **CFU 固件升级**：已授权 Input Monitoring，
  CFU version 读取成功（component_count 1 / protocol 2 / fw 0x01000009 → 1.0.0.9）；固件刷写未做（镜像需云端下载，风险高）。
  Input Monitoring TCC 权限；`CGPreflightListenEventAccess()=false`，IOHIDDeviceOpen 返回 NotPermitted。
- 玩家社区、AI 教练、训练场（官方云端 / Unity 小游戏）。
- 多 profile 并存（设备只有 0/1 个 active profile slot 的概念）。
