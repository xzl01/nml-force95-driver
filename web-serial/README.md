# NML Force95 · Web Serial 静态网页驱动

![preview](preview.png)

> ?demo=1 可看演示数据（无需设备）

**不需要 Python。** 浏览器用 Web Serial API 直接打开 NML Force Sensor 的串口。

## 文件

- `index.html` — 页面（连接、设备信息、读阈值、KeyData 实时压感）
- `proto.js` — JS 版协议：0x50 frame/XOR、varint/protobuf、`Transport`（xid 请求应答）
- `hid_names.json` — HID 键名表
- `test_samples.json` — 从真机抓的解码测试样本（可选）

## 限制（Web Serial）

- 需要 **桌面版 Chrome / Edge**（Safari、Firefox 不支持 Web Serial）
- 需要安全上下文：**HTTPS**（GitHub Pages 是）或 `localhost`
- 点击「连接设备」后在浏览器弹窗里选串口（NML Force Sensor, VID 0483 / PID 5740）
- 手机 / iPad 不行
- 只支持一个标签页占用串口

## 本地测试

```bash
cd web-serial
python3 -m http.server 8000     # 只是静态文件服务器，不做任何串口操作
# Chrome 打开 http://localhost:8000
```
（也可以直接 double-click index.html，但 file:// 可能不是安全上下文，建议用 localhost）

## 部署到 GitHub Pages

这个目录是纯静态的，可以直接作为 Pages 根目录：

1. 建一个 GitHub 仓库，把本目录内容推到 `main`
2. Settings → Pages → Deploy from a branch → `main` / `(root)`
3. 打开 `https://<user>.github.io/<repo>/`

用 Actions 也行（actions/upload-pages-artifact + deploy-pages）。

⚠️ 不要把这个仓库的 `decompiled/`、`extracted/` 上传（官方反编译/资源文件）。
只发布 `web-serial/` 这个静态目录即可。

## 已实现 / 未实现

已实现：
- 连接 → 握手 → 设备信息 (name / fw / revision / protocol / serial)
- 阈值：读 KeyConfiguration 表 + 行内修改（写 field8 → 1200ms 后读回验证）
- 灯光：读 field48；写 field44（mode 0–13 / brightness / rgb / speed）；可选 Store(49) 后读回；关灯
- SOCD：field42 get/set（primary/secondary/strategy/enabled/priority）
- Mac / Win 键位：用 KeyMacro union（官方“自定义按键”机制）交换 LAlt↔LGUI / RAlt↔RGUI 的输出（设备无 RGUI，LAlt/LGUI 生效）；
  启动时检测并还原旧版 field1 交换（SENSOR_WIN 基线）；commitUnions + memory 验证；localStorage 记状态
- 压力动作：2 区 KeyMacro（轻/重输出，split 11–99）、AnalogMacro（6 轴 ±，value 100）、Gamepad 按钮（15 键）、清除此键 union
- 快速触发 RT：读/写 rapid trigger union（delta down/up + threshold），走完整保护序列 + memory 回读验证
- KeyData 实时压感（20ms）

还没搬：零点校准、备份/恢复、官方内置配置等。
