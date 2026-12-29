"""Configuration flows: discovery, manual setup, re-pairing, options.

The pairing token is generated here (or typed by the user in the
manual / reauth / reconfigure steps) and stored only in the config
entry data.  It is never logged and never put in the entry title;
the advertised bike name embeds the serial number, so titles stay
generic everywhere a title might be shown or screenshotted.
"""

from __future__ import annotations

import logging
import re
import secrets
from dataclasses import dataclass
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

_LOGGER = logging.getLogger(__name__)

_GENERIC_TITLE = "Klever e-bike"
_ADDRESS_SHAPE = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")
_TOKEN_SHAPE = re.compile(r"[0-9]{15}")
_DOTTED_ADDRESS = re.compile(r"[0-9A-F]{4}(?:\.[0-9A-F]{4}){2}")
_BARE_ADDRESS = re.compile(r"[0-9A-F]{12}")


def _fresh_token() -> str:
    """Generate a new 15-digit pairing token."""
    return "".join(secrets.choice("0123456789") for _ in range(15))


def _colon_pairs(hex_digits: str) -> str:
    return ":".join(hex_digits[index : index + 2] for index in range(0, 12, 2))


def normalize_address(raw: Any) -> str | None:
    """Normalise a user-entered Bluetooth address, or return None.

    Colon, dash, dotted and bare twelve-hex-digit spellings are all
    accepted, in any case; anything else is rejected rather than
    guessed at.
    """
    if not isinstance(raw, str):
        return None
    candidate = raw.strip().upper().replace("-", ":").replace(" ", "")
    if _DOTTED_ADDRESS.fullmatch(candidate):
        candidate = _colon_pairs(candidate.replace(".", ""))
    elif _BARE_ADDRESS.fullmatch(candidate):
        candidate = _colon_pairs(candidate)
    return candidate if _ADDRESS_SHAPE.fullmatch(candidate) else None


def valid_token(raw: Any) -> str | None:
    """Return the token if it is exactly fifteen digits, else None.

    Grouped copy-paste spellings ("12345 67890 12345", dashes) are
    accepted.  The digit class is spelled ``[0-9]`` on purpose:
    ``\\d`` would also match non-ASCII digits, which the protocol
    layer cannot encode.
    """
    if not isinstance(raw, str):
        return None
    compact = raw.strip().replace(" ", "").replace("-", "")
    return compact if _TOKEN_SHAPE.fullmatch(compact) else None


def _is_klever(info: Any) -> bool:
    """Discovery match: UART service UUID or ``Klever_*`` local name.

    The manifest discovers on both, and the manual step must list
    both too, because the bike does not always advertise the
    service UUID.
    """
    advertised = getattr(info, "service_uuids", None)
    uuids = (
        {str(uuid).lower() for uuid in advertised}
        if isinstance(advertised, (list, tuple, set))
        else set()
    )
    name = getattr(info, "name", "")
    return SERVICE_UUID in uuids or (
        isinstance(name, str) and name.startswith("Klever_")
    )


def _token_selector() -> selector.TextSelector:
    """Password-style field: tokens should not sit readable on screen."""
    return selector.TextSelector(
        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
    )


@dataclass
class _DiscoveredBike:
    """What discovery told us, before the user confirms anything."""

    address: str = ""
    advertised_name: str = _GENERIC_TITLE


@dataclass
class _TokenSubmission:
    """Parsed result of a form carrying an optional token field."""

    token: str | None  # validated token, or None for "generate one"
    error: str | None  # translation key when the input was invalid

    @classmethod
    def parse(cls, user_input: dict[str, Any]) -> _TokenSubmission:
        raw = user_input.get(CONF_TOKEN) or ""
        if isinstance(raw, str) and not raw.strip():
            return cls(token=None, error=None)
        validated = valid_token(raw)
        if validated is None:
            return cls(token=None, error="invalid_token")
        return cls(token=validated, error=None)

    def resolved(self) -> str:
        """The token to store: the entered one, or a fresh one."""
        return self.token or _fresh_token()


