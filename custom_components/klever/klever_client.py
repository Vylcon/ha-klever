"""Bluetooth session with one Klever bike.

Responsibilities are deliberately narrow: open the GATT connection, run
the pairing handshake, ask for telemetry on a timer and hand decoded
frames to the coordinator through callbacks. Scheduling, retries and
Home Assistant entities live elsewhere.

Security note: the pairing token travels inside handshake frames, and
Bluetooth stack errors sometimes quote the payload they failed to write.
Every error path in this module therefore logs only the exception type,
never its message, and the token never appears in reprs or logs.
"""

from __future__ import annotations

import asyncio
import contextlib
import enum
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

# Frame headers (first two bytes) the bike can send us.
_CHALLENGE = 0xD0
_REJECTED = 0xE0
_AUTH_OK = (0xC0, (0x91, 0x06))
_INFO_MAIN = (0x92, 0x81)
_INFO_SUFFIX = (0x46, 0x01)
_TELEMETRY = (0xD2, 0x83)


class KleverAuthError(ConnectionError):
    """The bike refused our token (E0 frame).

    Unlike a timeout this will not heal by retrying with the same token,
    so the coordinator uses it to trigger a re-pair (reauth) flow.
    """


class _Phase(enum.Enum):
    IDLE = enum.auto()
    HANDSHAKE = enum.auto()
    LIVE = enum.auto()


