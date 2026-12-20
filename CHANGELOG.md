# Changelog

**Versie:** 0.1.2

Alle belangrijke wijzigingen per versie staan hier. Het formaat volgt [Keep a Changelog](https://keepachangelog.com/nl/1.1.0/) en de versienummering volgt [Semantic Versioning](https://semver.org/lang/nl/).

## [0.3.2] - 2026-12-20

### Fixed
- Quality pass: hassfest-sorted manifest + issue tracker, English strings with Dutch translation, 15-digit token validation in the config flow, v1→v2 entry migration (generates a token for old entries), distance tracker no longer double-counts after a glitch reading, BLE client cleans up half-open connections, ignores short challenge frames and detects missed disconnects.

## [0.3.1] - 2026-12-20

### Added
- Brand images in `custom_components/klever/brand/` (`icon.png` 256×256, `icon@2x.png` 512×512) so the integration/device shows its icon in Home Assistant 2026.3+ (local brand images). The logo is square, so per the HA brand spec only icons are shipped.
- README automation/dashboard examples: estimated range + commute check, theft/movement alarm, 500 km maintenance reminder, smart charging (solar surplus / cheap tariff, stop at 80%), homecoming, garage light on arrival, battery-health trend, eco score, vacation/storage mode around 60%.

## [0.3.0] - 2026-12-20

### Added
- Persistent total-distance sensor ("Totale afstand"): accumulates trip-distance deltas, survives restarts/disconnects, keeps last value while offline. Counting starts at installation.
- Diagnostics download with token, Bluetooth address and serial number redacted.
- Protocol + distance unit tests (`tests/`, run with pytest, no HA needed).
- README dashboard/automation examples: battery gauge, daily/weekly km via utility meter, low-battery and charged notifications, trip logbook.

### Changed
- Assist is now an enum sensor; trip distance/time use `total_increasing` so long-term statistics handle trip resets; icons and display precision on all sensors.

## [0.1.2] - 2026-12-06

### Gewijzigd
- De setup slaagt altijd, ook als de fiets offline is. Geen "Instellen mislukt" meer na een herstart van Home Assistant.
- Verbinden gebeurt op de achtergrond. Een Bluetooth-callback van Home Assistant detecteert wanneer de fiets adverteert, en de integratie verbindt dan automatisch.
- Sensoren zijn "niet beschikbaar" als de fiets niet verbonden is. De binaire sensor "Verbonden" blijft zichtbaar en staat dan uit.
- Na een verbindingsverlies wordt automatisch opnieuw verbonden. Herladen is niet meer nodig.
- Verwijderd: `UPDATE_INTERVAL` en de first refresh.

## [0.1.1] - 2026-12-06

### Toegevoegd
- Eerste werkende opzet van de custom integratie.
- Config flow die het Bluetooth-MAC-adres vraagt.
- BLE-client met handshake (challenge-response met AES, overgenomen uit de Arduino-sketch).
- Polling van dataframes elke 2 seconden.
- Sensoren: assist, snelheid, motortemperatuur, batterij, recuperatie, trapvermogen, cadans, ritafstand en ritduur.
- Binaire sensor "Verbonden".
- Automatische reconnect via de coordinator.

### Nog niet getest
- Handshake en dataparsing zijn nog niet geverifieerd op een echte fiets.