class KleverConfigFlow(ConfigFlow, domain=DOMAIN):
    """Discovery-first setup with manual and re-pairing fallbacks."""

    VERSION = 2

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KleverOptionsFlow()

    def __init__(self) -> None:
        super().__init__()
        self._discovered = _DiscoveredBike()

    # -- discovery / initial setup -------------------------------------

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        address = getattr(discovery_info, "address", "")
        name = getattr(discovery_info, "name", "")
        self._discovered = _DiscoveredBike(
            address=address.upper() if isinstance(address, str) else "",
            advertised_name=name if isinstance(name, str) and name else _GENERIC_TITLE,
        )
        await self.async_set_unique_id(self._discovered.address)
        self._abort_if_unique_id_configured()
        # Generic placeholder: the advertised name embeds the serial
        # and the discovery notification shows outside this flow.
        self.context["title_placeholders"] = {"name": _GENERIC_TITLE}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            if not self._discovered.address:
                return self.async_abort(reason="unknown")
            return self._create_entry(self._discovered.address, _fresh_token())
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={
                "name": self._discovered.advertised_name,
                "address": self._discovered.address,
            },
        )

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            address = normalize_address(user_input.get(CONF_ADDRESS))
            submission = _TokenSubmission.parse(user_input)
            if address is None:
                errors["base"] = "invalid_address"
            elif submission.error is not None:
                errors["base"] = submission.error
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                return self._create_entry(address, submission.resolved())
        return self.async_show_form(
            step_id="user", data_schema=self._manual_schema(), errors=errors
        )

    def _create_entry(self, address: str, token: str) -> ConfigFlowResult:
        # No address in the title: titles end up in diagnostics,
        # notifications and screenshots.
        return self.async_create_entry(
            title=_GENERIC_TITLE,
            data={CONF_ADDRESS: address, CONF_TOKEN: token},
        )

    def _manual_schema(self) -> vol.Schema:
        """Address picker (discovered bikes when known) plus token."""
        choices: dict[str, str] = {}
        for info in bluetooth.async_discovered_service_info(
            self.hass, connectable=True
        ):
            if _is_klever(info):
                choices[info.address.upper()] = info.name or _GENERIC_TITLE
        address_field: Any = vol.In(choices) if choices else str
        return vol.Schema(
            {
                vol.Required(CONF_ADDRESS): address_field,
                vol.Optional(CONF_TOKEN): _token_selector(),
            }
        )

    # -- reauth (bike rejected the token) / reconfigure -----------------

    def _entry_for_step(self, step_id: str) -> ConfigEntry | None:
        """The entry this reauth/reconfigure flow belongs to, if any."""
        getter = getattr(
            self,
            "_get_reauth_entry"
            if step_id == "reauth_confirm"
            else "_get_reconfigure_entry",
            None,
        )
        if getter is not None:
            try:
                return getter()
            except Exception as err:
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
        return await self._token_replacement_step("reauth_confirm", user_input)

    async def async_step_reconfigure(self, user_input=None) -> ConfigFlowResult:
        return await self._token_replacement_step("reconfigure", user_input)

    async def _token_replacement_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        entry = self._entry_for_step(step_id)
        if entry is None:
            return self.async_abort(reason="unknown")
        errors: dict[str, str] = {}
        if user_input is not None:
            submission = _TokenSubmission.parse(user_input)
            if submission.error is not None:
                errors["base"] = submission.error
            else:
                # Empty field = fresh token; the bike must be in
                # pairing mode ("Connect" on the display) so it
                # accepts the token on the next connection attempt.
                if entry.unique_id:
                    await self.async_set_unique_id(entry.unique_id)
                    self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: submission.resolved()}
                )
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({vol.Optional(CONF_TOKEN): _token_selector()}),
            errors=errors,
        )


class KleverOptionsFlow(OptionsFlow):
    """Options: odometer offset for the distance-since-install sensor."""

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
