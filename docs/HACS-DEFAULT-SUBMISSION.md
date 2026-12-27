# HACS default store submission — checklist

Status 27 Dec 2026: not yet submitted. Code side is ready; the remaining
steps need the GitHub web UI (repository settings, release, PR).

## Already in place
- Public repo, MIT license, README, `hacs.json` with name
- `manifest.json`: domain, documentation, issue_tracker, codeowners, name, version
- Brand assets: `custom_components/klever/brand/icon.png` (+ @2x)
- CI: tests + ruff, hassfest, HACS action (category: integration)
- Works as HACS custom repository (verified in owner's HA)

## To do in GitHub web UI, in this order
1. Repo Settings: enable **Issues**.
2. Repo About: description
   `Klever e-bike for Home Assistant — live BLE sensors, automatic Bluetooth discovery and token pairing, ESPHome Bluetooth proxy support`
   Topics: `home-assistant`, `hacs`, `klever`, `ebike`, `bluetooth`, `esphome`
3. Remove `ignore: issues topics` from `.github/workflows/validate.yml`
   (HACS action must pass with no errors and no ignores), push, wait CI green.
4. Create a full GitHub **release** (not just a tag) for the current version,
   notes from CHANGELOG.md.
5. Fork `hacs/default`, branch from `master`, add `Vylcon/ha-klever`
   alphabetically to the `integration` file, open PR and fill the template
   completely. Only the repo owner/major contributor may submit; PR must be
   editable (not from an organization).
6. Review can take months; until merged, custom-repository install stays
   the documented route.

Note: this repo is a fork of v12345vtm/MyKlever_Ebike_HomeAssistant_.
If HACS reviewers flag the fork status, detach the fork via GitHub Support
or recreate as a standalone repo with history preserved.
