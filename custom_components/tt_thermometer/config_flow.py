"""Config flow + Options flow：自动发现 TT 设备供选择，扫不到才手填地址。"""
from __future__ import annotations

import re

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.components.bluetooth import async_discovered_service_info
from homeassistant.const import CONF_ADDRESS
from homeassistant.data_entry_flow import FlowResult

from .const import (DOMAIN, DEFAULT_NAME, MAC_ADDRESS, DEFAULT_INTERVAL,
                    CONF_INTERVAL, CONF_MANUAL)
from .tt_protocol import DEVICE_HINT_NAME

_MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def _validate_address(value: str) -> str:
    v = value.strip()
    if not _MAC_RE.match(v):
        raise vol.Invalid("MAC 地址格式应为 XX:XX:XX:XX:XX:XX")
    return v.upper()


def _discover_tt(hass) -> dict[str, str]:
    """扫描 HA 蓝牙已发现设备，挑出名字含 TT 的，返回 {address: label}。"""
    found: dict[str, str] = {}
    for info in async_discovered_service_info(hass):
        name = (info.name or "").strip()
        if DEVICE_HINT_NAME.lower() in name.lower() and info.address:
            found.setdefault(info.address.upper(), f"{name}  ({info.address})")
    return found


class TTFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self):
        self._discovered: dict[str, str] = {}

    async def async_step_user(self, user_input=None) -> FlowResult:
        # 每次进入都重新扫一遍 nearby 广播
        self._discovered = _discover_tt(self.hass)

        if self._discovered:
            # 扫到 TT → 下拉选择；也给"手动输入"入口（随机地址变化时用）
            schema = vol.Schema({
                vol.Required(CONF_ADDRESS): vol.In({
                    **self._discovered,
                    "__manual__": "手动输入地址…",
                }),
            })
            if user_input is not None:
                choice = user_input[CONF_ADDRESS]
                if choice == "__manual__":
                    return await self.async_step_manual()
                return await self._create(choice)
            return self.async_show_form(step_id="user", data_schema=schema)

        # 没扫到 → 直接手填
        return await self.async_step_manual(user_input)

    async def async_step_manual(self, user_input=None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                addr = _validate_address(user_input[CONF_ADDRESS])
            except vol.Invalid:
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                return await self._create(addr)
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema({
                vol.Required(CONF_ADDRESS, default=MAC_ADDRESS): str,
            }),
            errors=errors,
        )

    async def _create(self, addr: str) -> FlowResult:
        addr = addr.upper()
        await self.async_set_unique_id(addr)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=DEFAULT_NAME, data={CONF_ADDRESS: addr})

    @staticmethod
    def async_get_options_flow(config_entry):
        return TTOptionsFlow()


class TTOptionsFlow(config_entries.OptionsFlow):
    """UI 调整轮询间隔。"""

    async def async_step_init(self, user_input=None) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="TT 选项", data=user_input)
        cur = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_INTERVAL, default=cur.get(CONF_INTERVAL, DEFAULT_INTERVAL)): vol.All(
                    vol.Coerce(int), vol.Range(min=10, max=3600)),
            }),
        )
