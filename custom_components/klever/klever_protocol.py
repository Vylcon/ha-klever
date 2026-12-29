"""Encoding and decoding of Klever wire frames.

Pure byte manipulation with no Home Assistant imports, so the whole module
can be unit-tested in isolation. Frame layouts were determined by observing
the bike's Bluetooth traffic; only the layout is reproduced here.
"""

from __future__ import annotations

import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import KEY0, NONCE0

ASSIST_NAMES = ("off", "eco", "tour", "max")

# Requests we send to the bike.
DATA_REQUEST = bytes((0xC9, 0x03, 0x00, 0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09))
BIKE_INFO_REQUEST = bytes((0xC0, 0x01))

_TOKEN_LENGTH = 15

# Sanity ceilings for telemetry. A single corrupted frame must be dropped
# as a whole instead of writing an absurd value into long-term statistics.
_LIMITS = {
    "speed": 120.0,
    "motor_temp": 150,
    "pedal_power": 3000,
    "cadence": 250,
    "distance_km": 10000.0,
    "trip_time_s": 30 * 24 * 3600,
}
MAX_SPEED_KMH = _LIMITS["speed"]
MAX_MOTOR_TEMP_C = _LIMITS["motor_temp"]
MAX_PEDAL_POWER_W = _LIMITS["pedal_power"]
MAX_CADENCE_RPM = _LIMITS["cadence"]
MAX_TRIP_DISTANCE_KM = _LIMITS["distance_km"]
MAX_TRIP_TIME_S = _LIMITS["trip_time_s"]

# Telemetry payload after the D2 83 header, little-endian:
# assist u8, speed u16 (0.1 km/h), motor temp u8, battery u8,
# recuperation u16, pedal power u16, cadence u8,
# trip distance u32 (1e-5 km), trip time u32 (s).
_TELEMETRY = struct.Struct("<BHBBHHBII")


def _token_bytes(token: str) -> bytes:
    """Validate the pairing token without ever echoing it in an error."""
    if (
        not isinstance(token, str)
        or len(token) != _TOKEN_LENGTH
        or not token.isascii()
        or not token.isdigit()
    ):
        raise ValueError("Pairing token must be exactly 15 digits")
    return token.encode("ascii")


def encrypt_step(key: bytes, counter: int, data: bytes, nonce: bytes) -> bytes:
    """XOR ``data`` with one AES keystream block (counter-mode style).

    The counter block is the nonce with its last four bytes advanced by
    ``counter``; encrypting that single block yields the keystream. The
    operation is its own inverse.
    """
    if type(counter) is not int or not 0 <= counter <= 0xFFFFFFFF:
        raise ValueError("Counter must be a 32-bit non-negative integer")
    if not all(isinstance(part, (bytes, bytearray)) for part in (key, nonce, data)):
        raise ValueError("Key, nonce and data must be bytes")
    if len(key) != 16 or len(nonce) != 16:
        raise ValueError("Key and nonce must be 16 bytes")
    if len(data) > 16:
        raise ValueError("Data must be at most 16 bytes")
    tail = (int.from_bytes(nonce[12:], "big") + counter) & 0xFFFFFFFF
    block = bytes(nonce[:12]) + tail.to_bytes(4, "big")
    # One ECB block is exactly what the protocol specifies here.
    encryptor = Cipher(algorithms.AES(bytes(key)), modes.ECB()).encryptor()  # noqa: S305
    keystream = encryptor.update(block) + encryptor.finalize()
    return bytes(a ^ b for a, b in zip(keystream, data, strict=False))


def build_start_auth(token: str) -> bytes:
    """First handshake frame: header plus the token in clear."""
    return b"\xcf\x10" + _token_bytes(token)


def build_challenge_response(challenge: bytes, token: str) -> bytes:
    """Answer the bike's challenge frame.

    A session key is derived from the padded token, the challenge payload
    is decrypted with it and the result is re-encrypted one counter step
    later; that ciphertext is the proof the bike checks.
    """
    if not isinstance(challenge, (bytes, bytearray)) or len(challenge) < 18:
        raise ValueError("Challenge te kort")
    padded_token = _token_bytes(token).ljust(16, b"\x00")
    session_key = encrypt_step(KEY0, 0, padded_token, NONCE0)
    recovered = encrypt_step(session_key, 1, bytes(challenge[2:18]), NONCE0)
    answer = encrypt_step(session_key, 2, recovered, NONCE0)
    return b"\xd0\x11" + answer


def parse_data(payload: bytes) -> dict:
    """Decode one telemetry payload (the bytes after the D2 83 header)."""
    if not isinstance(payload, (bytes, bytearray)) or len(payload) < _TELEMETRY.size:
        raise ValueError("Dataframe te kort of geen bytes")
    assist, speed, temp, battery, recup, power, cadence, dist, trip = (
        _TELEMETRY.unpack_from(payload)
    )
    values = {
        "assist": ASSIST_NAMES[assist] if assist < len(ASSIST_NAMES) else "unknown",
        "speed": speed / 10,
        "motor_temp": temp,
        "battery": min(battery, 100),
        "recuperation": recup,
        "pedal_power": power,
        "cadence": cadence,
        "distance_km": dist / 100000,
        "trip_time_s": trip,
    }
    if any(values[field] > ceiling for field, ceiling in _LIMITS.items()):
        raise ValueError("Implausible data frame")
    return values


def printable(raw: bytes) -> str:
    """Keep only printable ASCII, for model/serial strings from the bike."""
    if not isinstance(raw, (bytes, bytearray)):
        return ""
    return bytes(byte for byte in raw if 32 <= byte <= 126).decode("ascii")
