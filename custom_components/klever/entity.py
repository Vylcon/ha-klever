"""Shared entity identity for every Klever platform.

Home Assistant groups entities into one device through the device-info
identifiers.  Keeping that construction in one small mixin means the
sensor and binary-sensor platforms cannot drift apart: both derive the
device identity and the unique-id prefix from the config-entry id in
exactly the same way, which also keeps existing entity registrations
stable across upgrades.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import KleverRuntime


class KleverEntity(CoordinatorEntity[KleverRuntime]):
    """Base class carrying the device identity shared by all entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: KleverRuntime, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="Klever",
            name="Klever e-bike",
        )

    def _set_unique_id(self, suffix: str) -> None:
        """Register this entity under ``<entry_id>_<suffix>``.

        The suffix is the stable key (``battery``, ``connected``, ...)
        rather than the display name, so renaming a label in a
        translation never orphans the entity in the registry.
        """
        self._attr_unique_id = f"{self._entry_id}_{suffix}"

    @property
    def _session_live(self) -> bool:
        """True while an authenticated Bluetooth session is up."""
        return self.coordinator.session_live
