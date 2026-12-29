"""Numeric entities fed by the bike's telemetry frames.

Each measurement is declared once, in full, as a Home Assistant
entity description.  The description key doubles as the telemetry
dictionary key produced by the protocol layer and as the translation
key, so the three can never disagree.  Entities are stateless views:
they read the coordinator's latest snapshot on every access.
"""

from __future__ import annotations

from dataclasses import dataclass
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
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import KleverRuntime
from .entity import KleverEntity


@dataclass(frozen=True, kw_only=True)
class _TelemetryDescription(SensorEntityDescription):
    """A sensor description plus its availability policy.

    Most values only mean something while the bike is connected.
    The distance total is the exception: it is counted and persisted
    by Home Assistant itself, so it stays available (with its last
    known value) while the bike is away.
    """

    available_offline: bool = False


def _base(key: str, name: str, icon: str, **fields: Any) -> _TelemetryDescription:
    """Description whose translation key always follows its key."""
    return _TelemetryDescription(
        key=key, translation_key=key, name=name, icon=icon, **fields
    )


def _measured(key, name, icon, unit=None, device_class=None, precision=None):
    """Instantaneous value: statistics treat it as a measurement."""
    fields: dict[str, Any] = {"state_class": SensorStateClass.MEASUREMENT}
    if unit is not None:
        fields["native_unit_of_measurement"] = unit
    if device_class is not None:
        fields["device_class"] = device_class
    if precision is not None:
        fields["suggested_display_precision"] = precision
    return _base(key, name, icon, **fields)


def _accumulating(key, name, icon, unit, device_class, precision=None, offline=False):
    """Ever-growing counter; a drop means the counter reset.

    TOTAL_INCREASING tells long-term statistics to read a drop as a
    reset (a new trip) rather than as negative distance.
    """
    fields: dict[str, Any] = {
        "state_class": SensorStateClass.TOTAL_INCREASING,
        "native_unit_of_measurement": unit,
        "device_class": device_class,
        "available_offline": offline,
    }
    if precision is not None:
        fields["suggested_display_precision"] = precision
    return _base(key, name, icon, **fields)


DESCRIPTIONS: tuple[_TelemetryDescription, ...] = (
    _base(
        "assist",
        "Assist",
        "mdi:bike",
        device_class=SensorDeviceClass.ENUM,
        options=["off", "eco", "tour", "max", "unknown"],
    ),
    _measured(
        "speed",
        "Snelheid",
        "mdi:speedometer",
        UnitOfSpeed.KILOMETERS_PER_HOUR,
        SensorDeviceClass.SPEED,
        precision=1,
    ),
    _measured(
        "motor_temp",
        "Motortemperatuur",
        "mdi:thermometer",
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
    ),
    _measured(
        "battery", "Batterij", "mdi:battery", PERCENTAGE, SensorDeviceClass.BATTERY
    ),
    _measured("recuperation", "Recuperatie", "mdi:battery-charging"),
    _measured(
        "pedal_power",
        "Trapvermogen",
        "mdi:lightning-bolt",
        UnitOfPower.WATT,
        SensorDeviceClass.POWER,
    ),
    _measured("cadence", "Cadans", "mdi:rotate-right", "rpm"),
    _accumulating(
        "distance_km",
        "Ritafstand",
        "mdi:map-marker-distance",
        UnitOfLength.KILOMETERS,
        SensorDeviceClass.DISTANCE,
        precision=2,
    ),
    _accumulating(
        "trip_time_s",
        "Ritduur",
        "mdi:timer-outline",
        UnitOfTime.SECONDS,
        SensorDeviceClass.DURATION,
    ),
    # Counted by this integration since installation (the bike only
    # reports trip distance), persisted, and shown while offline.
    _accumulating(
        "total_distance_km",
        "Afstand sinds installatie",
        "mdi:counter",
        UnitOfLength.KILOMETERS,
        SensorDeviceClass.DISTANCE,
        precision=1,
        offline=True,
    ),
)

# Backwards-compatible alias for anything importing the old name.
SENSORS = DESCRIPTIONS


class KleverSensor(KleverEntity, SensorEntity):
    """One telemetry value, read from the coordinator's snapshot."""

    entity_description: _TelemetryDescription

    def __init__(
        self,
        coordinator: KleverRuntime,
        entry: ConfigEntry,
        description: _TelemetryDescription,
    ) -> None:
        super().__init__(coordinator, entry)
        self.entity_description = description
        self._set_unique_id(description.key)

    @property
    def available(self) -> bool:
        if self.entity_description.available_offline:
            return (
                self.coordinator.snapshot.get(self.entity_description.key) is not None
            )
        return self._session_live

    @property
    def native_value(self) -> Any:
        return self.coordinator.snapshot.get(self.entity_description.key)


def _build_entities(
    coordinator: KleverRuntime, entry: ConfigEntry
) -> list[KleverSensor]:
    """Instantiate one entity per declared description."""
    return [KleverSensor(coordinator, entry, item) for item in DESCRIPTIONS]


async def async_setup_entry(
    _hass: Any, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add every telemetry entity for this config entry."""
    async_add_entities(_build_entities(entry.runtime_data, entry))
