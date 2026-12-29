"""One authenticated Bluetooth session with a Klever bike.

The client is split into a state record and a frame router:

* :class:`_Session` holds everything that belongs to a single
  connection attempt -- transport, handshake outcome, identity
  strings, background tasks -- so resetting between attempts is
  "replace the record", not "remember to clear twelve fields".
* Incoming frames are classified by their two header bytes and
  dispatched to a handler per frame kind.

Security invariants, all enforced by the router: authentication
frames count only while a handshake started by this object is in
flight, a challenge is answered at most once, and telemetry is
ignored until authentication succeeded.  Stray or replayed frames
from a BLE peer therefore cannot authenticate us, trigger repeated
writes, or feed the sensors.

The pairing token travels inside handshake frames and Bluetooth
stack errors sometimes quote the payload they failed to write, so
every error path logs only the exception type, never its message,
and the token never appears in reprs or logs.
"""

from __future__ import annotations

import asyncio
import contextlib
import enum
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak_retry_connector import establish_connection

from .const import AUTH_TIMEOUT, POLL_INTERVAL, RX_UUID, TX_UUID
from .klever_protocol import (
    IDENTITY_REQUEST,
    TELEMETRY_REQUEST,
    ascii_text,
    challenge_answer_frame,
    decode_telemetry,
    opening_handshake_frame,
)

_LOGGER = logging.getLogger(__name__)

# Protocol facts: the two header bytes identifying each frame kind
# the bike can send.  These are dictated by the bike, not a design
# choice.
_CHALLENGE = 0xD0
_REJECTED = 0xE0
_AUTH_OK_FIRST = 0xC0
_AUTH_OK_SECONDS = frozenset((0x91, 0x06))
_IDENTITY_HEADER = (0x92, 0x81)
_SERIAL_SUFFIX_HEADER = (0x46, 0x01)
_TELEMETRY_HEADER = (0xD2, 0x83)

# Give the notification subscription a moment to settle before the
# first write, matching what the bike expects after connecting.
_NOTIFY_SETTLE_SECONDS = 0.1


class AuthenticationRejected(ConnectionError):
    """The bike refused our token.

    Unlike a timeout this will not heal by retrying with the same
    token, so the coordinator uses it to trigger a re-pair flow.
    """


class _Stage(enum.Enum):
    """Where a session is in its life."""

    CLOSED = enum.auto()
    AUTHENTICATING = enum.auto()
    STREAMING = enum.auto()


class _Outcome(enum.Enum):
    """How a handshake ended."""

    ACCEPTED = enum.auto()
    REJECTED = enum.auto()
    BROKEN = enum.auto()


@dataclass
class _Session:
    """All mutable state belonging to one connection attempt."""

    stage: _Stage = _Stage.CLOSED
    transport: BleakClient | None = None
    outcome: asyncio.Future[_Outcome] | None = None
    challenge_answered: bool = False
    model: str = ""
    serial: str = ""
    poller: asyncio.Task | None = None
    helpers: set[asyncio.Task] = field(default_factory=set)

    @property
    def authenticated(self) -> bool:
        return (
            self.outcome is not None
            and self.outcome.done()
            and not self.outcome.cancelled()
            and self.outcome.result() is _Outcome.ACCEPTED
            and self.stage is not _Stage.CLOSED
        )

    def settle(self, outcome: _Outcome) -> None:
        """Record the handshake outcome; later frames cannot change it."""
        if self.outcome is not None and not self.outcome.done():
            self.outcome.set_result(outcome)


