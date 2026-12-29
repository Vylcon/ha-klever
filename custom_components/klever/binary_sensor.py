"""The single binary sensor: is an authenticated session live?

Everything else the bike reports is numeric and lives in the sensor
platform.  Connectivity is boolean, so it gets its own platform with
exactly one entity, described declaratively below and built by a
factory so the platform setup stays a one-liner.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import KleverRuntime
from .entity import KleverEntity


@dataclass(frozen=True, kw_only=True)
class _ConnectivityDescription(BinarySensorEntityDescription):
    """Description plus the coordinator flag the entity mirrors."""

    # Name of the boolean property on the coordinator to expose.
    coordinator_flag: str = "session_live"


_DESCRIPTION = _ConnectivityDescription(
    key="connected",
    translation_key="connected",
    name="Verbonden",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
)


class KleverConnectedSensor(KleverEntity, BinarySensorEntity):
    """Mirror of the coordinator's authenticated-session flag.

    The entity holds no state of its own: every read goes back to
    the coordinator, so a dropped Bluetooth link is reflected the
    moment the coordinator notices it, with nothing to keep in sync.
    """

    entity_description: _ConnectivityDescription

    def __init__(
        self,
        coordinator: KleverRuntime,
        entry: ConfigEntry,
        description: _ConnectivityDescription = _DESCRIPTION,
    ) -> None:
        super().__init__(coordinator, entry)
        self.entity_description = description
        self._set_unique_id(description.key)

    @property
    def is_on(self) -> bool:
        return bool(getattr(self.coordinator, self.entity_description.coordinator_flag))


def _build_entities(
    coordinator: KleverRuntime, entry: ConfigEntry
) -> list[KleverConnectedSensor]:
    """Create the platform's entities (currently just connectivity)."""
    return [KleverConnectedSensor(coordinator, entry)]


async def async_setup_entry(
    _hass: Any, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the connectivity entity for this config entry."""
    async_add_entities(_build_entities(entry.runtime_data, entry))
