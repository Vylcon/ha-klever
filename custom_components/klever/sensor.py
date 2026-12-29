"""Sensor entities for the Klever bike.

The entity set is declared as a compact table and expanded into
``SensorEntityDescription`` objects, so adding a measurement is a
one-line change. Keys match the telemetry dict produced by the
protocol layer and the translation keys in ``translations/``.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    UnitOfLength,
    UnitOfPower,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import KleverCoordinator

_MEASUREMENT = SensorStateClass.MEASUREMENT
_TOTAL = SensorStateClass.TOTAL_INCREASING

# key, display name, icon, extra description fields
_TABLE: tuple[tuple[str, str, str, dict[str, Any]], ...] = (
    (
        "assist",
        "Assist",
        "mdi:bike",
        {
            "device_class": SensorDeviceClass.ENUM,
            "options": ["off", "eco", "tour", "max", "unknown"],
        },
    ),
    (
        "speed",
        "Snelheid",
        "mdi:speedometer",
        {
            "device_class": SensorDeviceClass.SPEED,
            "native_unit_of_measurement": UnitOfSpeed.KILOMETERS_PER_HOUR,
            "state_class": _MEASUREMENT,
            "suggested_display_precision": 1,
        },
    ),
    (
        "motor_temp",
        "Motortemperatuur",
        "mdi:thermometer",
        {
            "device_class": SensorDeviceClass.TEMPERATURE,
            "native_unit_of_measurement": UnitOfTemperature.CELSIUS,
            "state_class": _MEASUREMENT,
        },
    ),
    (
        "battery",
        "Batterij",
        "mdi:battery",
        {
            "device_class": SensorDeviceClass.BATTERY,
            "native_unit_of_measurement": PERCENTAGE,
            "state_class": _MEASUREMENT,
        },
    ),
    (
        "recuperation",
        "Recuperatie",
        "mdi:battery-charging",
        {"state_class": _MEASUREMENT},
    ),
    (
        "pedal_power",
        "Trapvermogen",
        "mdi:lightning-bolt",
        {
            "device_class": SensorDeviceClass.POWER,
            "native_unit_of_measurement": UnitOfPower.WATT,
            "state_class": _MEASUREMENT,
        },
    ),
    (
        "cadence",
        "Cadans",
        "mdi:rotate-right",
        {"native_unit_of_measurement": "rpm", "state_class": _MEASUREMENT},
    ),
    (
        # Trip distance resets on a new trip; total_increasing lets
        # long-term statistics handle those resets.
        "distance_km",
        "Ritafstand",
        "mdi:map-marker-distance",
        {
            "device_class": SensorDeviceClass.DISTANCE,
            "native_unit_of_measurement": UnitOfLength.KILOMETERS,
            "state_class": _TOTAL,
            "suggested_display_precision": 2,
        },
    ),
    (
        "trip_time_s",
        "Ritduur",
        "mdi:timer-outline",
        {
            "device_class": SensorDeviceClass.DURATION,
            "native_unit_of_measurement": UnitOfTime.SECONDS,
            "state_class": _TOTAL,
        },
    ),
    (
        # Counted by the integration since installation (the bike only
        # reports trip distance) and persisted across restarts.
        "total_distance_km",
        "Afstand sinds installatie",
        "mdi:counter",
        {
            "device_class": SensorDeviceClass.DISTANCE,
            "native_unit_of_measurement": UnitOfLength.KILOMETERS,
            "state_class": _TOTAL,
            "suggested_display_precision": 1,
        },
    ),
)

SENSORS: tuple[SensorEntityDescription, ...] = tuple(
    SensorEntityDescription(key=key, translation_key=key, name=name, icon=icon, **extra)
    for key, name, icon, extra in _TABLE
)

# This sensor keeps its last known value while the bike is away.
_ALWAYS_AVAILABLE = "total_distance_km"


async def async_setup_entry(
    _hass: Any, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: KleverCoordinator = entry.runtime_data
    async_add_entities(
        KleverSensor(coordinator, entry, description) for description in SENSORS
    )


class KleverSensor(CoordinatorEntity[KleverCoordinator], SensorEntity):
    """One telemetry value, read straight from the coordinator's data."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: KleverCoordinator,
        entry: ConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Klever e-bike",
            manufacturer="Klever",
        )

    @property
    def available(self) -> bool:
        if self.entity_description.key == _ALWAYS_AVAILABLE:
            return self.coordinator.data.get(_ALWAYS_AVAILABLE) is not None
        return self.coordinator.bike.is_authenticated

    @property
    def native_value(self) -> Any:
        return self.coordinator.data.get(self.entity_description.key)
