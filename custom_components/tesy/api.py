"""Local HTTP client for TESY convectors (POST JSON, no authentication)."""
from __future__ import annotations

import asyncio
import ipaddress
from typing import Any

import aiohttp

TIMEOUT = aiohttp.ClientTimeout(total=5)


class TesyError(Exception):
    """The heater did not answer as expected."""


class TesyClient:
    def __init__(self, session: aiohttp.ClientSession, host: str) -> None:
        self._session = session
        self.host = host

    async def _post(self, command: str, body: dict[str, Any]) -> dict[str, Any]:
        last: Exception | None = None
        for attempt in range(3):  # the heater drops some requests
            try:
                async with self._session.post(
                    f"http://{self.host}/{command}",
                    json=body,
                    headers={"Connection": "close"},
                    timeout=TIMEOUT,
                ) as response:
                    data = await response.json(content_type=None)
                if (
                    not isinstance(data, dict)
                    or data.get("code") != 200
                    or data.get("command") != command
                ):
                    raise TesyError(f"Unexpected response for {command}")
                return data.get("payload") or {}
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TesyError) as err:
                last = err
                await asyncio.sleep(0.4)
        raise TesyError(str(last))

    async def status(self) -> dict[str, Any]:
        """Return power, target temperature and mode; raises TesyError if incomplete."""
        payload = await self._post("getStatus", {})
        power = ((payload.get("onOff") or {}).get("payload") or {}).get("status")
        target = ((payload.get("setTemp") or {}).get("payload") or {}).get("temp")
        mode = ((payload.get("setMode") or {}).get("payload") or {}).get("name")
        if power not in ("on", "off") or not isinstance(target, (int, float)):
            raise TesyError("Incomplete status")
        return {"on": power == "on", "target": float(target), "mode": mode, "raw": payload}

    async def set_power(self, on: bool) -> None:
        await self._post("onOff", {"status": "on" if on else "off"})

    async def set_target(self, temperature: int) -> None:
        await self._post("setTemp", {"temp": int(temperature)})


async def is_tesy(session: aiohttp.ClientSession, host: str) -> bool:
    """TESY heaters answer GET / with 'TESY ROOT' on the first line."""
    try:
        async with session.get(
            f"http://{host}/", timeout=aiohttp.ClientTimeout(total=1.2),
            headers={"Connection": "close"},
        ) as response:
            text = await response.text(errors="ignore")
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return False
    return text.split("\n", 1)[0].strip().upper() == "TESY ROOT"


async def scan(session: aiohttp.ClientSession, networks: list[ipaddress.IPv4Interface]) -> list[str]:
    """Probe every address of the given private /24-or-smaller networks."""
    gate = asyncio.Semaphore(40)
    hosts: list[str] = []
    for iface in networks:
        net = ipaddress.ip_network(iface.network if iface.network.prefixlen >= 24 else
                                   ipaddress.ip_network(f"{iface.ip}/24", strict=False))
        hosts += [str(h) for h in net.hosts() if str(h) != str(iface.ip)]

    async def probe(host: str) -> str | None:
        async with gate:
            return host if await is_tesy(session, host) else None

    found = await asyncio.gather(*(probe(h) for h in dict.fromkeys(hosts)))
    return sorted((h for h in found if h), key=lambda h: tuple(int(p) for p in h.split(".")))
