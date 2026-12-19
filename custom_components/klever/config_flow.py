# Versie: 0.2.0
"""Config flow: Bluetooth discovery + automatic pairing token generation."""
from __future__ import annotations
import re, secrets
from typing import Any
import voluptuous as vol
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from .const import CONF_ADDRESS, CONF_TOKEN, DOMAIN, SERVICE_UUID
MAC_PATTERN = re.compile(r"([0-9A-F]{2}:){5}[0-9A-F]{2}")
def _token() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(15))
class KleverConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 2
    _address = None
    _name = "Klever e-bike"
    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        self._address = discovery_info.address.upper()
        self._name = discovery_info.name or "Klever e-bike"
        await self.async_set_unique_id(self._address)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()
    async def async_step_confirm(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title=self._name, data={CONF_ADDRESS: self._address, CONF_TOKEN: _token()})
        return self.async_show_form(step_id="confirm", description_placeholders={"name": self._name, "address": self._address or ""})
    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        errors = {}
        discovered = {}
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            if SERVICE_UUID in [u.lower() for u in info.service_uuids]:
                discovered[info.address.upper()] = info.name or info.address
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper()
            if not MAC_PATTERN.fullmatch(address):
                errors["base"] = "invalid_address"
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                token = (user_input.get(CONF_TOKEN) or "").strip() or _token()
                return self.async_create_entry(title=f"Klever {address}", data={CONF_ADDRESS: address, CONF_TOKEN: token})
        schema = vol.Schema({vol.Required(CONF_ADDRESS): vol.In(discovered) if discovered else str, vol.Optional(CONF_TOKEN): str})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
