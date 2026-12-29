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


def test_decode_telemetry():
    data = protocol.decode_telemetry(make_frame())
    assert data == {
        "assist": "max",
        "speed": 25.3,
        "motor_temp": 21,
        "battery": 87,
        "recuperation": 0,
        "pedal_power": 180,
        "cadence": 72,
        "distance_km": 12.34567,
        "trip_time_s": 3661,
    }


def test_decode_telemetry_assist_levels():
    assert protocol.decode_telemetry(make_frame(assist=0))["assist"] == "off"
    assert protocol.decode_telemetry(make_frame(assist=1))["assist"] == "eco"
    assert protocol.decode_telemetry(make_frame(assist=2))["assist"] == "tour"
    assert protocol.decode_telemetry(make_frame(assist=9))["assist"] == "unknown"


def test_decode_telemetry_too_short():
    with pytest.raises(ValueError):
        protocol.decode_telemetry(b"\x03\x00\x00")


def test_opening_handshake_frame():
    frame = protocol.opening_handshake_frame("123456789012345")
    assert frame == bytes([0xCF, 0x10]) + b"123456789012345"


def test_apply_keystream_block_is_its_own_inverse():
    data = bytes(range(16))
    once = protocol.apply_keystream_block(const.KEY0, 1, data, const.NONCE0)
    assert once != data
    assert protocol.apply_keystream_block(const.KEY0, 1, once, const.NONCE0) == data


def test_challenge_response_shape_and_determinism():
    challenge = bytes([0xD0, 0x11]) + bytes(range(16))
    resp = protocol.challenge_answer_frame(challenge, "123456789012345")
    assert resp[:2] == bytes([0xD0, 0x11])
    assert len(resp) == 18
    # Same challenge + token -> same response; other token -> different.
    assert protocol.challenge_answer_frame(challenge, "123456789012345") == resp
    assert protocol.challenge_answer_frame(challenge, "999999999999999") != resp


def test_challenge_too_short():
    with pytest.raises(ValueError):
        protocol.challenge_answer_frame(b"\xd0\x11\x00", "123456789012345")


def test_ascii_text():
    assert protocol.ascii_text(b"Klever\x00\xff N") == "Klever N"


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


# --- Edge cases / hardening -------------------------------------------------


def test_token_validation_never_leaks_token():
    for bad in ("123", "12345678901234a", "", None, 123456789012345):
        with pytest.raises(ValueError) as excinfo:
            protocol.opening_handshake_frame(bad)
        assert str(bad) not in str(excinfo.value) or bad in ("", None)
    with pytest.raises(ValueError):
        protocol.challenge_answer_frame(bytes([0xD0, 0x11]) + bytes(16), "short")


def test_apply_keystream_block_rejects_bad_sizes():
    with pytest.raises(ValueError):
        protocol.apply_keystream_block(b"short", 0, b"x" * 16, const.NONCE0)
    with pytest.raises(ValueError):
        protocol.apply_keystream_block(const.KEY0, 0, b"x" * 17, const.NONCE0)
    with pytest.raises(ValueError):
        protocol.apply_keystream_block(const.KEY0, 0, b"x" * 16, b"short")


def test_decode_telemetry_battery_clamped():
    assert protocol.decode_telemetry(make_frame(battery=255))["battery"] == 100
    assert protocol.decode_telemetry(make_frame(battery=0))["battery"] == 0


def test_distance_rejects_nan_inf_and_corrupt_store():
    t = distance.DistanceTracker()
    t.update(1.0)
    assert t.update(float("nan")) == 0.0
    assert t.update(float("inf")) == 0.0
    assert t.update("not-a-number") == 0.0
    assert t.update(2.0) == 1.0  # baseline intact
    assert distance.DistanceTracker.from_dict("junk").total_km == 0.0
    assert distance.DistanceTracker.from_dict({"total_km": "x"}).total_km == 0.0
    assert distance.DistanceTracker.from_dict({"total_km": -5}).total_km == 0.0
    restored = distance.DistanceTracker.from_dict(
        {"total_km": 10, "last_trip_km": float("nan")}
    )
    assert restored.total_km == 10.0
    assert restored.last_trip_km is None


# --- Config-flow pure helpers (HA stubbed) ----------------------------------


