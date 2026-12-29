# HACS default store submission — status

Status 29 Dec 2026: submitted. PR
[hacs/default#17360](https://github.com/hacs/default/pull/17360)
("Add Vylcon/ha-klever") is open, all checks green, awaiting
re-review by frenck. Until it is merged and scanned, installation
stays via HACS custom repository (see README badge).

## Done
- Public repo, MIT license, README, `hacs.json`
  (minimum Home Assistant 2024.11.0 since 0.3.18; no
  `render_readme` key)
- `manifest.json`: domain, documentation, issue_tracker,
  codeowners, name, version
- Brand assets: `custom_components/klever/brand/icon.png` (+ @2x)
- CI: tests + ruff, hassfest, HACS action (category: integration),
  no ignores
- Issues enabled, repo description and topics set
- Full GitHub releases published (latest: v0.3.18)
- Licensing: this repo started as a fork of
  v12345vtm/MyKlever_Ebike_HomeAssistant_ (no license upstream).
  After frenck's review rounds, every module was rewritten as an
  independent implementation (0.3.16 first pass, completed in
  0.3.17) and the upstream images were removed, so the MIT
  license covers everything shipped. Only protocol facts
  (UUIDs, frame layout, handshake bytes) are necessarily the
  same. An upstream issue also asks the author to add an
  open-source license as an extra route.
- PR template links point at the current release and the
  HACS/hassfest action runs; keep them updated on each release
  while the PR is open.

## Remaining
1. Wait for frenck's re-review; address any new comments,
   publish a new release if code changes, and re-request review.
2. After merge: wait for the next HACS scan, then update the
   README install section (drop the custom-repository step and
   the "custom repository" badge).
