#!/usr/bin/env python3
"""TT 温湿度计 BLE 协议（Cozylife BlePackage，纯函数，可离线单测）。

协议来源：Cozylife APK jadx 静态逆向 + root Android/frida native hook 抓真帧 +
Mac bleak 真机重放验证（见 dot: devices/tt-thermometer/research/）。

帧格式（每包固定 20B）：[ver=0x01][pkgSn][data 17B][crc8]
  pkgSn: 0x00..0x7F 普通 / 0x80|idx 最后一包
  crc8: poly=0x07, init=0, 覆盖 ver+pkgSn+data(19B)

流程：cmd0(搜设备) → cmd1Verify(握手11片) → 逐个 cmd2(dpid) → 解析响应

响应：[cmd=0a][len][dpid][value(len-1 B)] 循环；整数 litStrHexToInt(字节反序)
解码：温度 dpid30=(v-2730)/10°C（备用 dpid8=v/10）、湿度 dpid4=v%、电量 dpid9=v/10
"""
from dataclasses import dataclass

# GATT
SERVICE_UUID = "00001910-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "00002b11-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "00002b10-0000-1000-8000-00805f9b34fb"

# deviceKey: MD5(uid)[0:10] 每字符 %10 拼接；uid=5620550 → 7831921207（非凭据，公开派生）
DEVICE_KEY = "7831921207"
DATA_LEN = 17
DEVICE_HINT_NAME = "TT"   # 广播 local_name，用于 HA 蓝牙发现筛选
PKT_LEN = 20


def crc8(data: bytes) -> int:
    """CRC-8 poly=0x07 init=0 (APK CRC8Util.calculateCRC8 逐位一致)。"""
    c = 0
    for x in data:
        c = (c ^ x) & 0xFF
        for _ in range(8):
            c = ((c << 1) ^ 7) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c & 0xFF


def build_packet(seq: int, data17: bytes) -> bytes:
    """封装一包 20B：ver + seq + 17B data + crc8。"""
    body = bytes([0x01, seq & 0xFF]) + data17[:DATA_LEN].ljust(DATA_LEN, b"\x00")
    return body + bytes([crc8(body)])


def verify_packet(pkt: bytes) -> bool:
    """校验响应包：长度20 + ver=01 + crc8 匹配。"""
    return len(pkt) == PKT_LEN and pkt[0] == 0x01 and crc8(pkt[:-1]) == pkt[-1]


def build_cmd0(timestamp: int) -> bytes:
    """搜设备信息：0004 + 秒级时间戳小端4B + 13B 0。"""
    return build_packet(0x80, bytes.fromhex("0004") + (timestamp & 0xFFFFFFFF).to_bytes(4, "little"))


def build_cmd1_verify(device_key: str = DEVICE_KEY) -> list[bytes]:
    """握手帧 cmd1Verify，11 片。
    payload = 0199 + 01*32 + passwd(deviceKey ASCII 64B) + bssid(6B) +
              deviceKey(10B) + openId(33B 全0) + latlng(8B) + domain(10B)
    """
    p = bytes.fromhex("0199") + b"\x01" * 32
    p += device_key.encode() + b"\x00" * (64 - len(device_key))
    p += b"\x00" * 6                    # bssid
    p += device_key.encode()            # deviceKey 字段 10B
    p += b"\x00" * 33                   # openId（抓包实证全0，不是 token）
    p += b"\x00" * 8                    # lat/lng
    p += b"\x00" * 10                   # domain（抓包实证 null）
    n = (len(p) + DATA_LEN - 1) // DATA_LEN
    return [build_packet((0x80 | i) if i == n - 1 else i, p[i * DATA_LEN:(i + 1) * DATA_LEN])
            for i in range(n)]


def build_cmd2(dpid: int) -> bytes:
    """读单个 dpid：02 01 <dpid>。设备一次只回一个 dpid，必须逐个请求。"""
    return build_packet(0x80, bytes([0x02, 0x01, dpid]))


def lit_str_hex_to_int(h: str) -> int:
    """APK Conversion.litStrHexToInt：每2字符反转后按16进制解析（小端）。"""
    return int("".join(h[j:j + 2] for j in range(len(h) - 2, -1, -2)), 16) if h else 0


def parse_dp(payload_hex: str) -> dict[int, int]:
    """解析响应 data（去掉 ver/seq/crc）：[cmd][len][dpid][value] 循环。
    返回 {dpid: value}；len=0 结束。
    """
    out: dict[int, int] = {}
    i = 0
    while i + 6 <= len(payload_hex):
        try:
            ln = int(payload_hex[i + 2:i + 4], 16)
            if ln == 0:
                break
            dpid = int(payload_hex[i + 4:i + 6], 16)
            vlen = (ln - 1) * 2
            v = payload_hex[i + 6:i + 6 + vlen]
            if len(v) < vlen:
                break
            out[dpid] = lit_str_hex_to_int(v)
            i += 6 + vlen
        except (ValueError, IndexError):
            break
    return out


def packet_payload(pkt: bytes) -> str:
    """取响应包的 data 区（去掉 ver/seq/crc）转 hex，供 parse_dp 用。"""
    return pkt[2:-1].hex() if len(pkt) >= 4 else ""


@dataclass(frozen=True)
class Status:
    temperature: float | None = None   # °C
    humidity: int | None = None        # %
    battery_raw: int | None = None     # dpid9 原始值；显示档位 = /10
    available: bool = True


def decode_dps(dps: dict[int, int]) -> Status:
    """按 APK UtilsExpKt.getSensorShowText 公式解码。"""
    temp = None
    if 30 in dps:                       # 本机用 dpid30（开尔文偏移）
        temp = round((dps[30] - 2730) / 10, 1)
    elif 8 in dps:                      # 备用 dpid8
        temp = round(dps[8] / 10, 1)
    return Status(
        temperature=temp,
        humidity=dps.get(4),
        battery_raw=dps.get(9),
        available=True,
    )
