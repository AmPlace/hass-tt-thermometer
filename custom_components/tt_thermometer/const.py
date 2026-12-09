"""常量。"""
DOMAIN = "tt_thermometer"
DEFAULT_NAME = "TT 温湿度传感器"
DEFAULT_INTERVAL = 300       # 轮询间隔（秒）
ADV_TIMEOUT_S = 120          # 广播超过此秒数未收到 → 判定离线/被手机 app 占用
MIN_REFRESH_GAP_S = 30       # 事件触发刷新最小间隔，防广播风暴
NOTIFY_TIMEOUT_S = 3.0  # 经 ESPHome Proxy 延迟更大       # 单命令等待应答超时
CONNECT_ATTEMPTS = 4
CONNECT_TIMEOUT_S = 20.0
MAC_ADDRESS = "AB:74:B2:46:13:D2"   # 注意：广播用的是随机 UUID 地址，见 config_flow 说明

CONF_INTERVAL = "interval"
CONF_MANUAL = "manual"
DPID_TEMP = 30               # 温度（开尔文偏移）
DPID_TEMP_ALT = 8            # 备用温度
DPID_HUMIDITY = 4
DPID_BATTERY = 9


def entity_unique_id(address: str, key: str) -> str:
    mac = address.upper().replace(":", "")
    return f"tt_{mac}_{key}"
