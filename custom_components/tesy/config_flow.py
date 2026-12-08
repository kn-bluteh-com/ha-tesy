"""Add heaters by network search or by IP address."""
from __future__ import annotations

import asyncio
import ipaddress
from typing import Any

import voluptuous as vol
from getmac import get_mac_address

from homeassistant.components import network
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import TesyClient, TesyError, is_tesy, scan
from .cloud import CloudAuthError, CloudError, login
from .const import CONF_CLOUD, CONF_MAC, DOMAIN


async def _mac(hass, host: str) -> str | None:
    mac = await hass.async_add_executor_job(lambda: get_mac_address(ip=host))
    return mac.replace(":", "").lower() if mac else None


class TesyConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._found: list[str] = []

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["search", "manual", "cloud"])

    async def async_step_cloud(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Optional: TESY account for the room temperature (the password itself is not stored)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(DOMAIN + "_cloud")
            self._abort_if_unique_id_configured()
            try:
                creds = await login(async_get_clientsession(self.hass), user_input["email"].strip(), user_input["password"])
            except CloudAuthError:
                errors["base"] = "invalid_auth"
            except CloudError:
                errors["base"] = "cannot_connect_cloud"
            else:
                return self.async_create_entry(title="TESY cloud", data={CONF_CLOUD: True, "credentials": creds})
        return self.async_show_form(step_id="cloud", errors=errors, data_schema=vol.Schema({
            vol.Required("email"): str, vol.Required("password"): str}))

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                creds = await login(async_get_clientsession(self.hass), user_input["email"].strip(), user_input["password"])
            except CloudAuthError:
                errors["base"] = "invalid_auth"
            except CloudError:
                errors["base"] = "cannot_connect_cloud"
            else:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data_updates={"credentials": creds})
        return self.async_show_form(step_id="reauth_confirm", errors=errors, data_schema=vol.Schema({
            vol.Required("email"): str, vol.Required("password"): str}))

    async def async_step_search(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        session = async_get_clientsession(self.hass)
        nets = []
        for adapter in await network.async_get_adapters(self.hass):
            for ip4 in adapter["ipv4"]:
                iface = ipaddress.IPv4Interface(f"{ip4['address']}/{ip4['network_prefix']}")
                if iface.ip.is_private and not iface.ip.is_loopback:
                    nets.append(iface)
        known = {e.data[CONF_HOST] for e in self._async_current_entries()}
        self._found = [h for h in await scan(session, nets) if h not in known]
        if not self._found:
            return self.async_show_form(step_id="manual", data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
                                        errors={"base": "none_found"})
        return await self.async_step_pick()

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self._create(user_input[CONF_HOST], user_input.get(CONF_NAME))
        return self.async_show_form(step_id="pick", data_schema=vol.Schema({
            vol.Required(CONF_HOST): vol.In(self._found), vol.Optional(CONF_NAME): str}))

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            session = async_get_clientsession(self.hass)
            try:
                ipaddress.IPv4Address(host)
            except ValueError:
                errors["base"] = "bad_address"
            else:
                if not await is_tesy(session, host):
                    errors["base"] = "not_tesy"
                else:
                    return await self._create(host, user_input.get(CONF_NAME))
        return self.async_show_form(step_id="manual", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_HOST): str, vol.Optional(CONF_NAME): str}))

    async def _create(self, host: str, name: str | None) -> ConfigFlowResult:
        mac = await _mac(self.hass, host)
        await self.async_set_unique_id(mac or host)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        try:
            await TesyClient(async_get_clientsession(self.hass), host).status()
        except TesyError:
            return self.async_abort(reason="cannot_connect")
        return self.async_create_entry(
            title=name or f"TESY {host.split('.')[-1]}", data={CONF_HOST: host, CONF_MAC: mac})
