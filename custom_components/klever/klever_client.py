"""BLE connection with the Klever bike: connect, handshake, poll, notify.

This class knows nothing about Home Assistant scheduling; the coordinator
decides when to connect. The pairing token is never logged: error paths log
only the exception type, because BLE stack errors can embed the payload that
was written (which, during the handshake, contains the token).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Any

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak_retry_connector import establish_connection

from .const import AUTH_TIMEOUT, POLL_INTERVAL, RX_UUID, TX_UUID
from .klever_protocol import (
    BIKE_INFO_REQUEST,
    DATA_REQUEST,
    build_challenge_response,
    build_start_auth,
    parse_data,
    printable,
)

_LOGGER = logging.getLogger(__name__)


class KleverAuthError(ConnectionError):
    """The bike rejected authentication (E0 frame).

    Distinct from a timeout/unreachable bike: retrying with the same token
    will keep failing, so the coordinator starts a reauth flow instead of
    only retrying. The message deliberately contains no token material.
    """


class KleverBike:
    """One bike connection: connect, authenticate and receive data."""

    def __init__(
        self,
        address: str,
        token: str,
        on_data: Callable[[dict[str, Any]], None],
        on_connection_change: Callable[[bool], None],
    ) -> None:
        self.address = address
        self._token = token
        self._on_data = on_data
        self._on_connection_change = on_connection_change
        self._client: BleakClient | None = None
        self._authenticated = asyncio.Event()
        self._auth_rejected = asyncio.Event()
        self._handshake_failed = asyncio.Event()
        self._connect_lock = asyncio.Lock()
        self._poll_task: asyncio.Task | None = None
        self._background_tasks: set[asyncio.Task] = set()
        self._model = ""
        self._serial = ""
        self.data: dict[str, Any] = {}
        # Handshake state machine: auth frames are only honoured while a
        # handshake we started is in flight, and each challenge is
        # answered at most once. Stray/replayed frames from the BLE peer
        # must not authenticate us or trigger repeated writes.
        self._handshake_active = False
        self._challenge_answered = False

    def __repr__(self) -> str:
        # Never include the token (or serial) in reprs that may end up in logs.
        return f"KleverBike(authenticated={self.is_authenticated})"

    @property
    def is_authenticated(self) -> bool:
        return self._authenticated.is_set()

    async def async_connect(self, device: BLEDevice) -> None:
        """Connect and run the handshake (serialized against disconnect)."""
        async with self._connect_lock:
            await self._async_connect_locked(device)

    async def _async_connect_locked(self, device: BLEDevice) -> None:
        """Connect and run the handshake.

        Raises KleverAuthError on an E0 rejection (fast, no 15 s timeout),
        ConnectionError on handshake timeout, and propagates BLE errors.
        The coordinator decides how to react to each.
        """
        if self.is_authenticated:
            return

        self._authenticated.clear()
        self._auth_rejected.clear()
        self._handshake_failed.clear()
        self._model = ""
        self._serial = ""
        self._challenge_answered = False
        self._handshake_active = True
        try:
            self._client = await establish_connection(
                BleakClient,
                device,
                self.address,
                disconnected_callback=self._handle_disconnect,
                max_attempts=2,
            )
            await self._client.start_notify(TX_UUID, self._handle_notify)
            await asyncio.sleep(0.1)
            await self._send(build_start_auth(self._token), raise_on_error=True)
            await self._wait_for_auth()
        except KleverAuthError:
            await self._async_disconnect_locked()
            raise
        except TimeoutError as err:
            await self._async_disconnect_locked()
            raise ConnectionError("Handshake time-out") from err
        except BaseException:
            # Never leak a half-open BLE connection on failure/cancel.
            await self._async_disconnect_locked()
            raise
        finally:
            self._handshake_active = False

        self._poll_task = asyncio.create_task(self._poll_loop())
        self._on_connection_change(True)

    async def _wait_for_auth(self) -> None:
        """Wait for auth success, E0 rejection, or timeout, whichever is first."""
        auth_task = asyncio.ensure_future(self._authenticated.wait())
        reject_task = asyncio.ensure_future(self._auth_rejected.wait())
        failed_task = asyncio.ensure_future(self._handshake_failed.wait())
        try:
            done, _pending = await asyncio.wait(
                {auth_task, reject_task, failed_task},
                timeout=AUTH_TIMEOUT,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            for task in (auth_task, reject_task, failed_task):
                task.cancel()
        if reject_task in done and not self._authenticated.is_set():
            raise KleverAuthError("Bike rejected authentication (E0)")
        if failed_task in done and not self._authenticated.is_set():
            raise ConnectionError("Handshake write failed")
        if not done:
            raise TimeoutError

    async def async_disconnect(self) -> None:
        async with self._connect_lock:
            await self._async_disconnect_locked()

    async def _async_disconnect_locked(self) -> None:
        poll_task, self._poll_task = self._poll_task, None
        if poll_task and poll_task is not asyncio.current_task():
            poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await poll_task
        for task in list(self._background_tasks):
            task.cancel()
        self._background_tasks.clear()
        if self._client and self._client.is_connected:
            try:
                await self._client.disconnect()
            except Exception as err:
                _LOGGER.debug("Disconnect failed (%s)", type(err).__name__)
        self._authenticated.clear()
        self._client = None

    async def _send(self, payload: bytes, *, raise_on_error: bool = False) -> None:
        if self._client is None or not self._client.is_connected:
            if raise_on_error:
                raise ConnectionError("Not connected")
            return
        client = self._client
        try:
            await client.write_gatt_char(RX_UUID, payload, response=True)
        except Exception as err:
            # Type only: the error text may embed the written payload,
            # which during the handshake contains the pairing token.
            # Catch broadly (not just BleakError): proxy/transport layers
            # raise other types, and an uncaught error in a background
            # task would be logged with its message by asyncio.
            _LOGGER.debug("Write failed (%s)", type(err).__name__)
            if raise_on_error:
                raise ConnectionError("Write failed") from None

    async def _send_challenge_response(self, frame: bytes) -> None:
        try:
            await self._send(
                build_challenge_response(frame, self._token), raise_on_error=True
            )
        except (ConnectionError, ValueError) as err:
            _LOGGER.debug("Challenge response failed (%s)", type(err).__name__)
            self._handshake_failed.set()

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _poll_loop(self) -> None:
        try:
            while True:
                if self._client is None or not self._client.is_connected:
                    # Disconnect callback missed: don't stay "authenticated".
                    self._authenticated.clear()
                    self._on_connection_change(False)
                    return
                await self._send(DATA_REQUEST)
                await asyncio.sleep(POLL_INTERVAL)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            _LOGGER.debug("Poll loop stopped (%s)", type(err).__name__)
            self._authenticated.clear()
            self._on_connection_change(False)

    def _handle_notify(self, _sender: Any, data: bytearray) -> None:
        frame = bytes(data)
        if len(frame) < 2:
            return
        b0, b1 = frame[0], frame[1]

        if (
            b0 == 0xD0
            and len(frame) >= 18
            and self._handshake_active
            and not self._challenge_answered
            and not self.is_authenticated
        ):
            self._challenge_answered = True
            _LOGGER.debug("Challenge received, computing response")
            self._spawn(self._send_challenge_response(frame))

        elif b0 == 0xE0 and self._handshake_active and not self.is_authenticated:
            # No token material in the log; the coordinator turns this into
            # a reauth prompt via KleverAuthError.
            _LOGGER.debug("Bike rejected authentication (E0 %02X)", b1)
            self._auth_rejected.set()

        elif (
            b0 == 0xC0
            and b1 in (0x91, 0x06)
            and self._handshake_active
            and not self.is_authenticated
        ):
            # Only a handshake we started can authenticate us, and only
            # once: repeated auth-ok frames must not spawn repeated
            # bike-info writes.
            _LOGGER.debug("Authentication succeeded")
            self._authenticated.set()
            self._spawn(self._send(BIKE_INFO_REQUEST))

        elif b0 == 0x92 and b1 == 0x81 and len(frame) >= 14 and self.is_authenticated:
            self._model = printable(frame[2:14]).strip()
            self._serial = printable(frame[14:]).strip()

        elif b0 == 0x46 and b1 == 0x01 and len(frame) >= 8 and self.is_authenticated:
            suffix = printable(frame[2:8]).strip()
            # The info request runs on every connect; don't keep appending
            # the same serial suffix on reconnects/repeated frames.
            if suffix and not self._serial.endswith(suffix):
                self._serial += suffix

        elif b0 == 0xD2 and b1 == 0x83 and self.is_authenticated:
            # Data before authentication is ignored: it must not feed
            # sensors or the persistent total-distance tracker.
            try:
                parsed = parse_data(frame[2:])
            except ValueError as err:
                _LOGGER.debug("Skipping data frame: %s", err)
                return
            self.data = {**parsed, "model": self._model, "serial": self._serial}
            self._on_data(self.data)

    def _handle_disconnect(self, _client: BleakClient) -> None:
        _LOGGER.info("Connection with bike lost, waiting for next range")
        was_authenticated = self.is_authenticated
        self._authenticated.clear()
        if self._handshake_active and not was_authenticated:
            # Don't wait out the full auth timeout for a dead link.
            self._handshake_failed.set()
        if self._poll_task:
            self._poll_task.cancel()
            self._poll_task = None
        for task in list(self._background_tasks):
            task.cancel()
        self._client = None
        self._on_connection_change(False)
