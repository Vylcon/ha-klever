# Draft: Home Assistant Community forum post (English)

Title: Klever e-bike integration — automatic Bluetooth discovery & pairing (HACS)

Hi all,

I have been working on a Klever e-bike integration for Home Assistant,
based on the earlier work by v12345vtm (thanks for reverse-engineering
the protocol). My fork focuses on making setup easy:

- Install via HACS (custom repository: Vylcon/ha-klever)
- Automatic Bluetooth discovery — no MAC address to fill in
- Automatic token pairing — put the bike in pairing mode (Connect on
  the display), confirm in Home Assistant, done
- Works through an ESPHome Bluetooth proxy (tested with an M5Stack
  ATOM Lite at the bike's parking spot)
- Sensors: battery, assist level, speed, motor temperature, cadence,
  pedal power, recuperation, trip distance/time, and distance since
  installation with an adjustable odometer offset
- Reauth/reconfigure flow if the bike ever rejects the stored token

Tested on a Klever N Rogue with Home Assistant OS on a Raspberry Pi 4.
Other models (e.g. X Speed) are not tested yet — reports welcome,
please open an issue on GitHub with your model and what happens.

Note: the bike only advertises in pairing mode, and only one BLE
connection at a time works, so close the Klever app while using this.
This is unofficial and not supported by Klever.

GitHub: https://github.com/Vylcon/ha-klever
