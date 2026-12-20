"""Unit tests for the pure protocol + distance logic.

No Home Assistant needed: the modules under test are loaded directly
from file, bypassing the integration package __init__ (which imports HA).

Run with:  python -m pytest tests/   (needs: cryptography)
"""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "klever"


def _load(name: str):
    """Load a module from the integration dir under a stub package."""
    pkg = sys.modules.setdefault("klever_pkg", types.ModuleType("klever_pkg"))
    pkg.__path__ = [str(PKG_DIR)]
    full = f"klever_pkg.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, PKG_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


const = _load("const")
protocol = _load("klever_protocol")
distance = _load("distance")


def make_frame(
    assist=3,
    speed_x10=253,
    temp=21,
    battery=87,
    recup=0,
    power=180,
    cadence=72,
    dist_raw=1234567,
    trip_s=3661,
):
    payload = (
        bytes([assist])
        + speed_x10.to_bytes(2, "little")
        + bytes([temp, battery])
        + recup.to_bytes(2, "little")
        + power.to_bytes(2, "little")
        + bytes([cadence])
        + dist_raw.to_bytes(4, "little")
        + trip_s.to_bytes(4, "little")
    )
    assert len(payload) == 18
    return payload


def test_parse_data():
    data = protocol.parse_data(make_frame())
    assert data == {
        "assist": "Max",
        "speed": 25.3,
        "motor_temp": 21,
        "battery": 87,
        "recuperation": 0,
        "pedal_power": 180,
        "cadence": 72,
        "distance_km": 12.34567,
        "trip_time_s": 3661,
    }


def test_parse_data_assist_levels():
    assert protocol.parse_data(make_frame(assist=0))["assist"] == "N (Uit)"
    assert protocol.parse_data(make_frame(assist=1))["assist"] == "Eco"
    assert protocol.parse_data(make_frame(assist=2))["assist"] == "Tour"
    assert protocol.parse_data(make_frame(assist=9))["assist"] == "Onbekend"


def test_parse_data_too_short():
    with pytest.raises(ValueError):
        protocol.parse_data(b"\x03\x00\x00")


def test_build_start_auth():
    frame = protocol.build_start_auth("123456789012345")
    assert frame == bytes([0xCF, 0x10]) + b"123456789012345"


def test_encrypt_step_is_its_own_inverse():
    data = bytes(range(16))
    once = protocol.encrypt_step(const.KEY0, 1, data, const.NONCE0)
    assert once != data
    assert protocol.encrypt_step(const.KEY0, 1, once, const.NONCE0) == data


def test_challenge_response_shape_and_determinism():
    challenge = bytes([0xD0, 0x11]) + bytes(range(16))
    resp = protocol.build_challenge_response(challenge, "123456789012345")
    assert resp[:2] == bytes([0xD0, 0x11])
    assert len(resp) == 18
    # Same challenge + token -> same response; other token -> different.
    assert protocol.build_challenge_response(challenge, "123456789012345") == resp
    assert protocol.build_challenge_response(challenge, "999999999999999") != resp


def test_challenge_too_short():
    with pytest.raises(ValueError):
        protocol.build_challenge_response(b"\xd0\x11\x00", "123456789012345")


def test_printable():
    assert protocol.printable(b"Klever\x00\xff N") == "Klever N"


# --- DistanceTracker -------------------------------------------------------


def test_distance_baseline_then_accumulates():
    t = distance.DistanceTracker()
    assert t.update(5.0) == 0.0  # first reading is only a baseline
    assert t.update(5.5) == 0.5
    assert t.update(7.25) == 2.25


def test_distance_trip_reset():
    t = distance.DistanceTracker()
    t.update(0.0)
    assert t.update(12.0) == 12.0
    assert t.update(0.4) == 12.4  # new trip after reset
    assert t.update(3.4) == 15.4


def test_distance_ignores_glitches():
    t = distance.DistanceTracker()
    t.update(1.0)
    assert t.update(9999.0) == 0.0  # absurd jump ignored
    assert t.update(-1.0) == 0.0  # negative ignored
    assert t.update(1.5) == 0.5  # baseline intact after glitch


def test_distance_persistence_roundtrip():
    t = distance.DistanceTracker()
    t.update(2.0)
    t.update(4.5)
    restored = distance.DistanceTracker.from_dict(t.to_dict())
    assert restored.total_km == 2.5
    assert restored.update(5.0) == 3.0
    assert distance.DistanceTracker.from_dict(None).total_km == 0.0
