# Versie: 0.1.2
"""Sensoren voor de Klever-fiets."""

from __future__ import annotations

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

SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="assist",
        translation_key="assist",
        name="Assist",
        icon="mdi:bike",
        device_class=SensorDeviceClass.ENUM,
        options=["off", "eco", "tour", "max", "unknown"],
    ),
    SensorEntityDescription(
        key="speed",
        translation_key="speed",
        name="Snelheid",
        icon="mdi:speedometer",
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="motor_temp",
        translation_key="motor_temp",
        name="Motortemperatuur",
        icon="mdi:thermometer",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="battery",
        translation_key="battery",
        name="Batterij",
        icon="mdi:battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="recuperation",
        translation_key="recuperation",
        name="Recuperatie",
        icon="mdi:battery-charging",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="pedal_power",
        translation_key="pedal_power",
        name="Trapvermogen",
        icon="mdi:lightning-bolt",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="cadence",
        translation_key="cadence",
        name="Cadans",
        icon="mdi:rotate-right",
        native_unit_of_measurement="rpm",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        # Ritafstand: resets on a new trip, hence total_increasing so
        # long-term statistics handle the resets correctly.
        key="distance_km",
        translation_key="distance_km",
        name="Ritafstand",
        icon="mdi:map-marker-distance",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
    ),
    SensorEntityDescription(
        key="trip_time_s",
        translation_key="trip_time_s",
        name="Ritduur",
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        # Lifetime total accumulated by the integration (the bike only
        # reports trip distance). Persisted across restarts; keeps its
        # last value while the bike is disconnected.
        key="total_distance_km",
        translation_key="total_distance_km",
        name="Afstand sinds installatie",
        icon="mdi:counter",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
)


async def async_setup_entry(
    _hass, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: KleverCoordinator = entry.runtime_data
    async_add_entities(KleverSensor(coordinator, entry, desc) for desc in SENSORS)


class KleverSensor(CoordinatorEntity[KleverCoordinator], SensorEntity):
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
        # The persistent total stays available with its last known value.
        if self.entity_description.key == "total_distance_km":
            return self.coordinator.data.get("total_distance_km") is not None
        return self.coordinator.bike.is_authenticated

    @property
    def native_value(self):
        return self.coordinator.data.get(self.entity_description.key)
