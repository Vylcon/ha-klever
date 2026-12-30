# Klever e-bike for Home Assistant

[![Validate](https://github.com/Vylcon/ha-klever/actions/workflows/validate.yml/badge.svg)](https://github.com/Vylcon/ha-klever/actions/workflows/validate.yml)
![Version](https://img.shields.io/badge/version-0.3.18-blue)
![HACS](https://img.shields.io/badge/HACS-custom%20repository-orange)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Vylcon&repository=ha-klever&category=integration)

**Live Klever data in Home Assistant — no manual MAC address, no token files.**

Put the bike in pairing mode once, Home Assistant discovers it, and the
pairing token is generated and stored automatically. After that the bike
reconnects on its own whenever it is switched on and in Bluetooth range.

> [!WARNING]
> Unofficial integration, not made or supported by Klever. Use at your own risk.

The Bluetooth protocol was first reverse-engineered by
[v12345vtm/MyKlever_Ebike_HomeAssistant_](https://github.com/v12345vtm/MyKlever_Ebike_HomeAssistant_)
— thanks for that groundwork. As of 0.3.17, every module in this
repository (entry lifecycle, config flow, connection supervision,
Bluetooth session, protocol codec and both entity platforms) is an
independent implementation written for this project, including
automatic Bluetooth discovery, automatic token pairing and HACS
installation. No upstream source code or images are shipped; only
the protocol facts every bike expects (service/characteristic
UUIDs, frame layouts and handshake bytes) are necessarily the same.
The dashboard/sensor pictures below are mock-ups made for this
project, not upstream screenshots.

## How it connects

```text
  Klever e-bike                Bluetooth (BLE)             Home Assistant
 ┌─────────────┐   pairing    ┌──────────────────┐        ┌────────────────┐
 │  display:   │ ───────────▶ │ built-in adapter │        │  Klever        │
 │  "Connect"  │   mode only  │        or        │ ─────▶ │  integration   │
 │             │              │ ESPHome BT proxy │        │                │
 │  battery    │ ◀─────────── │  (near the bike) │ ◀───── │  sensors +     │
 │  assist     │   live data  └──────────────────┘  poll  │  dashboard +   │
 │  speed ...  │              every 2 seconds             │  automations   │
 └─────────────┘                                          └────────────────┘
        ▲
        └── one BLE connection at a time: close the Klever app while pairing
```

## What it looks like in Home Assistant

Illustrative mock-ups with example values (not screenshots of a real bike):

![Example Klever dashboard in Home Assistant: battery gauge and live sensors](images/dashboard-example.png)

![Example Klever sensor list on the Home Assistant device page](images/sensors-example.png)

## What you get

| Entity | What it shows |
|---|---|
| Connected | Bike connected and authenticated (binary sensor) |
| Battery | Charge level (%) |
| Assist | `off` / `eco` / `tour` / `max` |
| Speed | km/h |
| Cadence | rpm |
| Pedal power | W |
| Motor temperature | °C |
| Recuperation | Raw value from the bike |
| Trip distance | km, resets on a new trip |
| Trip time | seconds |
| Distance since installation | km counted by HA since install (see note below) |

> [!NOTE]
> **Distance since installation is not the bike's lifetime odometer.**
> The bike only reports trip distance, so this sensor starts at 0 km when
> you install the integration and adds up trip-distance increases from
> then on. It survives restarts and keeps its last value while the bike
> is disconnected.
>
> Want it to match the odometer on your bike display? Set an offset:
> **Settings → Devices & services → Klever e-bike → Configure →
> Odometer offset (km)**. If the sensor shows 0 km, enter the display
> total; otherwise enter display total minus the current sensor value.

## Requirements

- Home Assistant 2024.11 or newer
- Bluetooth in range of HA, via a built-in adapter or an **ESPHome Bluetooth proxy**
- The Klever app must not keep the bike connected at the same time. Many bikes accept only one BLE connection.

## Tested

Tested on 20 December 2026 with a Klever N Rogue (BT firmware 1.1.0.0), Home Assistant OS on a Raspberry Pi 4. On 23 December 2026 also verified through an ESPHome Bluetooth proxy (M5Stack ATOM Lite at the bike's parking spot): automatic reconnect via the proxy with live battery, assist and distance sensors. The bike only advertises in pairing mode, not when simply switched on. Put the bike in pairing mode, HA discovers it and automatic token pairing works. Live sensors confirmed: battery, assist, speed, motor temperature, cadence, pedal power, trip distance and trip time. The BT MAC on the display is in reverse byte order; HA/BlueZ sees it reversed.

## Install via HACS
1. HACS → Integrations → Custom repositories → add `Vylcon/ha-klever` as Integration.
2. Install "Klever e-bike" and restart Home Assistant.
3. Switch the bike on and close the Klever app (one BLE connection at a time).
4. Put the bike in pairing mode (Connect on the display). Only then does it advertise over Bluetooth.
5. Home Assistant discovers the bike: Settings → Devices & services → Configure Klever → Submit.
6. The pairing token is generated and stored automatically. No MAC or token to fill in files.
7. Sensors appear immediately. After moving/switching off, HA reconnects automatically once the bike is back in range and on.

### If pairing is rejected (reauth)

If the bike rejects the stored token (for example after a bike reset or
pairing with the app again), Home Assistant shows a reauth prompt under
Settings → Devices & services. Put the bike in pairing mode (Connect on
the display), leave the token empty to generate a new one, and submit.
The same form is available any time via the integration's
"Reconfigure" menu entry. The token is stored only in the config entry;
it is never logged and is redacted from diagnostics.

### Enable logging (for troubleshooting)

```yaml
logger:
  default: info
  logs:
    custom_components.klever: debug
```

## Dashboard & automation examples

Entity IDs below assume the default device/entity names in an
English Home Assistant install (`sensor.klever_e_bike_battery`,
`..._trip_distance`, `..._total_distance`,
`binary_sensor.klever_e_bike_connected`); adjust if yours differ. Note: the
distance sensor was renamed to "Distance since installation" in v0.3.14.
Existing entity IDs are unchanged, so installs from before that release keep
`..._total_distance`; new installs may get
`..._distance_since_installation` instead.

Dashboard card:

```yaml
type: vertical-stack
cards:
  - type: gauge
    entity: sensor.klever_e_bike_battery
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
      - binary_sensor.klever_e_bike_connected
      - sensor.klever_e_bike_assist
      - sensor.klever_e_bike_speed
      - sensor.klever_e_bike_trip_distance
      - sensor.klever_e_bike_total_distance
  - type: statistics-graph
    title: Distance per day
    entities:
      - sensor.klever_e_bike_total_distance
    stat_types:
      - change
    period: day
    days_to_show: 14
```

Daily/weekly kilometres via a utility meter on the total:

```yaml
utility_meter:
  klever_km_today:
    source: sensor.klever_e_bike_total_distance
    cycle: daily
  klever_km_this_week:
    source: sensor.klever_e_bike_total_distance
    cycle: weekly
```

Low-battery notification:

```yaml
automation:
  - alias: "Klever battery low"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_battery
        below: 25
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever battery low"
          message: "Battery at {{ states('sensor.klever_e_bike_battery') }}% — time to charge."
```

Charged notification (fires once when the battery reaches 95%+ while connected):

```yaml
automation:
  - alias: "Klever charged"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_battery
        above: 94
    condition:
      - condition: state
        entity_id: binary_sensor.klever_e_bike_connected
        state: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever charged"
          message: "Battery at {{ states('sensor.klever_e_bike_battery') }}%."
```

Trip logbook entry when a ride ends (speed at 0 for 5 minutes while still
connected, so the trip values are still readable):

```yaml
automation:
  - alias: "Klever trip logbook"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_speed
        below: 0.1
        for: "00:05:00"
    condition:
      - condition: state
        entity_id: binary_sensor.klever_e_bike_connected
        state: "on"
      - condition: numeric_state
        entity_id: sensor.klever_e_bike_trip_distance
        above: 0.5
    action:
      - service: logbook.log
        data:
          name: "Klever trip"
          entity_id: sensor.klever_e_bike_trip_distance
          message: >
            Trip finished: {{ states('sensor.klever_e_bike_trip_distance') }} km,
            battery {{ states('sensor.klever_e_bike_battery') }}%,
            total {{ states('sensor.klever_e_bike_total_distance') }} km.
```

### More ideas: range, theft alarm, maintenance, smart charging & more

<details>
<summary>Click to expand automation examples (range, alarm, maintenance, smart charging, eco score, storage mode)</summary>

The examples below build on the same entities. Replace the placeholders with
your own: `notify.mobile_app_your_phone`, `switch.klever_charger` (a smart
plug on the charger), `light.garage`, `weather.home`,
`sensor.solar_surplus` and `sensor.electricity_price`. Helpers used below
(`input_boolean`, `input_number`) can be created in
Settings → Devices & services → Helpers, or in YAML as shown.

#### Estimated range (calibrate to your bike)

The bike does not report range, so estimate it from battery %. Set
`full_range_km` to what you really get on a full charge in your usual assist
mode, and the estimate follows the battery. Cold weather cuts range, so the
template shaves off a bit below 5 °C if you have a weather entity.

```yaml
template:
  - sensor:
      - name: "Klever estimated range"
        unique_id: klever_estimated_range
        unit_of_measurement: "km"
        device_class: distance
        icon: mdi:map-marker-distance
        availability: >
          {{ states('sensor.klever_e_bike_battery') | is_number }}
        state: >
          {% set full_range_km = 60 %}
          {% set battery = states('sensor.klever_e_bike_battery') | float(0) %}
          {% set temp = state_attr('weather.home', 'temperature') | float(15) %}
          {% set cold_factor = 0.85 if temp < 5 else 1.0 %}
          {{ (full_range_km * battery / 100 * cold_factor) | round(0) }}
```

Morning commute check — warn at 07:00 if the estimated range is under your
round trip (adjust time and kilometres):

```yaml
automation:
  - alias: "Klever range check before commute"
    trigger:
      - platform: time
        at: "07:00:00"
    condition:
      - condition: numeric_state
        entity_id: sensor.klever_estimated_range
        below: 35
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever range low"
          message: >
            Estimated range {{ states('sensor.klever_estimated_range') }} km,
            battery {{ states('sensor.klever_e_bike_battery') }}%.
```

#### Theft / movement alarm

Alert if the bike connects or starts moving at night, or while nobody is
home. Note the bike only connects when it is switched on and in Bluetooth
range, so this catches someone powering it on near the house — it is not a
GPS tracker.

```yaml
automation:
  - alias: "Klever movement alarm"
    trigger:
      - platform: state
        entity_id: binary_sensor.klever_e_bike_connected
        to: "on"
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_speed
        above: 3
    condition:
      - condition: or
        conditions:
          - condition: time
            after: "23:00:00"
            before: "06:00:00"
          - condition: state
            entity_id: group.family
            state: "not_home"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever alarm"
          message: "The Klever connected or moved while it should be parked."
          data:
            push:
              sound:
                name: default
                critical: 1
                volume: 1.0
```

#### Maintenance reminder every 500 km

Chain, tyres, brake pads: get a reminder every 500 km on the persistent
total. Create the helper once, set it to the current total after each
service (or use the dashboard button below).

```yaml
input_number:
  klever_last_service_km:
    name: Klever last service (km)
    min: 0
    max: 100000
    step: 1
    mode: box

template:
  - sensor:
      - name: "Klever km since service"
        unique_id: klever_km_since_service
        unit_of_measurement: "km"
        device_class: distance
        icon: mdi:wrench
        state: >
          {{ (states('sensor.klever_e_bike_total_distance') | float(0)
              - states('input_number.klever_last_service_km') | float(0))
             | round(1) }}

automation:
  - alias: "Klever maintenance due"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_km_since_service
        above: 500
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever maintenance due"
          message: >
            {{ states('sensor.klever_km_since_service') }} km since the last
            service — check chain, tyres and brake pads.
```

Reset after servicing, from a dashboard button:

```yaml
type: button
name: "Klever serviced"
icon: mdi:wrench-check
tap_action:
  action: call-service
  service: input_number.set_value
  service_data:
    entity_id: input_number.klever_last_service_km
    value: "{{ states('sensor.klever_e_bike_total_distance') | float(0) }}"
```

#### Smart charging (solar surplus / cheap tariff)

With the charger on a smart plug, charge only when there is solar surplus or
the price is low, and stop at 80% for everyday use. Adjust the thresholds
and the price entity to your setup.

```yaml
automation:
  - alias: "Klever smart charge start"
    trigger:
      - platform: numeric_state
        entity_id: sensor.solar_surplus
        above: 250
        for: "00:05:00"
      - platform: numeric_state
        entity_id: sensor.electricity_price
        below: 0.15
    condition:
      - condition: numeric_state
        entity_id: sensor.klever_e_bike_battery
        below: 80
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.klever_charger

  - alias: "Klever smart charge stop at 80%"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_battery
        above: 79
    action:
      - service: switch.turn_off
        target:
          entity_id: switch.klever_charger
```

#### Homecoming

The bike reconnecting is a good "just got home" signal:

```yaml
automation:
  - alias: "Klever homecoming"
    trigger:
      - platform: state
        entity_id: binary_sensor.klever_e_bike_connected
        to: "on"
        for: "00:01:00"
    condition:
      - condition: numeric_state
        entity_id: sensor.klever_e_bike_trip_distance
        above: 1
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever home"
          message: >
            Trip {{ states('sensor.klever_e_bike_trip_distance') }} km,
            battery {{ states('sensor.klever_e_bike_battery') }}%.
            {{ 'Plug in the charger.' if states('sensor.klever_e_bike_battery') | float(100) < 40 else '' }}
```

#### Garage light on arrival

```yaml
automation:
  - alias: "Garage light when Klever arrives"
    trigger:
      - platform: state
        entity_id: binary_sensor.klever_e_bike_connected
        to: "on"
    condition:
      - condition: sun
        after: sunset
        before: sunrise
    action:
      - service: light.turn_on
        target:
          entity_id: light.garage
      - delay: "00:05:00"
      - service: light.turn_off
        target:
          entity_id: light.garage
```

#### Battery health trend

The bike does not report capacity or charge cycles, so health can only be
tracked as a trend: how much battery % a typical trip uses over the months.
Long-term statistics on the battery and distance-since-installation sensors make that
visible on a dashboard:

```yaml
type: statistics-graph
title: Klever battery (daily min/max)
entities:
  - sensor.klever_e_bike_battery
stat_types:
  - min
  - max
  - mean
period: day
days_to_show: 90
```

If the same commute slowly starts costing more % (compare with the trip
logbook above, same season/temperature), the pack is ageing.

#### Eco score

A playful live score: lower assist and more pedal power score higher.

```yaml
template:
  - sensor:
      - name: "Klever eco score"
        unique_id: klever_eco_score
        unit_of_measurement: "%"
        icon: mdi:leaf
        availability: >
          {{ is_state('binary_sensor.klever_e_bike_connected', 'on') }}
        state: >
          {% set assist = states('sensor.klever_e_bike_assist') %}
          {% set base = {'off': 100, 'eco': 90, 'tour': 65, 'max': 35}.get(assist, 50) %}
          {% set pedal = states('sensor.klever_e_bike_pedal_power') | float(0) %}
          {% set bonus = [pedal / 20, 10] | min %}
          {{ [base + bonus, 100] | min | round(0) }}
```

#### Vacation / storage mode (keep battery around 60%)

For longer storage, lithium packs prefer ~60%. Flip the helper on before a
holiday; HA warns if the battery sits far above 60% and stops the charger
plug at 60% if it needs a top-up.

```yaml
input_boolean:
  klever_vacation_mode:
    name: Klever vacation mode
    icon: mdi:palm-tree

automation:
  - alias: "Klever storage battery check"
    trigger:
      - platform: time
        at: "10:00:00"
    condition:
      - condition: state
        entity_id: input_boolean.klever_vacation_mode
        state: "on"
      - condition: or
        conditions:
          - condition: numeric_state
            entity_id: sensor.klever_e_bike_battery
            above: 70
          - condition: numeric_state
            entity_id: sensor.klever_e_bike_battery
            below: 50
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Klever storage battery"
          message: >
            Battery at {{ states('sensor.klever_e_bike_battery') }}% in
            vacation mode — aim for around 60%.

  - alias: "Klever storage charge stop at 60%"
    trigger:
      - platform: numeric_state
        entity_id: sensor.klever_e_bike_battery
        above: 59
    condition:
      - condition: state
        entity_id: input_boolean.klever_vacation_mode
        state: "on"
    action:
      - service: switch.turn_off
        target:
          entity_id: switch.klever_charger
```

#### Dashboard: range, eco score and maintenance together

```yaml
type: entities
title: Klever extras
entities:
  - entity: sensor.klever_estimated_range
    name: Estimated range
  - entity: sensor.klever_eco_score
    name: Eco score
  - entity: sensor.klever_km_since_service
    name: Km since service
  - entity: input_boolean.klever_vacation_mode
    name: Vacation mode
```

</details>

## How it works

- The integration connects via the nearest Bluetooth route: built-in adapter or ESPHome proxy.
- After the handshake it requests data every 2 seconds.
- On disconnect the coordinator retries every 30 seconds.

## Security

- The pairing token is stored in the Home Assistant config entry. Anyone
  with HA admin access or an unencrypted HA backup can read it, so protect
  your backups. The token is never logged and is redacted in diagnostics.
- Only put the bike in pairing mode while pairing. Before confirming a
  discovered bike, check that the name/address shown is really your bike:
  Bluetooth names can be spoofed by a nearby device.
- This repository ships no binary blobs. The Arduino bridge firmware from
  the upstream project is not included; get it from upstream if you need it.

## Known limitations

- The protocol was reverse-engineered. A Klever firmware update may break it.
- Discovery via Bluetooth service UUID.
- The serial number is stored internally but not shown as an entity.

## Development

See [CHANGELOG.md](CHANGELOG.md) for version history.

