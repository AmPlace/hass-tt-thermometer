"""TT 温湿度计 HA 集成（HA First + ESPHome Bluetooth Proxy）。

连接→握手(cmd0+cmd1Verify)→逐个读 dpid→解析。纯本地，无云/无 App/无 local_key。
协议见 tt_protocol.py；真机验证见 dot devices/tt-thermometer/research/。
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta, datetime

from bleak_retry_connector import (
    BleakClientWithServiceCache,
    close_stale_connections,
    establish_connection,
)

from homeassistant.core import HomeAssistant
from homeassistant.const import CONF_ADDRESS
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.components.bluetooth import (
    async_ble_device_from_address,
    async_register_callback,
    BluetoothScanningMode,
    BluetoothChange,
    BluetoothServiceInfoBleak,
)

from .const import (DOMAIN, DEFAULT_INTERVAL, ADV_TIMEOUT_S, MIN_REFRESH_GAP_S,
                    NOTIFY_TIMEOUT_S, CONNECT_ATTEMPTS, CONNECT_TIMEOUT_S,
                    CONF_INTERVAL, DPID_TEMP, DPID_TEMP_ALT, DPID_HUMIDITY, DPID_BATTERY,
                    entity_unique_id)
from .tt_protocol import (
    WRITE_UUID, NOTIFY_UUID, build_cmd0, build_cmd1_verify, build_cmd2,
    verify_packet, packet_payload, parse_dp, decode_dps, Status, DEVICE_KEY,
)

_LOGGER = logging.getLogger(__name__)
DPIDS = (DPID_HUMIDITY, DPID_TEMP, DPID_TEMP_ALT, DPID_BATTERY)


class TTCoordinator(DataUpdateCoordinator[Status]):
    """定时+事件驱动查询温湿度。"""

    def __init__(self, hass: HomeAssistant, entry, address: str, interval: int):
        super().__init__(hass, _LOGGER, name=DOMAIN,
                         update_interval=timedelta(seconds=interval),
                         config_entry=entry)
        self.address = address
        self.status = Status()
        self._ble_lock = asyncio.Lock()
        self._last_seen: datetime | None = None
        self._last_refresh_req: datetime | None = None

    def _find_device(self):
        addr = self.address
        variants = list(dict.fromkeys([addr.upper(), addr, addr.lower()]))
        for a in variants:
            if dev := async_ble_device_from_address(self.hass, a, connectable=True):
                return dev
        for a in variants:
            if async_ble_device_from_address(self.hass, a, connectable=False):
                _LOGGER.warning(
                    "TT %s 仅以非 connectable 形式可见：确认 ESPHome bluetooth_proxy 已开 active 连接", a)
                break
        return None

    @property
    def is_online(self) -> bool:
        return self._last_seen is not None and \
            (datetime.now() - self._last_seen).total_seconds() <= ADV_TIMEOUT_S

    @property
    def device_identifiers(self) -> set[tuple[str, str]]:
        """稳定设备标识：用 config entry id，随机 MAC 轮换也不产生孤儿设备。"""
        return {(DOMAIN, self.config_entry.entry_id)}

    def on_advertisement(self, info: BluetoothServiceInfoBleak, change: BluetoothChange):
        # BLE 随机地址：TT 广播名固定 "TT"，用广播地址更新（比 config 更可信）
        if (getattr(info, "name", None) or "") == "TT" and info.address:
            if info.address.upper() != self.address.upper():
                _LOGGER.info("TT 广播地址变化 %s -> %s", self.address, info.address.upper())
                self.address = info.address.upper()
        was_offline = not self.is_online
        self._last_seen = datetime.now()
        if not was_offline:
            return
        now = datetime.now()
        if (self._last_refresh_req is not None and
                (now - self._last_refresh_req).total_seconds() < MIN_REFRESH_GAP_S):
            return
        self._last_refresh_req = now
        self.hass.async_create_task(self.async_request_refresh())

    async def _async_update_data(self) -> Status:
        from bleak import BleakError
        dev = self._find_device()
        if dev is None:
            raise UpdateFailed(
                "TT 不可达（被手机 App 占用或超出 Proxy 范围）" if self.is_online
                else f"蓝牙设备未发现: {self.address}")
        self._last_seen = datetime.now()
        try:
            await close_stale_connections(dev)
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug("清理陈旧连接失败（忽略）: %s", e)
        try:
            return await self._read_once(dev)
        except BleakError as e:
            raise UpdateFailed(f"TT BLE 通信失败: {e}") from e

    async def _read_once(self, dev) -> Status:
        from bleak import BleakError
        rssi = getattr(dev, "rssi", None)
        _LOGGER.debug("TT 开始读取 rssi=%s", rssi)
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                async with self._ble_lock:
                    client = await establish_connection(
                        BleakClientWithServiceCache, dev, self.address,
                        max_attempts=CONNECT_ATTEMPTS, timeout=CONNECT_TIMEOUT_S,
                        use_services_cache=False,
                    )
                    try:
                        ch_n = client.services.get_characteristic(NOTIFY_UUID)
                        ch_w = client.services.get_characteristic(WRITE_UUID)
                        _LOGGER.debug(
                            "TT GATT表: notify handle=%s props=%s, write handle=%s props=%s",
                            getattr(ch_n, "handle", None), getattr(ch_n, "properties", None),
                            getattr(ch_w, "handle", None), getattr(ch_w, "properties", None),
                        )
                    except Exception as e:  # noqa: BLE001
                        _LOGGER.debug("TT 读GATT表失败: %s", e)
                    try:
                        collected: dict[int, int] = {}
                        frames: list[bytes] = []
                        resp_event = asyncio.Event()

                        def on_notify(_sender, data):
                            raw = bytes(data)
                            if not verify_packet(raw):
                                return
                            frames.append(raw)
                            collected.update(parse_dp(packet_payload(raw)))
                            resp_event.set()

                        await client.start_notify(NOTIFY_UUID, on_notify)
                        # 给 proxy 一点时间让 CCCD 订阅生效再写（直连 Mac 不需要，经 ESPHome 要）
                        await asyncio.sleep(1.0)

                        # 握手 cmd0（可选：设备信息查询，无应答也继续 cmd1Verify）
                        await self._send_wait(client, build_cmd0(int(time.time())), resp_event, "cmd0")
                        # 握手 cmd1Verify（多片连发；设备只在收齐整条消息后才回 cmd==0x01，
                        # 中间片不会单独应答，所以只发不等待，最后片才等）
                        cmd1_pkgs = build_cmd1_verify(DEVICE_KEY)
                        for p in cmd1_pkgs[:-1]:
                            if not await self._send_pkt(client, p, "cmd1片"):
                                raise BleakError("cmd1 发送失败")
                        if not await self._send_wait(client, cmd1_pkgs[-1], resp_event, "cmd1"):
                            raise BleakError("cmd1 无应答")
                        ack1 = any(f[2] == 0x01 for f in frames)
                        _LOGGER.debug("TT cmd1 应答: %s", "收到" if ack1 else "未收到")
                        if not ack1:
                            raise BleakError("cmd1 无应答")

                        # 逐个 dpid 读（设备一次只回一个）
                        all_dps: dict[int, int] = {}
                        for dpid in DPIDS:
                            collected.clear()
                            await self._send_wait(client, build_cmd2(dpid), resp_event, f"cmd2-{dpid}")
                            all_dps.update(collected)

                        try:
                            await client.stop_notify(NOTIFY_UUID)
                        except BleakError:
                            pass
                        st = decode_dps(all_dps)
                        if st.temperature is not None or st.humidity is not None:
                            self.status = st
                            _LOGGER.info("TT 读取成功(第%d遍): %s (raw dps=%s) coord=%s listeners=%s", attempt + 1, st, all_dps, id(self), len(getattr(self, "_listeners", {}) or {}))
                            return st
                        _LOGGER.debug("TT 第%d遍握手通了但没数据，原始帧=%s", attempt + 1, [f.hex() for f in frames])
                    finally:
                        try:
                            if client.is_connected:
                                await client.disconnect()
                        except BleakError:  # noqa: BLE001
                            pass
            except BleakError as e:
                last_exc = e
                _LOGGER.debug("TT 第%d遍失败: %s", attempt + 1, e)
            await asyncio.sleep(1.5)
        if last_exc is not None:
            raise last_exc
        raise UpdateFailed("TT 握手无响应（可能被手机 App 占用或超出 Proxy 范围）")

    async def _send_pkt(self, client, pkt: bytes, name: str) -> bool:
        """只管写成功（带 3 次重试），不等应答。用于多片消息的中间片。"""
        from bleak import BleakError
        for i in range(3):
            try:
                await client.write_gatt_char(WRITE_UUID, pkt, response=False)
                return True
            except BleakError as e:
                _LOGGER.debug("TT %s 写入失败(第%d次): %s", name, i + 1, e)
                if i == 2:
                    return False
                await asyncio.sleep(0.3)
        return False

    async def _send_wait(self, client, pkt: bytes, event: asyncio.Event, name: str) -> bool:
        """写命令并等待任意响应（event 由 on_notify 置位非盲 sleep）。"""
        event.clear()
        if not await self._send_pkt(client, pkt, name):
            return False
        try:
            await asyncio.wait_for(event.wait(), NOTIFY_TIMEOUT_S)
            return True
        except asyncio.TimeoutError:
            _LOGGER.debug("TT %s 应答超时（继续）", name)
            return False

async def async_setup_entry(hass: HomeAssistant, entry) -> bool:
    address = entry.data[CONF_ADDRESS]
    interval = entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL)
    coord = TTCoordinator(hass, entry, address, interval)

    # 广播回调：按广播名 TT 匹配（官方 BluetoothCallbackMatcher 的
    # local_name 键，fnmatch 语义；TT 用随机地址，不能按地址匹配）。
    # PASSIVE 即可收到广播；设备标识用 config entry id，保证随机地址
    # 轮换时 HA 设备注册表不产生孤儿设备。
    cancel = async_register_callback(
        hass, coord.on_advertisement,
        {"local_name": "TT"},
        BluetoothScanningMode.PASSIVE,
    )
    entry.async_on_unload(cancel)

    # 首次刷新失败不阻断实体创建：否则 HA 反复重试 setup、每次新建 coordinator，
    # 实体绑定的对象和成功读数的对象不是同一个 -> 日志有数据但实体永远 unknown。
    await coord.async_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coord
    await hass.config_entries.async_forward_entry_setups(
        entry, ["sensor", "binary_sensor", "button"])
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(
        entry, ["sensor", "binary_sensor", "button"])
    if ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return ok
