"""Config flow: Bluetooth discovery, automatic pairing, reauth/reconfigure.

The pairing token is generated here (or entered by the user in the
user/reauth/reconfigure steps) and stored only in the config entry data.
It is never logged and never put in the entry title.
"""

from __future__ import annotations

import logging
import re
import secrets
from typing import Any

import voluptuous as vol
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.helpers import selector

from .const import (
    CONF_ADDRESS,
    CONF_ODOMETER_OFFSET_KM,
    CONF_TOKEN,
    DOMAIN,
    SERVICE_UUID,
)
from .distance import MAX_TOTAL_KM, clean_offset

MAC_PATTERN = re.compile(r"([0-9A-F]{2}:){5}[0-9A-F]{2}")
TOKEN_PATTERN = re.compile(r"[0-9]{15}")

_LOGGER = logging.getLogger(__name__)


def _token() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(15))


def normalize_address(raw: Any) -> str | None:
    """Normalize a user-entered MAC address, or return None if invalid.

    Accepts colon/dash separated and bare 12-hex-digit forms, any case.
    """
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().upper().replace("-", ":").replace(" ", "")
    if re.fullmatch(r"[0-9A-F]{4}(\.[0-9A-F]{4}){2}", cleaned):
        cleaned = cleaned.replace(".", "")
        cleaned = ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    if re.fullmatch(r"[0-9A-F]{12}", cleaned):
        cleaned = ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    return cleaned if MAC_PATTERN.fullmatch(cleaned) else None


def _is_klever(info: Any) -> bool:
    """Discovery match: UART service UUID or Klever_* local name.

    The manifest discovers on both; the manual step must list both too,
    because the bike does not always advertise the service UUID.
    """
    raw_uuids = getattr(info, "service_uuids", None)
    uuids = (
        [str(u).lower() for u in raw_uuids]
        if isinstance(raw_uuids, (list, tuple, set))
        else []
    )
    name = getattr(info, "name", "")
    return SERVICE_UUID in uuids or (
        isinstance(name, str) and name.startswith("Klever_")
    )


def _token_selector() -> selector.TextSelector:
    # Password field: the token must not sit readable in screenshots.
    return selector.TextSelector(
        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
    )


def valid_token(raw: Any) -> str | None:
    """Return the stripped token if it is exactly 15 digits, else None."""
    if not isinstance(raw, str):
        return None
    # Accept grouped copy-paste forms ("12345 67890 12345", dashes).
    # [0-9] only: \d would also match non-ASCII digits, which the
    # protocol layer then cannot encode as ASCII.
    token = raw.strip().replace(" ", "").replace("-", "")
    return token if TOKEN_PATTERN.fullmatch(token) else None


class KleverConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 2

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KleverOptionsFlow()

    def __init__(self) -> None:
        super().__init__()
        self._address: str | None = None
        self._name = "Klever e-bike"

    # -- discovery / initial setup -------------------------------------

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        address = getattr(discovery_info, "address", "")
        self._address = address.upper() if isinstance(address, str) else ""
        name = getattr(discovery_info, "name", "")
        self._name = name if isinstance(name, str) and name else "Klever e-bike"
        await self.async_set_unique_id(self._address)
        self._abort_if_unique_id_configured()
        # Generic: the advertised name embeds the serial number and the
        # discovery notification is shown outside the config flow.
        self.context["title_placeholders"] = {"name": "Klever e-bike"}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            if not self._address:
                return self.async_abort(reason="unknown")
            return self.async_create_entry(
                # Generic title: the advertised name embeds the serial.
                title="Klever e-bike",
                data={CONF_ADDRESS: self._address, CONF_TOKEN: _token()},
            )
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={
                "name": self._name,
                "address": self._address or "",
            },
        )

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        discovered: dict[str, str] = {}
        for info in bluetooth.async_discovered_service_info(
            self.hass, connectable=True
        ):
            if _is_klever(info):
                discovered[info.address.upper()] = info.name or "Klever e-bike"
        if user_input is not None:
            address = normalize_address(user_input.get(CONF_ADDRESS))
            token_input = user_input.get(CONF_TOKEN) or ""
            token_given = not (isinstance(token_input, str) and not token_input.strip())
            if address is None:
                errors["base"] = "invalid_address"
            elif token_given and valid_token(token_input) is None:
                errors["base"] = "invalid_token"
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    # No MAC address in the title: titles end up in
                    # diagnostics, notifications and screenshots.
                    title="Klever e-bike",
                    data={
                        CONF_ADDRESS: address,
                        CONF_TOKEN: valid_token(token_input) or _token(),
                    },
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_ADDRESS): vol.In(discovered) if discovered else str,
                vol.Optional(CONF_TOKEN): _token_selector(),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    # -- reauth (bike rejected the token with E0) / reconfigure ---------

    def _flow_entry(self, step_id: str) -> ConfigEntry | None:
        """The entry this reauth/reconfigure flow belongs to, if any."""
        getter_name = (
            "_get_reauth_entry"
            if step_id == "reauth_confirm"
            else "_get_reconfigure_entry"
        )
        getter = getattr(self, getter_name, None)
        if getter is not None:
            try:
                return getter()
            except Exception as err:
                # Older HA without the getter working as expected:
                # fall through to the context entry_id lookup.
                _LOGGER.debug(
                    "Config flow entry getter failed (%s)", type(err).__name__
                )
        entry_id = self.context.get("entry_id")
        if entry_id:
            return self.hass.config_entries.async_get_entry(entry_id)
        return None

    async def async_step_reauth(self, _entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None) -> ConfigFlowResult:
        return await self._async_token_step("reauth_confirm", user_input)

    async def async_step_reconfigure(self, user_input=None) -> ConfigFlowResult:
        return await self._async_token_step("reconfigure", user_input)

    async def _async_token_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        entry = self._flow_entry(step_id)
        if entry is None:
            return self.async_abort(reason="unknown")
        errors: dict[str, str] = {}
        if user_input is not None:
            token_input = user_input.get(CONF_TOKEN) or ""
            token_given = not (isinstance(token_input, str) and not token_input.strip())
            if token_given and valid_token(token_input) is None:
                errors["base"] = "invalid_token"
            else:
                # Empty = generate a fresh token; the bike must be in
                # pairing mode (Connect on the display) so it accepts it
                # on the next connection attempt after the reload.
                if entry.unique_id:
                    await self.async_set_unique_id(entry.unique_id)
                    self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_TOKEN: valid_token(token_input) or _token()},
                )
        schema = vol.Schema({vol.Optional(CONF_TOKEN): _token_selector()})
        return self.async_show_form(step_id=step_id, data_schema=schema, errors=errors)


class KleverOptionsFlow(OptionsFlow):
    """Options: odometer offset (start value) for the distance sensor."""

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_ODOMETER_OFFSET_KM: clean_offset(
                        user_input.get(CONF_ODOMETER_OFFSET_KM, 0)
                    )
                },
            )
        current = clean_offset(
            self.config_entry.options.get(CONF_ODOMETER_OFFSET_KM, 0)
        )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ODOMETER_OFFSET_KM, default=current
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=MAX_TOTAL_KM,
                        step=0.1,
                        unit_of_measurement="km",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
