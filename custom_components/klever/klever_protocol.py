"""Wire-format codec for the bike's Bluetooth frames.

Pure byte manipulation with no Home Assistant imports, so the whole
module can be unit-tested in isolation.  What is reproduced here is
only what interoperability demands: frame layouts, header bytes and
the handshake arithmetic the bike checks.  The code expressing them
was written for this project.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import KEY0, NONCE0

ASSIST_LEVELS = ("off", "eco", "tour", "max")

# Requests we send to the bike (protocol facts, dictated by the bike).
TELEMETRY_REQUEST = bytes(
    (0xC9, 0x03, 0x00, 0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09)
)
IDENTITY_REQUEST = bytes((0xC0, 0x01))

_TOKEN_LENGTH = 15
_BLOCK = 16


@dataclass(frozen=True)
class _Ceilings:
    """Plausibility limits for one telemetry frame.

    A corrupted frame is dropped whole rather than letting a single
    absurd field poison long-term statistics.
    """

    speed_kmh: float = 120.0
    motor_temp_c: int = 150
    pedal_power_w: int = 3000
    cadence_rpm: int = 250
    trip_distance_km: float = 10000.0
    trip_time_s: int = 30 * 24 * 3600


_LIMITS = _Ceilings()
MAX_SPEED_KMH = _LIMITS.speed_kmh
MAX_MOTOR_TEMP_C = _LIMITS.motor_temp_c
MAX_PEDAL_POWER_W = _LIMITS.pedal_power_w
MAX_CADENCE_RPM = _LIMITS.cadence_rpm
MAX_TRIP_DISTANCE_KM = _LIMITS.trip_distance_km
MAX_TRIP_TIME_S = _LIMITS.trip_time_s

# Telemetry payload after the two header bytes, little-endian:
# assist u8, speed u16 (0.1 km/h), motor temp u8, battery u8,
# recuperation u16, pedal power u16, cadence u8,
# trip distance u32 (1e-5 km), trip time u32 (seconds).
_TELEMETRY_LAYOUT = struct.Struct("<BHBBHHBII")


def _checked_token(token: str) -> bytes:
    """Validate the pairing token without ever echoing it in an error."""
    if (
        not isinstance(token, str)
        or len(token) != _TOKEN_LENGTH
        or not token.isascii()
        or not token.isdigit()
    ):
        raise ValueError("Pairing token must be exactly 15 digits")
    return token.encode("ascii")


def _require_block(name: str, value: bytes) -> bytes:
    if not isinstance(value, (bytes, bytearray)) or len(value) != _BLOCK:
        raise ValueError(f"{name} must be {_BLOCK} bytes")
    return bytes(value)


def apply_keystream_block(key: bytes, counter: int, data: bytes, nonce: bytes) -> bytes:
    """XOR ``data`` with one AES keystream block (counter-mode style).

    The counter block is the nonce with its last four bytes advanced
    by ``counter``; encrypting that single block yields the
    keystream.  The operation is its own inverse.
    """
    if type(counter) is not int or not 0 <= counter <= 0xFFFFFFFF:
        raise ValueError("Counter must be a 32-bit non-negative integer")
    key = _require_block("Key", key)
    nonce = _require_block("Nonce", nonce)
    if not isinstance(data, (bytes, bytearray)) or len(data) > _BLOCK:
        raise ValueError(f"Data must be at most {_BLOCK} bytes")
    advanced_tail = (int.from_bytes(nonce[12:], "big") + counter) & 0xFFFFFFFF
    counter_block = nonce[:12] + advanced_tail.to_bytes(4, "big")
    # Encrypting one ECB block is exactly what the protocol specifies.
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()  # noqa: S305
    keystream = encryptor.update(counter_block) + encryptor.finalize()
    masked = int.from_bytes(keystream[: len(data)], "big") ^ int.from_bytes(data, "big")
    return masked.to_bytes(len(data), "big")


def opening_handshake_frame(token: str) -> bytes:
    """First handshake frame: header plus the token in clear."""
    return b"\xcf\x10" + _checked_token(token)


def challenge_answer_frame(challenge: bytes, token: str) -> bytes:
    """Answer the bike's challenge frame.

    A session key is derived from the padded token, the challenge
    payload is unmasked with it and the result is re-masked one
    counter step later; that ciphertext is the proof the bike
    checks.
    """
    if not isinstance(challenge, (bytes, bytearray)) or len(challenge) < 18:
        raise ValueError("Challenge frame too short")
    padded_token = _checked_token(token).ljust(_BLOCK, b"\x00")
    session_key = apply_keystream_block(KEY0, 0, padded_token, NONCE0)
    recovered = apply_keystream_block(session_key, 1, bytes(challenge[2:18]), NONCE0)
    answer = apply_keystream_block(session_key, 2, recovered, NONCE0)
    return b"\xd0\x11" + answer


def decode_telemetry(payload: bytes) -> dict:
    """Decode one telemetry payload (bytes after the two header bytes)."""
    if (
        not isinstance(payload, (bytes, bytearray))
        or len(payload) < _TELEMETRY_LAYOUT.size
    ):
        raise ValueError("Telemetry payload too short or not bytes")
    (
        assist_code,
        speed_tenths,
        motor_temp,
        battery,
        recuperation,
        pedal_power,
        cadence,
        distance_units,
        trip_seconds,
    ) = _TELEMETRY_LAYOUT.unpack_from(payload)
    values = {
        "assist": (
            ASSIST_LEVELS[assist_code]
            if assist_code < len(ASSIST_LEVELS)
            else "unknown"
        ),
        "speed": speed_tenths / 10,
        "motor_temp": motor_temp,
        "battery": min(battery, 100),
        "recuperation": recuperation,
        "pedal_power": pedal_power,
        "cadence": cadence,
        "distance_km": distance_units / 100000,
        "trip_time_s": trip_seconds,
    }
    ceilings = {
        "speed": _LIMITS.speed_kmh,
        "motor_temp": _LIMITS.motor_temp_c,
        "pedal_power": _LIMITS.pedal_power_w,
        "cadence": _LIMITS.cadence_rpm,
        "distance_km": _LIMITS.trip_distance_km,
        "trip_time_s": _LIMITS.trip_time_s,
    }
    if any(values[field] > ceiling for field, ceiling in ceilings.items()):
        raise ValueError("Implausible telemetry frame")
    return values


def ascii_text(raw: bytes) -> str:
    """Keep only printable ASCII, for model/serial strings from the bike."""
    if not isinstance(raw, (bytes, bytearray)):
        return ""
    return "".join(chr(byte) for byte in raw if 32 <= byte <= 126)
