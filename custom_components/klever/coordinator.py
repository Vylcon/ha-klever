"""Connection supervision and shared state for one config entry.

The coordinator is a composition of three small pieces rather than
one monolith:

* :class:`_StoredCredentials` validates what the config entry holds,
* :class:`_DistancePersistence` owns the persisted distance total,
* :class:`_LinkSupervisor` runs the reconnect loop.

The coordinator itself only glues them to Home Assistant: it receives
telemetry callbacks from the Bluetooth client, folds the distance
total into each snapshot and notifies the entities.  Nothing here
polls; the client pushes, so the update interval is disabled.

Failure policy: corrupt stored credentials can never authenticate,
so reauth is requested immediately instead of retrying forever.
When the bike actively rejects the token, reauth is requested once
while background retries continue, because putting the bike in
pairing mode makes it accept the token again; the next successful
connection clears the pending-reauth state.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from dataclasses import dataclass, field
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
from .klever_client import AuthenticationRejected, BikeSession

_LOGGER = logging.getLogger(__name__)

_ADDRESS_PATTERN = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")
_TOKEN_PATTERN = re.compile(r"[0-9]{15}")
_SAVE_DELAY_SECONDS = 30


@dataclass(frozen=True)
class _StoredCredentials:
    """Address and token as stored, plus whether they are usable.

    Validation happens once, at construction.  A malformed address
    or token is kept (normalised where possible) so diagnostics can
    show that something is stored, but ``usable`` stays false and
    the supervisor never tries to connect with it.
    """

    address: str
    token: str

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> _StoredCredentials:
        raw_address = entry.data.get(CONF_ADDRESS, "")
        raw_token = entry.data.get(CONF_TOKEN)
        return cls(
            address=raw_address.upper() if isinstance(raw_address, str) else "",
            token=raw_token if isinstance(raw_token, str) else "",
        )

    @property
    def usable(self) -> bool:
        return bool(
            _ADDRESS_PATTERN.fullmatch(self.address)
            and _TOKEN_PATTERN.fullmatch(self.token)
        )

    @property
    def client_token(self) -> str:
        """The token handed to the client (empty when malformed)."""
        return self.token if _TOKEN_PATTERN.fullmatch(self.token) else ""


@dataclass
class _DistancePersistence:
    """Load, delay-save and flush the distance total.

    ``loaded`` guards the final write: if the store was never read
    successfully, stopping must not overwrite the persisted total
    with a fresh zero.
    """

    store: Store
    tracker: DistanceTracker = field(default_factory=DistanceTracker)
    loaded: bool = False

    async def async_load(self) -> None:
        try:
            stored = await self.store.async_load()
        except Exception as err:
            _LOGGER.warning(
                "Could not load stored total distance (%s), starting at 0",
                type(err).__name__,
            )
            stored = None
        self.tracker = DistanceTracker.from_dict(stored)
        self.loaded = True

    def schedule_save(self) -> None:
        self.store.async_delay_save(self.tracker.to_dict, _SAVE_DELAY_SECONDS)

    async def async_flush(self) -> None:
        if not self.loaded:
            return
        try:
            await self.store.async_save(self.tracker.to_dict())
        except Exception as err:
            _LOGGER.warning("Could not save total distance (%s)", type(err).__name__)


class _LinkSupervisor:
    """Reconnect loop: wait for an advertisement, connect, repeat.

    The loop is deliberately patient.  The bike only advertises in
    pairing mode or while switched on and in range, so most attempts
    end with "not seen" and simply wait for the next round.
    """

    def __init__(self, coordinator: KleverRuntime) -> None:
        self._coordinator = coordinator
        self._advertised = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._unregister: Any = None
        self._reauth_requested = False

    def start(self) -> None:
        coordinator = self._coordinator

        @callback
        def _wake_on_advertisement(_service_info: Any, _change: Any) -> None:
            self._advertised.set()

        self._unregister = bluetooth.async_register_callback(
            coordinator.hass,
            _wake_on_advertisement,
            BluetoothCallbackMatcher(address=coordinator.address, connectable=True),
            BluetoothScanningMode.ACTIVE,
        )
        self._task = coordinator.config_entry.async_create_background_task(
            coordinator.hass, self._run(), "klever_connection"
        )

    async def async_stop(self) -> None:
        if self._unregister is not None:
            self._unregister()
            self._unregister = None
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def request_reauth_once(self) -> None:
        if not self._reauth_requested:
            self._reauth_requested = True
            coordinator = self._coordinator
            coordinator.config_entry.async_start_reauth(coordinator.hass)

    async def _run(self) -> None:
        while True:
            if not self._coordinator.session_live:
                try:
                    await self._attempt()
                except asyncio.CancelledError:
                    raise
                except Exception as err:
                    # Type only: messages can contain BLE payloads.
                    _LOGGER.error(
                        "Unexpected error in Klever connection (%s)",
                        type(err).__name__,
                    )
            await asyncio.sleep(RETRY_INTERVAL)

    async def _device_when_seen(self) -> Any:
        """Return the BLE device, waiting briefly for an advertisement."""
        coordinator = self._coordinator
        device = bluetooth.async_ble_device_from_address(
            coordinator.hass, coordinator.address, connectable=True
        )
        if device is not None:
            return device
        self._advertised.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._advertised.wait(), SEEN_TIMEOUT)
            return bluetooth.async_ble_device_from_address(
                coordinator.hass, coordinator.address, connectable=True
            )
        return None

    async def _attempt(self) -> None:
        device = await self._device_when_seen()
        if device is None:
            return
        try:
            await self._coordinator.bike.async_connect(device)
        except AuthenticationRejected:
            if not self._reauth_requested:
                _LOGGER.warning(
                    "Bike rejected authentication; starting reauth so the "
                    "bike can be re-paired (put it in pairing mode)"
                )
            self.request_reauth_once()
        except (BleakError, ConnectionError, TimeoutError, OSError) as err:
            _LOGGER.debug("Connecting to bike failed (%s)", type(err).__name__)
        else:
            self._reauth_requested = False
            _LOGGER.info("Connected to Klever bike")


class KleverRuntime(DataUpdateCoordinator[dict[str, Any]]):
    """Glue between the supervisor, the client and the entities."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        # No polling interval: telemetry is pushed by the BLE client.
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None
        )
        credentials = _StoredCredentials.from_entry(entry)
        self._credentials = credentials
        self.address = credentials.address
        self.data: dict[str, Any] = {}
        self.bike = BikeSession(
            credentials.address,
            credentials.client_token,
            self._on_telemetry,
            self._on_session_change,
        )
        # Optional user offset aligning the counted distance with
        # the odometer shown on the bike display.
        self.offset_km = clean_offset(entry.options.get(CONF_ODOMETER_OFFSET_KM, 0))
        self._persistence = _DistancePersistence(
            Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.distance")
        )
        self._supervisor = _LinkSupervisor(self)

    # -- views used by entities and diagnostics ------------------------------

    @property
    def distance(self) -> DistanceTracker:
        return self._persistence.tracker

    @property
    def snapshot(self) -> dict[str, Any]:
        """Latest telemetry snapshot (empty until the first frame)."""
        return self.data or {}

    @property
    def session_live(self) -> bool:
        """True while an authenticated session with the bike is up."""
        return self.bike.is_authenticated

    # -- lifecycle -------------------------------------------------------------

    async def async_start(self) -> None:
        """Restore the distance total, then supervise in background."""
        await self._persistence.async_load()
        self.data = {"total_distance_km": self._displayed_total()}
        if not self._credentials.usable:
            _LOGGER.error("Stored pairing token or address is missing or invalid")
            self._supervisor.request_reauth_once()
            return
        self._supervisor.start()

    async def async_stop(self) -> None:
        await self._supervisor.async_stop()
        await self.bike.async_disconnect()
        await self._persistence.async_flush()

    # -- client callbacks --------------------------------------------------------

    def _displayed_total(self) -> float:
        return display_total(self.distance.total_km, self.offset_km)

    @callback
    def _on_telemetry(self, frame_data: dict[str, Any]) -> None:
        snapshot = dict(frame_data)
        if "distance_km" in snapshot:
            counted_before = self.distance.total_km
            self.distance.update(snapshot["distance_km"])
            snapshot["total_distance_km"] = self._displayed_total()
            if self.distance.total_km != counted_before:
                self._persistence.schedule_save()
        self.async_set_updated_data(snapshot)

    @callback
    def _on_session_change(self, _live: bool) -> None:
        self.async_update_listeners()
