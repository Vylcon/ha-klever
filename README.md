# Klever e-bike for Home Assistant

**Version:** 0.3.0

An unofficial custom integration that reads live data from a Klever e-bike over Bluetooth Low Energy (BLE) and exposes it as sensors in Home Assistant.

> This integration is not made, approved or supported by Klever. Use at your own risk.

Based on the original work by [v12345vtm/MyKlever_Ebike_HomeAssistant_](https://github.com/v12345vtm/MyKlever_Ebike_HomeAssistant_), thanks for reverse-engineering the protocol. This fork makes installation easier with automatic Bluetooth discovery and token pairing.

## What you get

| Entity | Description |
|---|---|
| Connected | Binary sensor: bike connected and authenticated |
| Assist | Assist level (N, Eco, Tour, Max) |
| Speed | km/h |
| Motor temperature | °C |
| Battery | % |
| Recuperation | Raw value |
| Pedal power | W |
| Cadence | rpm |
| Trip distance | km, resets on a new trip |
| Trip time | seconds |
| Total distance | km, lifetime total accumulated and persisted by the integration (the bike only reports trip distance); keeps its last value while disconnected. Counting starts at installation. |

## Requirements

- Home Assistant 2024.4 or newer (for `runtime_data`)
- Bluetooth in range of HA, via a built-in adapter or an **ESPHome Bluetooth proxy**
- The Klever app must not keep the bike connected at the same time. Many bikes accept only one BLE connection.

## Tested

Tested on 20 December 2026 with a Klever N Rogue (BT firmware 1.1.0.0), Home Assistant OS on a Raspberry Pi 4, without an ESP32 proxy. The bike only advertises in pairing mode, not when simply switched on. Put the bike in pairing mode, HA discovers it and automatic token pairing works. Live sensors confirmed: battery, assist, speed, motor temperature, cadence, pedal power, trip distance and trip time. The BT MAC on the display is in reverse byte order; HA/BlueZ sees it reversed.

## Install via HACS
1. HACS → Integrations → Custom repositories → add `Vylcon/ha-klever` as Integration.
2. Install "Klever e-bike" and restart Home Assistant.
3. Switch the bike on and close the Klever app (one BLE connection at a time).
4. Put the bike in pairing mode (Connect on the display). Only then does it advertise over Bluetooth.
5. Home Assistant discovers the bike: Settings → Devices & services → Configure Klever → Submit.
6. The pairing token is generated and stored automatically. No MAC or token to fill in files.
7. Sensors appear immediately. After moving/switching off, HA reconnects automatically once the bike is back in range and on.

### Enable logging (for troubleshooting)

```yaml
logger:
  default: info
  logs:
    custom_components.klever: debug
```

## Dashboard & automation examples

Entity IDs below assume the default device/entity names
(`sensor.klever_e_bike_batterij`, `..._ritafstand`, `..._totale_afstand`,
`binary_sensor.klever_e_bike_verbonden`); adjust if yours differ.

Dashboard card:

```yaml
type: vertical-stack
cards:
  - type: gauge
    entity: sensor.klever_e_bike_batterij
    name: Klever battery
    min: 0
    max: 100
    severity:
      green: 50
      yellow: 25
      red: 0
  - type: entities
    title: Klever e-bike
    entities:
      - binary_sensor.klever_e_bike_verbonden
      - sensor.klever_e_bike_assist
      - sensor.klever_e_bike_snelheid
      - sensor.klever_e_bike_ritafstand
      - sensor.klever_e_bike_totale_afstand
  - type: statistics-graph
    title: Distance per day
    entities:
      - sensor.klever_e_bike_totale_afstand
    stat_types:
      - change
    period: day
    days_to_show: 14
```

Daily/weekly kilometres via a utility meter on the total:

```yaml
utility_meter:
  klever_km_today:
    source: sensor.klever_e_bike_totale_afstand
    cycle: daily
  klever_km_this_week:
    source: sensor.klever_e_bike_totale_afstand
    cycle: weekly
```

Low-battery notification:

```yaml
automation:
  - alias: "Klever battery low"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_batterij
        below: 25
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever battery low"
          message: "Battery at {{ states('sensor.klever_e_bike_batterij') }}% — time to charge."
```

Charged notification (fires once when the battery reaches 95%+ while connected):

```yaml
automation:
  - alias: "Klever charged"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_batterij
        above: 94
    condition:
      - condition: state
        entity_id: binary_sensor.klever_e_bike_verbonden
        state: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever charged"
          message: "Battery at {{ states('sensor.klever_e_bike_batterij') }}%."
```

Trip logbook entry when a ride ends (speed at 0 for 5 minutes while still
connected, so the trip values are still readable):

```yaml
automation:
  - alias: "Klever trip logbook"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_snelheid
        below: 0.1
        for: "00:05:00"
    condition:
      - condition: state
        entity_id: binary_sensor.klever_e_bike_verbonden
        state: "on"
      - condition: numeric_state
        entity_id: sensor.klever_e_bike_ritafstand
        above: 0.5
    action:
      - service: logbook.log
        data:
          name: "Klever trip"
          entity_id: sensor.klever_e_bike_ritafstand
          message: >
            Trip finished: {{ states('sensor.klever_e_bike_ritafstand') }} km,
            battery {{ states('sensor.klever_e_bike_batterij') }}%,
            total {{ states('sensor.klever_e_bike_totale_afstand') }} km.
```

## How it works

- The integration connects via the nearest Bluetooth route: built-in adapter or ESPHome proxy.
- After the handshake it requests data every 2 seconds.
- On disconnect the coordinator retries every 30 seconds.

## Known limitations

- The protocol was reverse-engineered. A Klever firmware update may break it.
- Discovery via Bluetooth service UUID.
- The serial number is stored internally but not shown as an entity.

## Development

See [CHANGELOG.md](CHANGELOG.md) for version history.
