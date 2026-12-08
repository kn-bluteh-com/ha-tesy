"""TESY convector integration: local control, optional cloud room temperature."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import TesyClient
from .cloud import CloudAuthError, CloudError, TesyCloud, normalize
from .const import CONF_CLOUD, CONF_MAC, DOMAIN
from .coordinator import TesyCoordinator

PLATFORMS = [Platform.CLIMATE]


def _store(hass: HomeAssistant) -> dict:
    return hass.data.setdefault(DOMAIN, {"heaters": {}, "cloud": None})


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    store = _store(hass)
    if entry.data.get(CONF_CLOUD):
        return await _setup_cloud(hass, entry, store)

    client = TesyClient(async_get_clientsession(hass), entry.data[CONF_HOST])
    coordinator = TesyCoordinator(hass, client, entry.data.get(CONF_NAME, entry.title))
    await coordinator.async_config_entry_first_refresh()
    store[entry.entry_id] = coordinator
    store["heaters"][normalize(entry.data.get(CONF_MAC))] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _setup_cloud(hass: HomeAssistant, entry: ConfigEntry, store: dict) -> bool:
    @callback
    def on_reading(mac: str, temperature: float, heating: bool | None) -> None:
        coordinator = store["heaters"].get(mac)
        if coordinator is not None:
            coordinator.set_cloud_reading(temperature, heating)

    cloud = TesyCloud(hass, async_get_clientsession(hass), entry.data["credentials"], on_reading)
    try:
        await cloud.start()
    except CloudAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except CloudError as err:
        raise ConfigEntryNotReady(str(err)) from err
    store["cloud"] = cloud
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    store = _store(hass)
    if entry.data.get(CONF_CLOUD):
        cloud, store["cloud"] = store["cloud"], None
        if cloud:
            await cloud.stop()
        for coordinator in store["heaters"].values():
            coordinator.clear_cloud()
        return True
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        store["heaters"].pop(normalize(entry.data.get(CONF_MAC)), None)
        store.pop(entry.entry_id, None)
        return True
    return False
