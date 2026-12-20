# Versie: 0.1.2
"""Klever BLE-protocol. Pure functies zonder Home Assistant-afhankelijkheden,
dus ze zijn los te testen."""

from __future__ import annotations

import re

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import KEY0, NONCE0

ASSIST_NAMES = ("N (Uit)", "Eco", "Tour", "Max")

DATA_REQUEST = bytes([0xC9, 0x03, 0x00, 0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09])
BIKE_INFO_REQUEST = bytes([0xC0, 0x01])


def _validate_token(token: str) -> bytes:
    """Return the token as ASCII bytes, rejecting anything but 15 digits.

    The error message must never contain the token itself.
    """
    if not isinstance(token, str) or not re.fullmatch(r"[0-9]{15}", token):
        raise ValueError("Pairing token must be exactly 15 digits")
    return token.encode("ascii")


def encrypt_step(key: bytes, counter: int, data: bytes, nonce: bytes) -> bytes:
    """AES-CTR-like step: keystream XOR data (as encryptStep in the sketch)."""
    if not isinstance(counter, int) or isinstance(counter, bool) or counter < 0:
        raise ValueError("Counter must be a non-negative integer")
    if len(key) != 16 or len(nonce) != 16:
        raise ValueError("Key and nonce must be 16 bytes")
    if len(data) > 16:
        # zip() below would silently truncate longer input.
        raise ValueError("Data must be at most 16 bytes")
    base = int.from_bytes(nonce[12:16], "big")
    block = nonce[:12] + ((base + counter) & 0xFFFFFFFF).to_bytes(4, "big")
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    keystream = encryptor.update(block) + encryptor.finalize()
    return bytes(k ^ d for k, d in zip(keystream, data, strict=False))


def build_start_auth(token: str) -> bytes:
    return bytes([0xCF, 0x10]) + _validate_token(token)


def build_challenge_response(challenge: bytes, token: str) -> bytes:
    if len(challenge) < 18:
        raise ValueError("Challenge te kort")
    cipher0 = challenge[2:18]
    padded = _validate_token(token).ljust(16, b"\x00")

    key1 = encrypt_step(KEY0, 0, padded, NONCE0)
    plain0 = encrypt_step(key1, 1, cipher0, NONCE0)
    cipher1 = encrypt_step(key1, 2, plain0, NONCE0)
    return bytes([0xD0, 0x11]) + cipher1


def parse_data(d: bytes) -> dict:
    """Parset de payload na het D2 83-prefix. Little-endian, zoals in de sketch."""
    if len(d) < 18:
        raise ValueError(f"Dataframe te kort ({len(d)} bytes)")
    assist = d[0]
    return {
        "assist": ASSIST_NAMES[assist] if assist < len(ASSIST_NAMES) else "Onbekend",
        "speed": int.from_bytes(d[1:3], "little") / 10,
        "motor_temp": d[3],
        # Clamp: a glitch byte must not show 255% in HA / statistics.
        "battery": min(d[4], 100),
        "recuperation": int.from_bytes(d[5:7], "little"),
        "pedal_power": int.from_bytes(d[7:9], "little"),
        "cadence": d[9],
        "distance_km": int.from_bytes(d[10:14], "little") / 100000,
        "trip_time_s": int.from_bytes(d[14:18], "little"),
    }


def printable(b: bytes) -> str:
    return "".join(chr(c) for c in b if 32 <= c <= 126)
