# Klever e-bike voor Home Assistant

**Versie:** 0.2.0

Een niet-officiële custom integratie die live data van een Klever e-bike via Bluetooth Low Energy (BLE) uitleest en als sensoren in Home Assistant zet.

> Deze integratie is niet gemaakt, goedgekeurd of ondersteund door Klever. Gebruik is op eigen risico.

Gebaseerd op het originele werk van [v12345vtm/MyKlever_Ebike_HomeAssistant_](https://github.com/v12345vtm/MyKlever_Ebike_HomeAssistant_), met dank voor het reverse-engineeren van het protocol. Deze fork maakt installatie makkelijker met automatische Bluetooth-discovery en token-pairing.

## Wat je krijgt

| Entiteit | Omschrijving |
|---|---|
| Verbonden | Binaire sensor: is de fiets verbonden en geauthenticeerd |
| Assist | Ondersteuningsniveau (N, Eco, Tour, Max) |
| Snelheid | km/u |
| Motortemperatuur | °C |
| Batterij | % |
| Recuperatie | Ruwe waarde |
| Trapvermogen | W |
| Cadans | rpm |
| Ritafstand | km, reset bij een nieuwe rit |
| Ritduur | seconden |

## Vereisten

- Home Assistant 2024.4 of nieuwer (in verband met `runtime_data`)
- Bluetooth in bereik van HA, via een ingebouwde adapter of een **ESPHome Bluetooth proxy**
- De Klever-app mag de fiets niet tegelijk verbonden houden. Veel fietsen accepteren maar één BLE-verbinding tegelijk.

## Getest

Getest op 20 december 2026 met een Klever N Rogue (BT firmware 1.1.0.0), Home Assistant OS op een Raspberry Pi 4, zonder ESP32-proxy. De fiets adverteert alleen in pairing-modus, niet gewoon aangezet. Zet de fiets dus in pairing-modus, dan ontdekt HA hem en werkt automatische token-pairing. Live sensoren bevestigd: batterij, assist, snelheid, motortemperatuur, cadans, trapvermogen, ritafstand en ritduur. De BT MAC op het display staat in omgekeerde bytevolgorde; HA/BlueZ ziet hem omgekeerd.

## Installatie via HACS
1. HACS → Integraties → Aangepaste repositories → voeg `Vylcon/ha-klever` toe als Integratie.
2. Installeer "Klever e-bike" en herstart Home Assistant.
3. Zet de fiets aan en sluit de Klever-app (één BLE-verbinding tegelijk).
4. Zet de fiets in pairing-modus (Verbinden op het display). Alleen dan adverteert hij via Bluetooth.
5. Home Assistant ontdekt de fiets: Instellingen → Apparaten en diensten → Klever configureren → Verzend.
6. Pairing-token wordt automatisch gegenereerd en opgeslagen. Geen MAC of token in bestanden invullen.
7. Sensoren verschijnen direct. Na verplaatsen/uitzetten herverbindt HA automatisch zodra de fiets weer in bereik en aan staat.

### Logging inschakelen (bij problemen)

```yaml
logger:
  default: info
  logs:
    custom_components.klever: debug
```

## Werking

- De integratie maakt verbinding via de dichtstbijzijnde Bluetooth-route. Dat kan de ingebouwde adapter zijn of een ESPHome-proxy.
- Na de handshake vraagt de integratie elke 2 seconden om data.
- Bij verbreking probeert de coordinator elke 30 seconden opnieuw verbinding te maken.

## Bekende beperkingen

- Het protocol is via reverse engineering vastgesteld. Een firmware-update van Klever kan het laten breken.
- Discovery via Bluetooth service UUID.
- Het serienummer wordt intern bewaard maar niet als entiteit getoond.

## Privacy en veiligheid

`const.py` bevat je pairing-token en sleutels. **Deel dit bestand niet** als je de code publiceert. Voeg het toe aan `.gitignore` en publiceer een versie met een placeholder.

## Ontwikkeling

Zie [CHANGELOG.md](CHANGELOG.md) voor de versiegeschiedenis.
