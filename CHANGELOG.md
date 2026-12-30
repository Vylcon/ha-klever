# Changelog

**Current version:** 0.3.19

Release history for this repository, newest first. Versions follow semantic versioning.

## [0.3.19] - 2026-12-30

### Fixed
- README examples now use the English entity IDs that an English
  Home Assistant installation creates (`sensor.klever_e_bike_battery`,
  `..._trip_distance`, `..._total_distance`, `..._speed`,
  `..._pedal_power`, `binary_sensor..._connected`) instead of the
  Dutch ones, so the dashboard and automation snippets paste
  unchanged. Documentation only, no code changes.

## [0.3.18] - 2026-12-29

### Fixed
- Minimum Home Assistant version corrected to 2024.11 in `hacs.json`
  and the README (the code uses APIs that do not exist in 2024.4,
  so older installs would break). Removed the obsolete
  `render_readme` key from `hacs.json`, added a My Home Assistant
  install badge to the README and refreshed the HACS submission
  checklist.

## [0.3.17] - 2026-12-29

### Changed
- Licensing cleanup completed after the second HACS review round.
  The first pass (0.3.16, never the final state) rewrote six core
  modules; this release finishes the job: `__init__.py` was rewritten
  from scratch, `binary_sensor.py` and `sensor.py` were rebuilt on a
  shared entity base with declarative descriptions, and
  `coordinator.py` / `klever_client.py` were restructured around a
  connection supervisor and a per-session state record instead of
  following the upstream layout. `config_flow.py` and
  `klever_protocol.py` were likewise rewritten with their own
  structure and naming. The two upstream images
  (`images/ha-gui.png`, `images/serialcommunication.png`) were
  removed; the remaining pictures are mock-ups made for this
  project. No upstream source code, text or images are shipped, so
  the MIT license covers everything in the repository. Only protocol
  facts (UUIDs, frame layout, handshake bytes every bike expects)
  are necessarily identical. Wire behaviour, entity IDs, unique IDs
  and stored data are unchanged.

## [0.3.15] - 2026-12-20

### Added
- Options flow with an adjustable odometer offset (start value, default 0 km): added to the distance counted since installation so the sensor can match the total on the bike display. Settings → Devices & services → Klever e-bike → Configure.

## [0.3.14] - 2026-12-20

### Changed
- Renamed the "Total distance" / "Totale afstand" sensor to "Distance since installation" / "Afstand sinds installatie": it counts from 0 km at installation (the bike only reports trip distance), it is not the bike's lifetime odometer total. Existing entity IDs are unchanged.

## [0.3.13] - 2026-12-20

### Fixed
- CI green: assist states are now lowercase translation keys (`off`/`eco`/`tour`/`max`/`unknown`, displayed translated) so hassfest accepts the translations; added MIT LICENSE; HACS action ignores the repository-settings checks (issues/topics) until they are enabled in GitHub settings.

## [0.3.12] - 2026-12-20

### Fixed / hardened
- Stricter lint permanently enabled (ruff S security + ASYNC rules in CI, targeted per-file ignores for tests): config-flow entry getter no longer swallows exceptions silently (logs type only), unused HA signature parameters renamed, justified noqa for the protocol-required single-block ECB keystream and the CONF_TOKEN key name. Tests: 34 passed.

## [0.3.11] - 2026-12-20

