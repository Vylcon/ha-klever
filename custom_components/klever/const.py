"""Shared names and wire-level constants for the Klever integration.

The UUIDs and the two 16-byte protocol values below are interoperability
facts of the bike's Bluetooth protocol: every bike expects exactly these
bytes during the handshake, so they cannot be chosen freely.
"""

DOMAIN = "klever"
VERSION = "0.3.18"

# Config-entry keys.
CONF_ADDRESS = "address"
CONF_ODOMETER_OFFSET_KM = "odometer_offset_km"
CONF_TOKEN = "token"  # noqa: S105 - config key name, not a secret value

# Nordic UART-style GATT service exposed by the bike display.
SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
RX_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"  # we write here
TX_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # bike notifies here

# Fixed handshake material (same on all bikes, observed on the wire).
NONCE0 = bytes.fromhex("18b3d07e828de37b4b4ea4a45b855fc5")
KEY0 = bytes.fromhex("c3556342fba794def17e5ccf9147aa5f")

# Timing, in seconds.
POLL_INTERVAL = 2.0
AUTH_TIMEOUT = 15.0
RETRY_INTERVAL = 30
SEEN_TIMEOUT = 60