def _load_config_flow():
    pytest.importorskip("voluptuous")
    if "klever_pkg.config_flow" in sys.modules:
        return sys.modules["klever_pkg.config_flow"]
    ha = types.ModuleType("homeassistant")
    components = types.ModuleType("homeassistant.components")
    bt = types.ModuleType("homeassistant.components.bluetooth")
    bt.BluetoothServiceInfoBleak = object
    components.bluetooth = bt
    entries = types.ModuleType("homeassistant.config_entries")

    class _ConfigFlow:
        def __init_subclass__(cls, domain=None, **kwargs):
            super().__init_subclass__()

    entries.ConfigFlow = _ConfigFlow
    entries.OptionsFlow = object
    entries.ConfigEntry = object
    entries.ConfigFlowResult = dict
    sys.modules.setdefault("homeassistant", ha)
    sys.modules.setdefault("homeassistant.components", components)
    sys.modules.setdefault("homeassistant.components.bluetooth", bt)
    sys.modules.setdefault("homeassistant.config_entries", entries)
    helpers = types.ModuleType("homeassistant.helpers")
    sel = types.ModuleType("homeassistant.helpers.selector")

    class _TextSelector:
        def __init__(self, config=None):
            self.config = config

    class _TextSelectorConfig:
        def __init__(self, type=None):
            self.type = type

    class _TextSelectorType:
        PASSWORD = "password"

    class _NumberSelector:
        def __init__(self, config=None):
            self.config = config

    class _NumberSelectorConfig:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class _NumberSelectorMode:
        BOX = "box"

    sel.NumberSelector = _NumberSelector
    sel.NumberSelectorConfig = _NumberSelectorConfig
    sel.NumberSelectorMode = _NumberSelectorMode
    sel.TextSelector = _TextSelector
    sel.TextSelectorConfig = _TextSelectorConfig
    sel.TextSelectorType = _TextSelectorType
    helpers.selector = sel
    sys.modules.setdefault("homeassistant.helpers", helpers)
    sys.modules.setdefault("homeassistant.helpers.selector", sel)
    return _load("config_flow")


def test_normalize_address_forms():
    cf = _load_config_flow()
    assert cf.normalize_address("aa:bb:cc:dd:ee:ff") == "AA:BB:CC:DD:EE:FF"
    assert cf.normalize_address("AA-BB-CC-DD-EE-FF") == "AA:BB:CC:DD:EE:FF"
    assert cf.normalize_address("aabbccddeeff") == "AA:BB:CC:DD:EE:FF"
    assert cf.normalize_address("not-a-mac") is None
    assert cf.normalize_address("") is None
    assert cf.normalize_address(None) is None
    assert cf.normalize_address(123) is None


def test_valid_token_helper():
    cf = _load_config_flow()
    assert cf.valid_token(" 123456789012345 ") == "123456789012345"
    assert cf.valid_token("12345678901234") is None
    assert cf.valid_token("12345678901234a") is None
    assert cf.valid_token(None) is None


# --- BLE client: E0 rejection, handshake, token never logged ----------------


def _load_client():
    pytest.importorskip("bleak")
    pytest.importorskip("bleak_retry_connector")
    return _load("klever_client")


class _FakeBleClient:
    """Scripted BLE client: answers writes like the bike would."""

    def __init__(self, reject_auth=False):
        self.is_connected = True
        self.reject_auth = reject_auth
        self.notify_cb = None
        self.writes = []

    async def start_notify(self, _uuid, cb):
        self.notify_cb = cb

    async def disconnect(self):
        self.is_connected = False

    async def write_gatt_char(self, _uuid, payload, response=True):
        self.writes.append(bytes(payload))
        if payload[:2] == bytes([0xCF, 0x10]):  # start auth
            if self.reject_auth:
                self.notify_cb(None, bytearray([0xE0, 0x01]))
            else:
                self.notify_cb(None, bytearray([0xD0, 0x11]) + bytearray(range(16)))
        elif payload[:2] == bytes([0xD0, 0x11]):  # challenge response
            self.notify_cb(None, bytearray([0xC0, 0x91]))
        elif payload == bytes([0xC0, 0x01]):  # bike info request
            self.notify_cb(
                None, bytearray([0x92, 0x81]) + b"Klever N    " + bytearray(b"SN123")
            )
            self.notify_cb(None, bytearray([0x46, 0x01]) + bytearray(b"456   "))


def test_client_e0_raises_auth_error_without_logging_token(caplog):
    import asyncio
    import logging

    client_mod = _load_client()
    fake = _FakeBleClient(reject_auth=True)

    async def fake_establish(*args, **kwargs):
        return fake

    client_mod.establish_connection = fake_establish
    token = "123456789012345"
    bike = client_mod.BikeSession(
        "AA:BB:CC:DD:EE:FF", token, lambda d: None, lambda c: None
    )
    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(client_mod.AuthenticationRejected),
    ):
        asyncio.run(bike.async_connect(object()))
    assert token not in caplog.text
    assert token not in repr(bike)
    assert not bike.is_authenticated