### Fixed / hardened
- Repo/CI security: removed unreferenced upstream binary blobs (4 MB Arduino bridge firmware and zips, unverifiable provenance) and gitignored *.bin/*.zip; CI workflow now runs with contents:read permissions, timeouts, concurrency cancellation and pinned test dependencies; README gained a Security section (token in config entry/backups, pairing-mode and spoofed-name caution). Tests: 34 passed.

## [0.3.10] - 2026-12-20

### Fixed / hardened
- Input validation round: implausible data frames (speed/temp/power/cadence/distance/trip-time beyond generous ceilings) are rejected whole so a glitch cannot poison long-term statistics; DistanceTracker caps totals at 1,000,000 km so a corrupt store cannot overflow to inf; protocol helpers reject non-bytes input and out-of-range counters; config flow and coordinator survive non-string/corrupt stored address or token instead of crashing. Tests: 33 passed.

## [0.3.9] - 2026-12-20

### Fixed / hardened
- Handshake state machine: auth-ok/challenge/E0 frames are only honoured during a handshake we started, each challenge is answered once, and repeated auth-ok frames no longer spawn repeated writes. A disconnect mid-handshake fails fast instead of waiting out the auth timeout. Write errors from any transport layer are caught and logged by type only (asyncio would otherwise log the message, which can embed the token payload). Discovery notification title no longer contains the advertised name with the serial number. Tests: 29 passed.

## [0.3.8] - 2026-12-20

### Fixed / hardened
- CI validation workflow (pytest + ruff, hassfest, HACS) and pyproject ruff config (E/F/I/UP/B/SIM/RUF, all clean). Diagnostics no longer crash when runtime_data is missing, a failed coordinator start cleans up after itself, and a failed total-distance save no longer breaks unload. Tests: 26 passed.

## [0.3.7] - 2026-12-20

### Fixed / hardened
- Token validation now uses [0-9] instead of \d everywhere (protocol, config flow, coordinator): non-ASCII digits passed validation but could not be ASCII-encoded in the handshake. Grouped token copy-paste (spaces/dashes) and dotted MAC form are accepted and normalized. encrypt_step rejects non-integer/negative counters. Tests: 26 passed.

## [0.3.6] - 2026-12-20

### Fixed / hardened
- Entity names are now translatable (translation_key on all sensors and the connected binary sensor, English + Dutch entity/state translations in strings/en/nl). Existing entity IDs are unchanged. Tests: 24 passed.

## [0.3.5] - 2026-12-20

### Fixed / hardened
- Config flow: manual setup now also lists bikes discovered by Klever_* local name (not only service UUID, matching the manifest), the token field is a password field, and the entry title is generic (the advertised name embeds the serial number). Tests: 23 passed.

## [0.3.4] - 2026-12-20

### Fixed / hardened
- BLE client: data/model/serial frames before authentication are ignored (they no longer feed sensors or the total-distance tracker), handshake write failures fail fast instead of waiting out the 15 s timeout, connect/disconnect are serialized with a lock, and stray challenge/E0 frames after authentication are ignored. Tests: 22 passed.

## [0.3.3] - 2026-12-20

### Added
- Reauth flow: when the bike rejects authentication (E0, e.g. after a bike reset or re-pairing with the app), Home Assistant now prompts to re-pair instead of retrying forever. Put the bike in pairing mode, leave the token empty for a fresh one, or enter an existing 15-digit token. The same form is available via "Reconfigure".
- Manual setup accepts MAC addresses with dashes or without separators, any case.

### Fixed / hardened
- E0 rejection now aborts the handshake immediately instead of waiting out the 15 s timeout, and starts reauth only once until the next successful connect.
- Security review of token handling: the token is never logged (BLE/write errors log only the exception type, since stack errors can embed the written payload), the MAC address is no longer in the entry title or info logs, and diagnostics also redact the entry title (old entries could carry the MAC there).
- Edge cases: invalid/missing stored token triggers reauth instead of a bad handshake loop; corrupt total-distance store data falls back to 0 instead of breaking setup; NaN/inf/negative distance readings are ignored; battery percentage is clamped to 100; protocol helpers reject malformed tokens/keys instead of truncating; serial suffix no longer duplicates on reconnect; failed platform setup no longer leaks the background task; stopping a half-started coordinator no longer overwrites the stored total.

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

## Before 0.3.0

This project started as a fork of an earlier community integration
that had already shown the bike could be reached over Bluetooth.
Everything shipped since 0.3.0 -- discovery, automatic pairing,
distance tracking, diagnostics, tests and, as of 0.3.17, a fully
independent implementation of every module -- was built for this
repository. The pre-fork release notes are not reproduced here.
