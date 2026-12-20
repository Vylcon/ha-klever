# Versie: 0.1.2
"""Klever e-bike integratie."""

from __future__ import annotations

import secrets

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import CONF_TOKEN
from .coordinator import KleverCoordinator

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate v1 entries (address only) to v2 (address + pairing token)."""
    if entry.version > 2:
        # Entry was created by a newer version; refuse rather than guess.
        return False
    if entry.version < 2:
        data = dict(entry.data)
        if not data.get(CONF_TOKEN):
            data[CONF_TOKEN] = "".join(secrets.choice("0123456789") for _ in range(15))
        hass.config_entries.async_update_entry(entry, data=data, version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # Geen first refresh: de setup mag niet falen omdat de fiets uit staat.
    coordinator = KleverCoordinator(hass, entry)
    try:
        await coordinator.async_start()
    except BaseException:
        await coordinator.async_stop()
        raise
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        # Don't leak the background connection task on a failed setup.
        await coordinator.async_stop()
        raise
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload so a changed odometer offset takes effect immediately."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    coordinator = getattr(entry, "runtime_data", None)
    if unload_ok and coordinator is not None:
        await coordinator.async_stop()
    return unload_ok
