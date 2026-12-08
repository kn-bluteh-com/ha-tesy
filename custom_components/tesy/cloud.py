"""Optional TESY cloud: signs in like the official app and listens to the heaters' MQTT topics,
where each heater publishes its own room temperature (currentTemp)."""
from __future__ import annotations

import asyncio
import json
import logging
import ssl
import time
import uuid
from collections.abc import Callable
from typing import Any

import aiohttp
import paho.mqtt.client as mqtt

_LOGGER = logging.getLogger(__name__)
REST = "https://ad.mytesy.com/rest"
TIMEOUT = aiohttp.ClientTimeout(total=15)
POLL_SECONDS = 60


class CloudAuthError(Exception):
    """Wrong e-mail or password."""


class CloudError(Exception):
    """Cloud unreachable or answered unexpectedly."""


def normalize(mac: str | None) -> str:
    return "".join(c for c in (mac or "") if c in "0123456789abcdefABCDEF").lower()


def find(node: Any, key: str) -> Any:
    """First value of `key` anywhere in nested dictionaries."""
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for child in node.values():
            found = find(child, key)
            if found is not None:
                return found
    return None


async def login(session: aiohttp.ClientSession, email: str, password: str) -> dict[str, str]:
    """Returns the credentials the app itself stores (the typed password is never kept)."""
    try:
        async with session.post(f"{REST}/app-user-login", timeout=TIMEOUT,
                                json={"email": email, "password": password, "lang": "en"}) as r:
            data = await r.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
        raise CloudError(str(err)) from err
    if not isinstance(data, dict):
        raise CloudError("Unexpected response")
    if data.get("errors"):
        raise CloudAuthError(str(data["errors"]))
    if not data.get("userID") or not data.get("password"):
        raise CloudError("Unexpected response")
    return {"user_id": str(data["userID"]), "email": str(data.get("email") or email),
            "token": str(data["password"])}


async def _get(session: aiohttp.ClientSession, path: str, creds: dict[str, str]) -> Any:
    params = {"userID": creds["user_id"], "userEmail": creds["email"], "userPass": creds["token"], "lang": "en"}
    try:
        async with session.get(REST + path, params=params, timeout=TIMEOUT) as r:
            return await r.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
        raise CloudError(str(err)) from err


async def fetch_devices(session: aiohttp.ClientSession, creds: dict[str, str]) -> dict[str, dict[str, str]]:
    """normalized mac -> {mac, model, token, name}."""
    data = await _get(session, "/get-my-devices", creds)
    if not isinstance(data, dict):
        raise CloudAuthError("No device list")
    out = {}
    for mac, info in data.items():
        if isinstance(info, dict):
            out[normalize(mac)] = {"mac": mac, "model": str(info.get("model") or ""),
                                   "token": str(info.get("token") or ""),
                                   "name": str(info.get("deviceName") or info.get("name") or mac)}
    return out


class TesyCloud:
    """One MQTT-over-WebSocket connection for the whole account."""

    def __init__(self, hass, session: aiohttp.ClientSession, creds: dict[str, str],
                 on_reading: Callable[[str, float, bool | None], None]) -> None:
        self.hass, self._session, self._creds, self._on_reading = hass, session, creds, on_reading
        self.devices: dict[str, dict[str, str]] = {}
        self._client: mqtt.Client | None = None
        self._poll: asyncio.Task | None = None

    async def start(self) -> None:
        settings = await _get(self._session, "/get-app-settings", self._creds)
        host, port = settings.get("MQTT_PROD_URL"), settings.get("MQTT_PORT")
        if not host or not port:
            raise CloudError("The server returned no broker address")
        self.devices = await fetch_devices(self._session, self._creds)
        await self.hass.async_add_executor_job(
            self._connect, str(host), int(port), str(settings.get("MQTT_USERNAME") or ""),
            str(settings.get("MQTT_PASS") or ""))
        self._poll = self.hass.async_create_background_task(self._poll_loop(), "tesy cloud poll")

    def _connect(self, host: str, port: int, user: str, password: str) -> None:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id="tesyha_" + uuid.uuid4().hex[:8], transport="websockets")
        client.ws_set_options(path="/mqtt")
        client.tls_set_context(ssl.create_default_context())
        client.username_pw_set(user, password)
        client.reconnect_delay_set(5, 120)
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.connect_async(host, port, keepalive=60)
        client.loop_start()
        self._client = client

    def _on_connect(self, client, _userdata, _flags, reason_code, _props) -> None:
        if getattr(reason_code, "is_failure", False):
            _LOGGER.warning("TESY cloud refused the connection: %s", reason_code)
            return
        for d in self.devices.values():
            client.subscribe([(f"v1/{d['mac']}/response/#", 0), (f"v1/{d['mac']}/getStatusResponse", 0)])
        self._request_status()

    def _request_status(self) -> None:
        if self._client is None:
            return
        for d in self.devices.values():
            self._client.publish(f"v1/{d['mac']}/request/{d['model']}/{d['token']}/getStatus",
                                 json.dumps({"app_id": "tesyha"}))

    def _on_message(self, _client, _userdata, msg) -> None:
        try:
            mac = normalize(msg.topic.split("/")[1])
            data = json.loads(msg.payload.decode("utf-8", "ignore"))
        except (IndexError, ValueError):
            return
        temp = find(data, "currentTemp")
        if not isinstance(temp, (int, float)) or isinstance(temp, bool):
            return
        heating = find(data, "heating")
        if heating is not None and not isinstance(heating, bool):
            heating = str(heating).lower() in ("1", "true", "on", "yes")
        self.hass.loop.call_soon_threadsafe(self._on_reading, mac, float(temp), heating)

    async def _poll_loop(self) -> None:
        while True:
            await asyncio.sleep(POLL_SECONDS)
            await self.hass.async_add_executor_job(self._request_status)

    async def stop(self) -> None:
        if self._poll:
            self._poll.cancel()
        if self._client:
            client, self._client = self._client, None
            await self.hass.async_add_executor_job(lambda: (client.loop_stop(), client.disconnect()))