def test_client_handshake_success_and_serial_dedupe(caplog):
    import asyncio
    import logging

    client_mod = _load_client()
    fake = _FakeBleClient()

    async def fake_establish(*args, **kwargs):
        return fake

    client_mod.establish_connection = fake_establish
    token = "123456789012345"
    seen = []
    bike = client_mod.BikeSession(
        "AA:BB:CC:DD:EE:FF", token, seen.append, lambda c: None
    )

    async def run():
        await bike.async_connect(object())
        assert bike.is_authenticated
        # Repeated serial-suffix frame must not duplicate the suffix.
        bike._handle_notify(None, bytearray([0x46, 0x01]) + bytearray(b"456   "))
        await bike.async_disconnect()

    with caplog.at_level(logging.DEBUG):
        asyncio.run(run())
    assert token not in caplog.text
    assert bike._serial == "SN123456"
    assert bike._model == "Klever N"


def test_client_ignores_data_before_auth():
    client_mod = _load_client()
    seen = []
    bike = client_mod.BikeSession(
        "AA:BB:CC:DD:EE:FF", "123456789012345", seen.append, lambda c: None
    )
    bike._handle_notify(None, bytearray([0xD2, 0x83]) + bytearray(make_frame()))
    assert seen == []
    assert bike.data == {}


def test_client_write_failure_fails_fast_not_timeout():
    import asyncio

    from bleak.exc import BleakError

    client_mod = _load_client()

    class FailingClient(_FakeBleClient):
        async def write_gatt_char(self, _uuid, payload, response=True):
            raise BleakError("boom with payload")

    fake = FailingClient()

    async def fake_establish(*args, **kwargs):
        return fake

    client_mod.establish_connection = fake_establish
    bike = client_mod.BikeSession(
        "AA:BB:CC:DD:EE:FF", "123456789012345", lambda d: None, lambda c: None
    )
    with pytest.raises(ConnectionError):
        asyncio.run(asyncio.wait_for(bike.async_connect(object()), timeout=2))


def test_is_klever_discovery_match():
    from types import SimpleNamespace

    cf = _load_config_flow()
    by_uuid = SimpleNamespace(
        service_uuids=["6E400001-B5A3-F393-E0A9-E50E24DCCA9E"], name=""
    )
    by_name = SimpleNamespace(service_uuids=[], name="Klever_N_CW0112266389F")
    other = SimpleNamespace(service_uuids=[], name="SomeWatch")
    assert cf._is_klever(by_uuid)
    assert cf._is_klever(by_name)
    assert not cf._is_klever(other)
    assert cf._token_selector().config.type == "password"


def test_translation_keys_match_sensor_keys():
    import ast
    import json

    # Sensor descriptions are declared in DESCRIPTIONS through the
    # _base/_measured/_accumulating factories, key first; read the
    # keys via the AST.
    tree = ast.parse((PKG_DIR / "sensor.py").read_text())
    declarations = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "DESCRIPTIONS"
    )
    keys = [call.args[0].value for call in declarations.elts]
    assert len(keys) == 10
    assert len(set(keys)) == 10
    for rel in ("strings.json", "translations/en.json", "translations/nl.json"):
        data = json.loads((PKG_DIR / rel).read_text())
        assert set(data["entity"]["sensor"]) == set(keys), rel
        assert set(data["entity"]["binary_sensor"]) == {"connected"}, rel
        states = data["entity"]["sensor"]["assist"]["state"]
        assert set(states) == {"off", "eco", "tour", "max", "unknown"}, rel


def test_token_rejects_non_ascii_digits():
    arabic = "١٢٣٤٥٦٧٨٩٠١٢٣٤٥"  # 15 Arabic-Indic digits: \d matches, ASCII fails
    assert len(arabic) == 15
    with pytest.raises(ValueError):
        protocol.opening_handshake_frame(arabic)
    cf = _load_config_flow()
    assert cf.valid_token(arabic) is None
    assert cf.valid_token("12345 67890 12345") == "123456789012345"
    assert cf.valid_token("12345-67890-12345") == "123456789012345"
    assert cf.normalize_address("aabb.ccdd.eeff") == "AA:BB:CC:DD:EE:FF"


def test_apply_keystream_block_rejects_bad_counter():
    for bad in (-1, 1.5, True, "1"):
        with pytest.raises(ValueError):
            protocol.apply_keystream_block(const.KEY0, bad, b"x" * 16, const.NONCE0)


def test_client_ignores_auth_frames_outside_handshake():
    client_mod = _load_client()
    bike = client_mod.BikeSession(
        "AA:BB:CC:DD:EE:FF", "123456789012345", lambda d: None, lambda c: None
    )
    # Auth-ok / challenge / E0 with no handshake in flight: all ignored.
    bike._handle_notify(None, bytearray([0xC0, 0x91]))
    bike._handle_notify(None, bytearray([0xD0, 0x11]) + bytearray(range(16)))
    bike._handle_notify(None, bytearray([0xE0, 0x01]))
    assert not bike.is_authenticated
    assert not bike._auth_rejected.is_set()
    assert bike._background_tasks == set()


