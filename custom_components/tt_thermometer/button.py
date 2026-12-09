"""TT 温湿度计手动刷新按钮。"""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, DEFAULT_NAME, entity_unique_id


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback):
    async_add_entities([TTRefreshButton(hass.data[DOMAIN][entry.entry_id])])


class TTRefreshButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Refresh Now"

    def __init__(self, coord):
        self._coord = coord
        self._attr_unique_id = entity_unique_id(coord.address, "refresh")

    async def async_press(self) -> None:
        await self._coord.async_request_refresh()

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._coord.address)},
            "name": DEFAULT_NAME,
            "manufacturer": "CozyLife",
            "model": "TT (bQ2cGF)",
        }
