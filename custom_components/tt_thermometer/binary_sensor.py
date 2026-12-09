"""TT 温湿度计在线状态。"""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, DEFAULT_NAME, entity_unique_id
from . import TTCoordinator


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback):
    async_add_entities([TTOnline(hass.data[DOMAIN][entry.entry_id])])


class TTOnline(BinarySensorEntity, CoordinatorEntity[TTCoordinator]):
    _attr_has_entity_name = True
    _attr_name = "Online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coord):
        super().__init__(coord)
        self._attr_unique_id = entity_unique_id(coord.address, "online")

    @property
    def is_on(self) -> bool:
        return self.coordinator.is_online

    @property
    def device_info(self):
        return {
            "identifiers": self.coordinator.device_identifiers,
            "name": DEFAULT_NAME,
            "manufacturer": "CozyLife",
            "model": "TT (bQ2cGF)",
        }
