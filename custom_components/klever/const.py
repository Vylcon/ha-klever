# Versie: 0.1.2
"""Constanten voor de Klever-integratie."""

DOMAIN = "klever"
VERSION = "0.3.15"

CONF_ADDRESS = "address"
CONF_ODOMETER_OFFSET_KM = "odometer_offset_km"
CONF_TOKEN = "token"  # noqa: S105 - config key name, not a secret

SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
RX_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
TX_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

# Protocol keys (reverse-engineered, same for all bikes).
NONCE0 = bytes(
    [
        0x18,
        0xB3,
        0xD0,
        0x7E,
        0x82,
        0x8D,
        0xE3,
        0x7B,
        0x4B,
        0x4E,
        0xA4,
        0xA4,
        0x5B,
        0x85,
        0x5F,
        0xC5,
    ]
)
KEY0 = bytes(
    [
        0xC3,
        0x55,
        0x63,
        0x42,
        0xFB,
        0xA7,
        0x94,
        0xDE,
        0xF1,
        0x7E,
        0x5C,
        0xCF,
        0x91,
        0x47,
        0xAA,
        0x5F,
    ]
)

POLL_INTERVAL = 2.0  # seconden tussen dataverzoeken
AUTH_TIMEOUT = 15.0  # seconden wachten op handshake
RETRY_INTERVAL = 30  # seconden tussen verbindingspogingen
SEEN_TIMEOUT = 60  # seconden wachten op een advertentie van de fiets