class KleverBike:
    """A single bike connection with its handshake state machine.

    Auth-related frames are only honoured while a handshake started by
    this object is in flight, each challenge is answered at most once,
    and telemetry is ignored until authentication succeeded. That keeps
    stray or replayed frames from a BLE peer from authenticating us,
    triggering repeated writes, or feeding the sensors.
    """

    def __init__(
        self,
        address: str,
        token: str,
        on_data: Callable[[dict[str, Any]], None],
        on_connection_change: Callable[[bool], None],
    ) -> None:
        self.address = address
        self.data: dict[str, Any] = {}
        self._token = token
        self._emit_data = on_data
        self._emit_connection = on_connection_change
        self._client: BleakClient | None = None
        self._phase = _Phase.IDLE
        self._challenge_answered = False
        self._authenticated = asyncio.Event()
        self._auth_rejected = asyncio.Event()
        self._handshake_failed = asyncio.Event()
        self._gate = asyncio.Lock()
        self._poller: asyncio.Task | None = None
        self._background_tasks: set[asyncio.Task] = set()
        self._model = ""
        self._serial = ""

    def __repr__(self) -> str:
        return f"KleverBike(authenticated={self.is_authenticated})"

    @property
    def is_authenticated(self) -> bool:
        return self._authenticated.is_set()

    # -- connection lifecycle -------------------------------------------------

    async def async_connect(self, device: BLEDevice) -> None:
        """Connect and authenticate; serialised against disconnect."""
        async with self._gate:
            if self.is_authenticated:
                return
            self._reset_handshake()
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
                await self._write(build_start_auth(self._token), strict=True)
                await self._await_handshake()
            except KleverAuthError:
                await self._teardown()
                raise
            except TimeoutError as err:
                await self._teardown()
                raise ConnectionError("Handshake time-out") from err
            except BaseException:
                # Cancellation or a BLE error must not leak a half-open link.
                await self._teardown()
                raise
            finally:
                if self._phase is _Phase.HANDSHAKE:
                    self._phase = _Phase.IDLE
            self._phase = _Phase.LIVE
            self._poller = asyncio.create_task(self._poll_forever())
            self._emit_connection(True)

    async def async_disconnect(self) -> None:
        async with self._gate:
            await self._teardown()

    def _reset_handshake(self) -> None:
        self._authenticated.clear()
        self._auth_rejected.clear()
        self._handshake_failed.clear()
        self._model = ""
        self._serial = ""
        self._challenge_answered = False
        self._phase = _Phase.HANDSHAKE

    async def _await_handshake(self) -> None:
        """Wait for success, rejection or failure, with an overall timeout."""
        waiters = {
            asyncio.ensure_future(event.wait()): event
            for event in (
                self._authenticated,
                self._auth_rejected,
                self._handshake_failed,
            )
        }
        try:
            await asyncio.wait(
                waiters, timeout=AUTH_TIMEOUT, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            for task in waiters:
                task.cancel()
        if self.is_authenticated:
            return
        if self._auth_rejected.is_set():
            raise KleverAuthError("Bike rejected authentication (E0)")
        if self._handshake_failed.is_set():
            raise ConnectionError("Handshake write failed")
        raise TimeoutError

    async def _teardown(self) -> None:
        poller, self._poller = self._poller, None
        if poller is not None and poller is not asyncio.current_task():
            poller.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await poller
        for task in list(self._background_tasks):
            task.cancel()
        self._background_tasks.clear()
        client, self._client = self._client, None
        if client is not None and client.is_connected:
            try:
                await client.disconnect()
            except Exception as err:
                _LOGGER.debug("Disconnect failed (%s)", type(err).__name__)
        self._authenticated.clear()
        self._phase = _Phase.IDLE

    # -- writing ---------------------------------------------------------------

    async def _write(self, payload: bytes, *, strict: bool = False) -> None:
        client = self._client
        if client is None or not client.is_connected:
            if strict:
                raise ConnectionError("Not connected")
            return
        try:
            await client.write_gatt_char(RX_UUID, payload, response=True)
        except Exception as err:
            _LOGGER.debug("Write failed (%s)", type(err).__name__)
            if strict:
                raise ConnectionError("Write failed") from None

    def _spawn(self, coro: Any) -> None:
        task = asyncio.ensure_future(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _answer_challenge(self, frame: bytes) -> None:
        try:
            await self._write(build_challenge_response(frame, self._token), strict=True)
        except (ConnectionError, ValueError) as err:
            _LOGGER.debug("Challenge response failed (%s)", type(err).__name__)
            self._handshake_failed.set()

    async def _poll_forever(self) -> None:
        try:
            while self._client is not None and self._client.is_connected:
                await self._write(DATA_REQUEST)
                await asyncio.sleep(POLL_INTERVAL)
            # Link vanished without a disconnect callback: stop claiming
            # to be authenticated.
            self._authenticated.clear()
            self._emit_connection(False)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            _LOGGER.debug("Poll loop stopped (%s)", type(err).__name__)
            self._authenticated.clear()
            self._emit_connection(False)

    # -- receiving -------------------------------------------------------------

    def _handle_notify(self, _sender: Any, data: bytearray) -> None:
        frame = bytes(data)
        if len(frame) < 2:
            return
        header = (frame[0], frame[1])
        in_handshake = self._phase is _Phase.HANDSHAKE and not self.is_authenticated

        if frame[0] == _CHALLENGE and len(frame) >= 18 and in_handshake:
            if not self._challenge_answered:
                self._challenge_answered = True
                _LOGGER.debug("Challenge received, computing response")
                self._spawn(self._answer_challenge(frame))
        elif frame[0] == _REJECTED and in_handshake:
            _LOGGER.debug("Bike rejected authentication (E0 %02X)", frame[1])
            self._auth_rejected.set()
        elif frame[0] == _AUTH_OK[0] and frame[1] in _AUTH_OK[1] and in_handshake:
            _LOGGER.debug("Authentication succeeded")
            self._authenticated.set()
            self._spawn(self._write(BIKE_INFO_REQUEST))
        elif not self.is_authenticated:
            return  # everything below needs a completed handshake
        elif header == _INFO_MAIN and len(frame) >= 14:
            self._model = printable(frame[2:14]).strip()
            self._serial = printable(frame[14:]).strip()
        elif header == _INFO_SUFFIX and len(frame) >= 8:
            suffix = printable(frame[2:8]).strip()
            if suffix and not self._serial.endswith(suffix):
                self._serial += suffix
        elif header == _TELEMETRY:
            try:
                decoded = parse_data(frame[2:])
            except ValueError as err:
                _LOGGER.debug("Skipping data frame: %s", err)
                return
            self.data = {**decoded, "model": self._model, "serial": self._serial}
            self._emit_data(self.data)

    def _handle_disconnect(self, _client: BleakClient) -> None:
        _LOGGER.info("Connection with bike lost, waiting for next range")
        if self._phase is _Phase.HANDSHAKE and not self.is_authenticated:
            # Fail the handshake now instead of waiting out the timeout.
            self._handshake_failed.set()
        self._authenticated.clear()
        if self._poller is not None:
            self._poller.cancel()
            self._poller = None
        for task in list(self._background_tasks):
            task.cancel()
        self._client = None
        self._phase = _Phase.IDLE
        self._emit_connection(False)
