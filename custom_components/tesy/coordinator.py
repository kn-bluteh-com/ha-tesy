"""Polls one heater."""
from __future__ import annotations

from datetime import timedelta
import logging
import time

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import TesyClient, TesyError
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


class TesyCoordinator(DataUpdateCoordinator):
    def __init__(self, hass: HomeAssistant, client: TesyClient, name: str) -> None:
        super().__init__(hass, _LOGGER, name=f"{DOMAIN} {name}",
                         update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL))
        self.client = client
        # Room temperature and heating flag: only the TESY cloud knows them. None means N/A.
        self._room: float | None = None
        self._heating: bool | None = None
        self._room_at = 0.0

    async def _async_update_data(self):
        try:
            return await self.client.status()
        except TesyError as err:
            raise UpdateFailed(str(err)) from err

    def set_cloud_reading(self, temperature: float, heating: bool | None) -> None:
        self._room, self._heating, self._room_at = temperature, heating, time.monotonic()
        self.async_update_listeners()

    def clear_cloud(self) -> None:
        self._room = self._heating = None
        self.async_update_listeners()

    @property
    def _fresh(self) -> bool:
        return self._room is not None and time.monotonic() - self._room_at < 15 * 60

    @property
    def room_temperature(self) -> float | None:
        return self._room if self._fresh else None

    @property
    def heating(self) -> bool | None:
        return self._heating if self._fresh else None
