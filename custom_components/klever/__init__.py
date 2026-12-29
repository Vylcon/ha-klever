"""Entry lifecycle for the Klever e-bike integration.

Three Home Assistant hooks live here and nowhere else:

* migration of entries created before pairing tokens were stored,
* setup, which starts the background connection supervisor and then
  forwards the entry to the entity platforms, and
* unload, which reverses setup in the opposite order.

Setup deliberately never waits for the bike itself.  A bike that is
switched off or out of range is a normal state, not a setup failure,
so the supervisor connects whenever the bike next advertises.
"""

from __future__ import annotations

import contextlib
import secrets
from collections.abc import AsyncIterator

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import CONF_TOKEN
from .coordinator import KleverRuntime

PLATFORMS: tuple[Platform, ...] = (Platform.SENSOR, Platform.BINARY_SENSOR)

# Entries at this version carry both the Bluetooth address and the
# pairing token; version 1 entries carried the address only.
_ENTRY_VERSION = 2
_DIGIT_ALPHABET = "0123456789"
_TOKEN_LENGTH = 15


def _new_pairing_token() -> str:
    """Return a fresh numeric pairing token for a migrated entry."""
    return "".join(secrets.choice(_DIGIT_ALPHABET) for _ in range(_TOKEN_LENGTH))


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Bring an old entry up to the current storage shape.

    A version-1 entry has no token, so one is generated and stored;
    the bike learns it the next time it is put in pairing mode.  An
    entry from a newer release is refused instead of guessed at,
    because downgrading could silently drop fields it relies on.
    """
    if entry.version > _ENTRY_VERSION:
        return False
    if entry.version < _ENTRY_VERSION:
        data = dict(entry.data)
        if not data.get(CONF_TOKEN):
            data[CONF_TOKEN] = _new_pairing_token()
        hass.config_entries.async_update_entry(entry, data=data, version=_ENTRY_VERSION)
    return True


@contextlib.asynccontextmanager
async def _running_coordinator(
    hass: HomeAssistant, entry: ConfigEntry
) -> AsyncIterator[KleverRuntime]:
    """Start a coordinator and guarantee it is stopped on failure.

    The coordinator owns a background task and a Bluetooth callback.
    If anything after its start raises -- forwarding to a platform,
    for instance -- both must be released again, otherwise a failed
    setup would leave a zombie connection loop behind.
    """
    coordinator = KleverRuntime(hass, entry)
    try:
        await coordinator.async_start()
        yield coordinator
    except BaseException:
        await coordinator.async_stop()
        raise


async def _async_reload_on_options_change(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Reload the entry so a changed odometer offset applies at once."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Start the supervisor, publish it as runtime data, add platforms."""
    async with _running_coordinator(hass, entry) as coordinator:
        entry.runtime_data = coordinator
        entry.async_on_unload(
            entry.add_update_listener(_async_reload_on_options_change)
        )
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the platforms first, then stop the supervisor.

    Entities read from the coordinator, so it must outlive them.
    Only when every platform unloaded cleanly is the background
    connection torn down and the persisted distance written back.
    """
    platforms_unloaded = await hass.config_entries.async_unload_platforms(
        entry, PLATFORMS
    )
    coordinator = getattr(entry, "runtime_data", None)
    if platforms_unloaded and coordinator is not None:
        await coordinator.async_stop()
    return platforms_unloaded