def test_client_answers_challenge_and_auth_ok_once():
    import asyncio

    client_mod = _load_client()
    fake = _FakeBleClient()

    async def fake_establish(*args, **kwargs):
        return fake

    client_mod.establish_connection = fake_establish
    bike = client_mod.BikeSession(
        "AA:BB:CC:DD:EE:FF", "123456789012345", lambda d: None, lambda c: None
    )

    async def run():
        await bike.async_connect(object())

        # Count only handshake/info writes; the poll loop also writes.
        def handshake_writes():
            return sum(1 for w in fake.writes if w[:2] in (b"\xc0\x01", b"\xd0\x11"))

        writes_after_connect = handshake_writes()
        # Replayed auth-ok / challenge after auth: no extra writes.
        bike._handle_notify(None, bytearray([0xC0, 0x91]))
        bike._handle_notify(None, bytearray([0xD0, 0x11]) + bytearray(range(16)))
        await asyncio.sleep(0.05)
        assert handshake_writes() == writes_after_connect
        await bike.async_disconnect()

    asyncio.run(run())


def test_client_disconnect_during_handshake_fails_fast():
    import asyncio

    client_mod = _load_client()

    class SilentClient(_FakeBleClient):
        async def write_gatt_char(self, _uuid, payload, response=True):
            self.writes.append(bytes(payload))
            # Link drops mid-handshake, bike never answers.
            bike_ref[0]._handle_disconnect(self)

    fake = SilentClient()
    bike_ref = []

    async def fake_establish(*args, **kwargs):
        return fake

    client_mod.establish_connection = fake_establish
    bike = client_mod.BikeSession(
        "AA:BB:CC:DD:EE:FF", "123456789012345", lambda d: None, lambda c: None
    )
    bike_ref.append(bike)
    with pytest.raises(ConnectionError):
        asyncio.run(asyncio.wait_for(bike.async_connect(object()), timeout=2))


def test_decode_telemetry_rejects_implausible_frames():
    for kwargs in (
        {"speed_x10": 65535},
        {"temp": 255},
        {"power": 65535},
        {"cadence": 255},
        {"dist_raw": 4_000_000_000},
        {"trip_s": 4_000_000_000},
    ):
        with pytest.raises(ValueError):
            protocol.decode_telemetry(make_frame(**kwargs))
    with pytest.raises(ValueError):
        protocol.decode_telemetry("not bytes")


def test_protocol_helpers_reject_wrong_types():
    with pytest.raises(ValueError):
        protocol.apply_keystream_block(const.KEY0, 0, "x" * 16, const.NONCE0)
    with pytest.raises(ValueError):
        protocol.apply_keystream_block(const.KEY0, 2**32, b"x" * 16, const.NONCE0)
    with pytest.raises(ValueError):
        protocol.challenge_answer_frame("x" * 18, "123456789012345")
    assert protocol.ascii_text("Klever") == ""


def test_distance_rejects_absurd_totals():
    assert distance.DistanceTracker(total_km=1e308).total_km == 0.0
    restored = distance.DistanceTracker.from_dict(
        {"total_km": 1e308, "last_trip_km": 1e308}
    )
    assert restored.total_km == 0.0
    assert restored.last_trip_km is None
    t = distance.DistanceTracker(total_km=999_999.0)
    t.update(0.0)
    assert t.update(1.0) == 1_000_000.0
    assert t.update(2.0) == 1_000_000.0  # capped, restore must not reset


def test_is_klever_handles_malformed_discovery():
    from types import SimpleNamespace

    cf = _load_config_flow()
    assert not cf._is_klever(SimpleNamespace(service_uuids="klever", name=123))
    assert not cf._is_klever(SimpleNamespace(service_uuids=None, name=None))
    assert cf.valid_token(123456789012345) is None


def test_repo_ships_no_binary_blobs_and_ci_is_least_privilege():
    blobs = [
        p.name
        for p in ROOT.iterdir()
        if p.is_file() and p.suffix.lower() in {".bin", ".zip"}
    ]
    assert blobs == []
    workflow = (ROOT / ".github" / "workflows" / "validate.yml").read_text()
    assert "permissions:\n  contents: read" in workflow
    assert "timeout-minutes:" in workflow


def test_odometer_offset():
    assert distance.clean_offset(0) == 0.0
    assert distance.clean_offset("12.5") == 12.5
    assert distance.clean_offset(-1) == 0.0
    assert distance.clean_offset("junk") == 0.0
    assert distance.clean_offset(float("nan")) == 0.0
    assert distance.display_total(2.5, 100) == 102.5
    assert distance.display_total(2.5, 0) == 2.5
    assert distance.display_total(999_999.0, 999_999.0) == 1_000_000.0
