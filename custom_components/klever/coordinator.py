# Versie: 0.1.2
"""Beheert de BLE-verbinding op de achtergrond.

Belangrijk: de setup slaagt altijd, ook als de fiets uit staat. De integratie wacht
tot de fiets adverteert (via een Bluetooth-callback van Home Assistant) en verbindt
dan automatisch. Zo is er geen handmatig herladen nodig na een herstart."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from bleak.exc import BleakError
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothScanningMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import CONF_ADDRESS, CONF_TOKEN, DOMAIN, RETRY_INTERVAL, SEEN_TIMEOUT
from .distance import DistanceTracker
from .klever_client import KleverBike

_LOGGER = logging.getLogger(__name__)


class KleverCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        # update_interval=None: data wordt gepusht vanuit de BLE-client, niet opgevraagd.
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None
        )
        self.address: str = entry.data[CONF_ADDRESS]
        self.data = {}
        self.bike = KleverBike(
            self.address,
            entry.data[CONF_TOKEN],
            self._on_data,
            self._on_connection_change,
        )
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.distance")
        self.distance = DistanceTracker()
        self._seen = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._cancel_bt = None

    async def async_start(self) -> None:
        """Start de achtergrondtaak. Blokkeert niet en gooit geen fouten."""
        # Restore the persistent total-distance counter.
        self.distance = DistanceTracker.from_dict(await self._store.async_load())
        self.data = {"total_distance_km": self.distance.total_km}

        @callback
        def _advertised(_service_info, _change) -> None:
            self._seen.set()

        self._cancel_bt = bluetooth.async_register_callback(
            self.hass,
            _advertised,
            BluetoothCallbackMatcher(address=self.address, connectable=True),
            BluetoothScanningMode.ACTIVE,
        )
        self._task = self.config_entry.async_create_background_task(
            self.hass, self._run(), "klever_connection"
        )

    async def async_stop(self) -> None:
        if self._cancel_bt:
            self._cancel_bt()
            self._cancel_bt = None
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self.bike.async_disconnect()
        await self._store.async_save(self.distance.to_dict())

    async def _run(self) -> None:
        while True:
            if not self.bike.is_authenticated:
                try:
                    await self._try_connect()
                except asyncio.CancelledError:
                    raise
                except Exception:  # de lus moet blijven draaien
                    _LOGGER.exception("Onverwachte fout in de Klever-verbinding")
            await asyncio.sleep(RETRY_INTERVAL)

    async def _try_connect(self) -> None:
        device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if device is None:
            # Wacht tot de fiets adverteert, of tot de timeout verloopt.
            self._seen.clear()
            try:
                await asyncio.wait_for(self._seen.wait(), SEEN_TIMEOUT)
            except TimeoutError:
                return
            device = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if device is None:
                return

        try:
            await self.bike.async_connect(device)
            _LOGGER.info("Verbonden met Klever-fiets %s", self.address)
        except (BleakError, ConnectionError, TimeoutError, OSError) as err:
            _LOGGER.debug("Verbinden met fiets mislukt: %s", err)

    @callback
    def _on_data(self, data: dict[str, Any]) -> None:
        merged = dict(data)
        if "distance_km" in merged:
            before = self.distance.total_km
            merged["total_distance_km"] = self.distance.update(merged["distance_km"])
            if self.distance.total_km != before:
                # Persist, throttled by HA (writes at most every 30 s).
                self._store.async_delay_save(self.distance.to_dict, 30)
        self.async_set_updated_data(merged)

    @callback
    def _on_connection_change(self, _connected: bool) -> None:
        # Laat entiteiten hun beschikbaarheid opnieuw bepalen.
        self.async_update_listeners()
