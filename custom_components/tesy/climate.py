"""One climate entity per heater."""
from __future__ import annotations

from homeassistant.components.climate import (
    ClimateEntity, ClimateEntityFeature, HVACAction, HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_MAC, DOMAIN, MAX_TEMP, MIN_TEMP


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([TesyClimate(hass.data[DOMAIN][entry.entry_id], entry)])


class TesyClimate(CoordinatorEntity, ClimateEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_min_temp = MIN_TEMP
    _attr_max_temp = MAX_TEMP
    _attr_target_temperature_step = 1
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        ident = entry.data.get(CONF_MAC) or entry.data["host"]
        self._attr_unique_id = ident
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, ident)}, name=entry.title, manufacturer="TESY",
        )

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode.HEAT if self.coordinator.data["on"] else HVACMode.OFF

    @property
    def target_temperature(self) -> float:
        return self.coordinator.data["target"]

    @property
    def current_temperature(self) -> float | None:
        return self.coordinator.room_temperature  # None = N/A without the cloud

    @property
    def hvac_action(self) -> HVACAction | None:
        if not self.coordinator.data["on"]:
            return HVACAction.OFF
        heating = self.coordinator.heating  # known only through the cloud
        if heating is None:
            return None
        return HVACAction.HEATING if heating else HVACAction.IDLE

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self.coordinator.client.set_power(hvac_mode == HVACMode.HEAT)
        await self.coordinator.async_request_refresh()

    async def async_set_temperature(self, **kwargs) -> None:
        if (value := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.coordinator.client.set_target(round(value))
            await self.coordinator.async_request_refresh()
