"""Background connection management for the Klever integration.

Setup never blocks on the bike: the coordinator loads the persisted
distance total, then a background loop waits for the bike to advertise
over Bluetooth and connects whenever it is in range and switched on.

Two failure modes get special treatment. A corrupt stored address or
token can never authenticate, so reauth is requested immediately instead
of retrying forever. And when the bike actively rejects the token (E0),
reauth is requested once; normal retries continue in the background,
because putting the bike in pairing mode makes it accept the token
again, and a successful connect clears the pending-reauth state.
"""

from __future__ import annotations

import asyncio
import contextlib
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

_HEX = set("0123456789ABCDEF")


def _looks_like_address(value: str) -> bool:
    parts = value.split(":")
    return len(parts) == 6 and all(
        len(part) == 2 and set(part) <= _HEX for part in parts
    )


def _looks_like_token(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 15
        and value.isascii()
        and value.isdigit()
    )


class KleverCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Owns the bike session, the distance total and entity updates."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        # No polling interval: telemetry is pushed by the BLE client.
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None
        )
        stored_address = entry.data.get(CONF_ADDRESS, "")
        self.address = stored_address.upper() if isinstance(stored_address, str) else ""
        stored_token = entry.data.get(CONF_TOKEN)
        self._credentials_ok = _looks_like_address(self.address) and _looks_like_token(
            stored_token
        )
        self.data: dict[str, Any] = {}
        self.bike = KleverBike(
            self.address,
            stored_token if _looks_like_token(stored_token) else "",
            self._handle_telemetry,
            self._handle_connection_change,
        )
        # Optional user offset so the counted distance can be aligned
        # with the odometer shown on the bike display.
        self.offset_km = clean_offset(entry.options.get(CONF_ODOMETER_OFFSET_KM, 0))
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.distance")
        self.distance = DistanceTracker()
        self._advertised = asyncio.Event()
        self._loop_task: asyncio.Task | None = None
        self._unregister_bt = None
        self._store_loaded = False
        self._reauth_pending = False

    # -- lifecycle -------------------------------------------------------------

    async def async_start(self) -> None:
        """Load persisted state and start connecting in the background."""
        await self._restore_distance()
        if not self._credentials_ok:
            _LOGGER.error("Stored pairing token or address is missing or invalid")
            self._request_reauth()
            return

        @callback
        def _on_advertisement(_service_info: Any, _change: Any) -> None:
            self._advertised.set()

        self._unregister_bt = bluetooth.async_register_callback(
            self.hass,
            _on_advertisement,
            BluetoothCallbackMatcher(address=self.address, connectable=True),
            BluetoothScanningMode.ACTIVE,
        )
        self._loop_task = self.config_entry.async_create_background_task(
            self.hass, self._connection_loop(), "klever_connection"
        )

    async def async_stop(self) -> None:
        if self._unregister_bt is not None:
            self._unregister_bt()
            self._unregister_bt = None
        if self._loop_task is not None:
            self._loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop_task
            self._loop_task = None
        await self.bike.async_disconnect()
        if self._store_loaded:
            # Only write back after a successful load; otherwise stopping
            # a half-started coordinator would reset the total to zero.
            try:
                await self._store.async_save(self.distance.to_dict())
            except Exception as err:
                _LOGGER.warning(
                    "Could not save total distance (%s)", type(err).__name__
                )

    async def _restore_distance(self) -> None:
        try:
            stored = await self._store.async_load()
        except Exception as err:
            _LOGGER.warning(
                "Could not load stored total distance (%s), starting at 0",
                type(err).__name__,
            )
            stored = None
        self.distance = DistanceTracker.from_dict(stored)
        self._store_loaded = True
        self.data = {
            "total_distance_km": display_total(self.distance.total_km, self.offset_km)
        }

    # -- connection loop ---------------------------------------------------------

    def _request_reauth(self) -> None:
        if not self._reauth_pending:
            self._reauth_pending = True
            self.config_entry.async_start_reauth(self.hass)

    async def _connection_loop(self) -> None:
        while True:
            if not self.bike.is_authenticated:
                try:
                    await self._connect_once()
                except asyncio.CancelledError:
                    raise
                except Exception as err:
                    # Type only: messages can contain BLE payloads.
                    _LOGGER.error(
                        "Unexpected error in Klever connection (%s)",
                        type(err).__name__,
                    )
            await asyncio.sleep(RETRY_INTERVAL)

    async def _wait_for_device(self) -> Any:
        """Return the BLE device, waiting briefly for an advertisement."""
        device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if device is not None:
            return device
        self._advertised.clear()
        try:
            await asyncio.wait_for(self._advertised.wait(), SEEN_TIMEOUT)
        except TimeoutError:
            return None
        return bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )

    async def _connect_once(self) -> None:
        device = await self._wait_for_device()
        if device is None:
            return
        try:
            await self.bike.async_connect(device)
        except KleverAuthError:
            if not self._reauth_pending:
                _LOGGER.warning(
                    "Bike rejected authentication; starting reauth so the "
                    "bike can be re-paired (put it in pairing mode)"
                )
            self._request_reauth()
        except (BleakError, ConnectionError, TimeoutError, OSError) as err:
            _LOGGER.debug("Connecting to bike failed (%s)", type(err).__name__)
        else:
            self._reauth_pending = False
            _LOGGER.info("Connected to Klever bike")

    # -- data callbacks ----------------------------------------------------------

    @callback
    def _handle_telemetry(self, frame_data: dict[str, Any]) -> None:
        merged = dict(frame_data)
        if "distance_km" in merged:
            counted_before = self.distance.total_km
            merged["total_distance_km"] = display_total(
                self.distance.update(merged["distance_km"]), self.offset_km
            )
            if self.distance.total_km != counted_before:
                self._store.async_delay_save(self.distance.to_dict, 30)
        self.async_set_updated_data(merged)

    @callback
    def _handle_connection_change(self, _connected: bool) -> None:
        self.async_update_listeners()
