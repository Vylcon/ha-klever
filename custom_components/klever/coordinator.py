"""Manages the BLE connection in the background.

Setup always succeeds, even when the bike is off: the integration waits
until the bike advertises (Bluetooth callback) and connects automatically,
so no manual reload is needed after a restart.

If the bike rejects authentication (E0), retrying with the same token will
keep failing (bike reset, paired to the app with a new token, ...), so a
reauth flow is started once and the user can re-pair. Retries continue at
the normal interval in case the bike is simply put into pairing mode,
which accepts the existing token again; a successful connect clears the
reauth-pending flag.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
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

from .const import (
    CONF_ADDRESS,
    CONF_ODOMETER_OFFSET_KM,
    CONF_TOKEN,
    DOMAIN,
    RETRY_INTERVAL,
    SEEN_TIMEOUT,
)
from .distance import DistanceTracker, clean_offset, display_total
from .klever_client import KleverAuthError, KleverBike

_LOGGER = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[0-9]{15}")
_ADDRESS_RE = re.compile(r"([0-9A-F]{2}:){5}[0-9A-F]{2}")


class KleverCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        # update_interval=None: data is pushed from the BLE client.
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None
        )
        raw_address = entry.data.get(CONF_ADDRESS, "")
        self.address: str = raw_address.upper() if isinstance(raw_address, str) else ""
        self._address_valid = bool(_ADDRESS_RE.fullmatch(self.address))
        token = entry.data.get(CONF_TOKEN)
        self._token_valid = isinstance(token, str) and bool(_TOKEN_RE.fullmatch(token))
        self.data = {}
        self.bike = KleverBike(
            self.address,
            token if self._token_valid else "",
            self._on_data,
            self._on_connection_change,
        )
        # User-set start value (options flow): added to the counted
        # distance so the sensor can match the bike display odometer.
        # Default 0; never hardcoded per bike.
        self.offset_km = clean_offset(entry.options.get(CONF_ODOMETER_OFFSET_KM, 0))
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.distance")
        self.distance = DistanceTracker()
        self._seen = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._cancel_bt = None
        self._loaded = False
        self._reauth_started = False

    async def async_start(self) -> None:
        """Start the background task. Does not block or raise."""
        try:
            stored = await self._store.async_load()
        except Exception as err:
            _LOGGER.warning(
                "Could not load stored total distance (%s), starting at 0",
                type(err).__name__,
            )
            stored = None
        self.distance = DistanceTracker.from_dict(stored)
        self._loaded = True
        self.data = {
            "total_distance_km": display_total(self.distance.total_km, self.offset_km)
        }

        if not self._token_valid or not self._address_valid:
            # A missing/corrupt token or address can never authenticate;
            # ask the user to re-pair instead of hammering the bike with
            # a bad handshake or crashing on an invalid Bluetooth matcher.
            _LOGGER.error("Stored pairing token or address is missing or invalid")
            self._start_reauth()
            return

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
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.bike.async_disconnect()
        if self._loaded:
            # Only persist after a successful load, otherwise stopping a
            # half-started coordinator would overwrite the total with 0.
            try:
                await self._store.async_save(self.distance.to_dict())
            except Exception as err:
                # A failed save must not break unload/reload.
                _LOGGER.warning(
                    "Could not save total distance (%s)", type(err).__name__
                )

    def _start_reauth(self) -> None:
        """Start the reauth flow once until the next successful connect."""
        if self._reauth_started:
            return
        self._reauth_started = True
        self.config_entry.async_start_reauth(self.hass)

    async def _run(self) -> None:
        while True:
            if not self.bike.is_authenticated:
                try:
                    await self._try_connect()
                except asyncio.CancelledError:
                    raise
                except Exception as err:
                    # Type only: exception text may contain BLE payloads.
                    _LOGGER.error(
                        "Unexpected error in Klever connection (%s)",
                        type(err).__name__,
                    )
            await asyncio.sleep(RETRY_INTERVAL)

    async def _try_connect(self) -> None:
        device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if device is None:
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
        except KleverAuthError:
            if not self._reauth_started:
                _LOGGER.warning(
                    "Bike rejected authentication; starting reauth so the "
                    "bike can be re-paired (put it in pairing mode)"
                )
            self._start_reauth()
        except (BleakError, ConnectionError, TimeoutError, OSError) as err:
            _LOGGER.debug("Connecting to bike failed (%s)", type(err).__name__)
        else:
            self._reauth_started = False
            _LOGGER.info("Connected to Klever bike")

    @callback
    def _on_data(self, data: dict[str, Any]) -> None:
        merged = dict(data)
        if "distance_km" in merged:
            before = self.distance.total_km
            merged["total_distance_km"] = display_total(
                self.distance.update(merged["distance_km"]), self.offset_km
            )
            if self.distance.total_km != before:
                self._store.async_delay_save(self.distance.to_dict, 30)
        self.async_set_updated_data(merged)

    @callback
    def _on_connection_change(self, _connected: bool) -> None:
        self.async_update_listeners()
