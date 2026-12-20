"""Diagnostics for the Klever e-bike integration.

Token, Bluetooth address and serial number are always redacted, so a
diagnostics download is safe to attach to a GitHub issue.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_ADDRESS, CONF_TOKEN, VERSION
from .coordinator import KleverCoordinator

TO_REDACT = {CONF_TOKEN, CONF_ADDRESS, "serial", "address", "token", "title"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    coordinator: KleverCoordinator = entry.runtime_data
    return async_redact_data(
        {
            "integration_version": VERSION,
            "entry": {
                "title": entry.title,
                "data": dict(entry.data),
            },
            "connected": coordinator.bike.is_authenticated,
            "total_distance_km": coordinator.distance.total_km,
            "last_data": dict(coordinator.data),
        },
        TO_REDACT,
    )
