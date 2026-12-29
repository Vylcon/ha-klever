"""Connectivity binary sensor: bike connected and authenticated."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import KleverCoordinator


async def async_setup_entry(
    _hass: Any, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: KleverCoordinator = entry.runtime_data
    async_add_entities([KleverConnectedSensor(coordinator, entry)])


class KleverConnectedSensor(CoordinatorEntity[KleverCoordinator], BinarySensorEntity):
    """On exactly while an authenticated session with the bike is live."""

    _attr_has_entity_name = True
    _attr_name = "Verbonden"
    _attr_translation_key = "connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: KleverCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_connected"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Klever e-bike",
            manufacturer="Klever",
        )

    @property
    def is_on(self) -> bool:
        return self.coordinator.bike.is_authenticated
