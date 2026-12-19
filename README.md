# Klever e-bike voor Home Assistant

**Versie:** 0.2.0

Een niet-officiële custom integratie die live data van een Klever e-bike via Bluetooth Low Energy (BLE) uitleest en als sensoren in Home Assistant zet.

> Deze integratie is niet gemaakt, goedgekeurd of ondersteund door Klever. Gebruik is op eigen risico.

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
- Het pairing-token van je fiets
- De Klever-app mag de fiets niet tegelijk verbonden houden. Veel fietsen accepteren maar één BLE-verbinding tegelijk.

## Installatie via HACS
1. HACS → Integraties → Aangepaste repositories → voeg `Vylcon/MyKlever_Ebike_HomeAssistant_` toe als Integratie.
2. Installeer "Klever e-bike" en herstart Home Assistant.
3. Zet de fiets aan en sluit de Klever-app (één BLE-verbinding tegelijk).
4. Home Assistant ontdekt de fiets via Bluetooth: Instellingen → Apparaten en diensten → Klever configureren.
5. Pairing-token wordt automatisch gegenereerd. Geen MAC of token in bestanden invullen.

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
