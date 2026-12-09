"""TT 温湿度计传感器实体。数据来自 coordinator GATT 查询。"""
from __future__ import annotations

import asyncio
import logging

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, DEFAULT_NAME, entity_unique_id
from . import TTCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback):
    coord = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        TTTemperature(coord), TTHumidity(coord), TTBattery(coord),
    ])


class _Base(CoordinatorEntity[TTCoordinator]):
    _attr_has_entity_name = True
    _uid_key = "unknown"

    def __init__(self, coord):
        super().__init__(coord)
        self._attr_unique_id = entity_unique_id(coord.address, self._uid_key)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        _LOGGER.warning("TT DIAG sensor %s subscribed, coord=%s listeners>=1",
                        self._uid_key, id(self.coordinator))
        self.hass.async_create_task(self._async_write_initial_state())

    def _handle_coordinator_update(self) -> None:
        _LOGGER.warning("TT DIAG sensor %s update cb, coord=%s data=%s",
                        self._uid_key, id(self.coordinator),
                        getattr(self.coordinator.data, "temperature", "?"))
        super()._handle_coordinator_update()

    async def _async_write_initial_state(self):
        await asyncio.sleep(0)
        self.async_schedule_update_ha_state(force_refresh=True)

    @property
    def available(self) -> bool:
        return self.coordinator.is_online and self.coordinator.data is not None

    @property
    def device_info(self):
        return {
            "identifiers": self.coordinator.device_identifiers,
            "name": DEFAULT_NAME,
            "manufacturer": "CozyLife",
            "model": "TT (bQ2cGF) temperature and humidity sensor",
        }


class TTTemperature(_Base):
    _uid_key = "temperature"
    _attr_name = "Temperature"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1

    @property
    def native_value(self):
        return self.coordinator.data.temperature if self.coordinator.data else None


class TTHumidity(_Base):
    _uid_key = "humidity"
    _attr_name = "Humidity"
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        return self.coordinator.data.humidity if self.coordinator.data else None


class TTBattery(_Base):
    """dpid9 电量档位。纽扣电池电压抖，APK 官方公式 = raw/10，clamp 0-100。"""
    _uid_key = "battery"
    _attr_name = "Battery"
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        d = self.coordinator.data
        if not d or d.battery_raw is None:
            return None
        return max(0, min(100, round(d.battery_raw / 10)))
