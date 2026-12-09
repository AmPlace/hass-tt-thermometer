# TT 温湿度计 for Home Assistant

Cozylife TT 温湿度计的 HA 原生集成。**纯本地 BLE**（不连原厂 App、不用云、无需 local_key）。兼容 ESPHome Bluetooth Proxy 与 HA 原生蓝牙适配器。

> 个人逆向项目。协议来自 APK 静态逆向 + root Android/frida 抓真帧 + Mac 真机重放验证，详见 `AmPlace/dot` 的 `devices/tt-thermometer/research/`。

## 功能
- 传感器：温度 °C / 湿度 % / 电量档位 %
- 二元传感器：在线状态
- 按钮：立即刷新
- 事件触发（广播出现）+ 定时轮询（UI 可配，默认 300s）

## 安装（HACS 自定义源）
1. HACS → ⋮ → 自定义存储库 → 填 `https://github.com/AmPlace/hass-tt-thermometer` → 类别 Integration
2. HACS 搜 "TT Temperature/Humidity" → 下载 → 重启 HA
3. 设置 → 设备与服务 → 添加集成 → 搜 "TT Temperature/Humidity Sensor"
4. **自动列出附近叫 TT 的设备，直接选一个**；若列表为空或随机地址变化导致连不上，选「手动输入地址」从 HA 蓝牙页面读当前广播地址填

## 前置条件
- HA 蓝牙集成可用（ESPHome Bluetooth Proxy 已开 `bluetooth_proxy.active`，或 HA 主机蓝牙适配器）
- 温度计**未被手机 Cozylife App 连接**（被 App 占用时不广播，集成会显示离线）

## 协议
- 帧 `[ver=01][seq][data17][crc8]`，20B/包，CRC8 poly=0x07
- 握手 cmd0 → cmd1Verify(10片) → 逐个 dpid 读
- deviceKey = `MD5(uid)[0:10]` 每字符 `%10`（uid 派生，非凭据）
- 解码：温度 dpid30 = `(v-2730)/10`°C（备用 dpid8 = v/10）、湿度 dpid4 = v%、电量 dpid9 = v/10（档位，clamp 0-100）
- **广播不含温湿度**，必须连接握手，故不能用被动 BLE 监听方案

## 实体
| 实体 | 类型 | 说明 |
|---|---|---|
| `sensor.*_temperature` | 温度 | °C |
| `sensor.*_humidity` | 湿度 | % |
| `sensor.*_battery` | 电量 | %（纽扣电池档位，APK 官方公式） |
| `binary_sensor.*_online` | 连接 | 在线状态 |
| `button.*_refresh_now` | 按钮 | 手动刷新 |

## 安全边界
只读。不实现任何写控制（配网/恢复出厂等破坏性命令未实现）。

## 版本
0.1.0 — 初始版本（协议真机验证，离线单测 9 项通过）。