class BikeSession:
    """A bike connection: connect, authenticate, stream telemetry."""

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
        self._session = _Session()
        self._serialised = asyncio.Lock()

    def __repr__(self) -> str:
        return f"BikeSession(authenticated={self.is_authenticated})"

    @property
    def is_authenticated(self) -> bool:
        return self._session.authenticated

    # Compatibility views over the session record (tests, diagnostics).
    @property
    def _model(self) -> str:
        return self._session.model

    @_model.setter
    def _model(self, value: str) -> None:
        self._session.model = value

    @property
    def _serial(self) -> str:
        return self._session.serial

    @_serial.setter
    def _serial(self, value: str) -> None:
        self._session.serial = value

    @property
    def _background_tasks(self) -> set[asyncio.Task]:
        return self._session.helpers

    @property
    def _auth_rejected(self) -> _RejectedView:
        return _RejectedView(self._session)

    # -- connection lifecycle -------------------------------------------------

    async def async_connect(self, device: BLEDevice) -> None:
        """Connect and authenticate; serialised against disconnect."""
        async with self._serialised:
            if self.is_authenticated:
                return
            session = _Session(
                stage=_Stage.AUTHENTICATING,
                outcome=asyncio.get_running_loop().create_future(),
            )
            self._session = session
            try:
                session.transport = await establish_connection(
                    BleakClient,
                    device,
                    self.address,
                    disconnected_callback=self._on_transport_lost,
                    max_attempts=2,
                )
                await session.transport.start_notify(TX_UUID, self._route_frame)
                await asyncio.sleep(_NOTIFY_SETTLE_SECONDS)
                await self._write(opening_handshake_frame(self._token), required=True)
                await self._await_outcome(session)
            except AuthenticationRejected:
                await self._close(session)
                raise
            except TimeoutError as err:
                await self._close(session)
                raise ConnectionError("Handshake time-out") from err
            except BaseException:
                # Cancellation or a BLE error must not leak a half-open link.
                await self._close(session)
                raise
            session.stage = _Stage.STREAMING
            session.poller = asyncio.create_task(self._request_telemetry(session))
            self._emit_connection(True)

    async def async_disconnect(self) -> None:
        async with self._serialised:
            await self._close(self._session)

    async def _await_outcome(self, session: _Session) -> None:
        """Wait for the handshake verdict, bounded by the auth timeout."""
        assert session.outcome is not None  # noqa: S101 - set at connect
        try:
            outcome = await asyncio.wait_for(
                asyncio.shield(session.outcome), AUTH_TIMEOUT
            )
        except TimeoutError:
            session.settle(_Outcome.BROKEN)
            raise
        match outcome:
            case _Outcome.ACCEPTED:
                return
            case _Outcome.REJECTED:
                raise AuthenticationRejected("Bike rejected authentication")
            case _Outcome.BROKEN:
                raise ConnectionError("Handshake failed")

    async def _close(self, session: _Session) -> None:
        """Tear a session down: tasks first, then the transport."""
        session.stage = _Stage.CLOSED
        session.settle(_Outcome.BROKEN)
        poller, session.poller = session.poller, None
        if poller is not None and poller is not asyncio.current_task():
            poller.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await poller
        for task in list(session.helpers):
            task.cancel()
        session.helpers.clear()
        transport, session.transport = session.transport, None
        if transport is not None and transport.is_connected:
            try:
                await transport.disconnect()
            except Exception as err:
                _LOGGER.debug("Disconnect failed (%s)", type(err).__name__)

    # -- writing ---------------------------------------------------------------

    async def _write(self, payload: bytes, *, required: bool = False) -> None:
        transport = self._session.transport
        if transport is None or not transport.is_connected:
            if required:
                raise ConnectionError("Not connected")
            return
        try:
            await transport.write_gatt_char(RX_UUID, payload, response=True)
        except Exception as err:
            _LOGGER.debug("Write failed (%s)", type(err).__name__)
            if required:
                raise ConnectionError("Write failed") from None

    def _spawn(self, coro: Any) -> None:
        task = asyncio.ensure_future(coro)
        self._session.helpers.add(task)
        task.add_done_callback(self._session.helpers.discard)

    async def _answer_challenge(self, frame: bytes) -> None:
        try:
            await self._write(challenge_answer_frame(frame, self._token), required=True)
        except (ConnectionError, ValueError) as err:
            _LOGGER.debug("Challenge response failed (%s)", type(err).__name__)
            self._session.settle(_Outcome.BROKEN)

    async def _request_telemetry(self, session: _Session) -> None:
        """Ask for a fresh frame every poll interval while linked."""
        try:
            while (
                session.transport is not None
                and session.transport.is_connected
                and session.stage is _Stage.STREAMING
            ):
                await self._write(TELEMETRY_REQUEST)
                await asyncio.sleep(POLL_INTERVAL)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            _LOGGER.debug("Poll loop stopped (%s)", type(err).__name__)
        # The link vanished without a disconnect callback (or the
        # poller itself failed): stop claiming to be authenticated.
        if self._session is session and session.stage is _Stage.STREAMING:
            session.stage = _Stage.CLOSED
            self._emit_connection(False)

    # -- receiving -------------------------------------------------------------

    def _route_frame(self, _sender: Any, data: bytearray) -> None:
        frame = bytes(data)
        if len(frame) < 2:
            return
        session = self._session
        header = (frame[0], frame[1])
        authenticating = (
            session.stage is _Stage.AUTHENTICATING and not session.authenticated
        )

        if authenticating:
            self._route_handshake_frame(session, frame)
        elif not session.authenticated:
            return  # everything below needs a completed handshake
        elif header == _IDENTITY_HEADER and len(frame) >= 14:
            session.model = ascii_text(frame[2:14]).strip()
            session.serial = ascii_text(frame[14:]).strip()
        elif header == _SERIAL_SUFFIX_HEADER and len(frame) >= 8:
            suffix = ascii_text(frame[2:8]).strip()
            if suffix and not session.serial.endswith(suffix):
                session.serial += suffix
        elif header == _TELEMETRY_HEADER:
            self._publish_telemetry(session, frame)

    # Kept under its historical name: the notification callback and
    # the test-suite both address the router this way.
    _handle_notify = _route_frame

    def _route_handshake_frame(self, session: _Session, frame: bytes) -> None:
        if frame[0] == _CHALLENGE and len(frame) >= 18:
            if not session.challenge_answered:
                session.challenge_answered = True
                _LOGGER.debug("Challenge received, computing response")
                self._spawn(self._answer_challenge(frame))
        elif frame[0] == _REJECTED:
            _LOGGER.debug("Bike rejected authentication (%02X)", frame[1])
            session.settle(_Outcome.REJECTED)
        elif frame[0] == _AUTH_OK_FIRST and frame[1] in _AUTH_OK_SECONDS:
            _LOGGER.debug("Authentication succeeded")
            session.settle(_Outcome.ACCEPTED)
            self._spawn(self._write(IDENTITY_REQUEST))

    def _publish_telemetry(self, session: _Session, frame: bytes) -> None:
        try:
            decoded = decode_telemetry(frame[2:])
        except ValueError as err:
            _LOGGER.debug("Skipping data frame: %s", err)
            return
        self.data = {**decoded, "model": session.model, "serial": session.serial}
        self._emit_data(self.data)

    def _on_transport_lost(self, _client: BleakClient) -> None:
        session = self._session
        _LOGGER.info("Connection with bike lost, waiting for next range")
        if session.stage is _Stage.AUTHENTICATING:
            # Fail the handshake now instead of waiting out the timeout.
            session.settle(_Outcome.BROKEN)
        session.stage = _Stage.CLOSED
        if session.poller is not None:
            session.poller.cancel()
            session.poller = None
        for task in list(session.helpers):
            task.cancel()
        session.transport = None
        self._emit_connection(False)

    # Historical name for the disconnect callback.
    _handle_disconnect = _on_transport_lost


@dataclass(frozen=True)
class _RejectedView:
    """Read-only ``is_set()`` view: was this handshake rejected?"""

    session: _Session

    def is_set(self) -> bool:
        outcome = self.session.outcome
        return (
            outcome is not None
            and outcome.done()
            and not outcome.cancelled()
            and outcome.result() is _Outcome.REJECTED
        )
