## 1. Embedding and serving (spike first)

- [x] 1.1 Add `scripts/embed-web.sh <in.html> <out.h>`: budget check (≤ 40 KB after stripping indentation and comments, no external `src`/`href`/`url(`/`@import`), `xxd -i` into a temp file, replace `out.h` only on change (design D1)
- [x] 1.2 Add `tests/scripts/test-embed-web.sh` (good page passes; oversized page, `src="https://…"`, `url(//…)`, `@import` fail; unchanged input leaves `out.h` mtime untouched) and check `make test` picks it up
- [x] 1.3 Top-level Makefile: `web-header` step before `firmware` (like `version-header`), deleting objects whose `.d` mentions `webpage.h` when the header changes
- [x] 1.4 Add a placeholder `src/web/index.html` (file header comment, CSP meta, "raspir-blaster" title); pad it to ~32 KB only for the spike (1.6)
- [x] 1.5 `CApiServer`: serve `/` and `/index.html` from `s_WebPage` as `text/html; charset=utf-8`; raise `API_MAX_CONTENT_SIZE` to 48 KB; `static_assert` on the page size
- [x] 1.6 Hardware spike on the Zero W over Wi-Fi: `curl -o page.html http://<device>/` gets all ~40 KB (compare with the stripped page, e.g. `xxd -r -p` of `build/generated/webpage.h`), 20 times in a row; record the result in design.md (Risks)

## 2. Config merge in `src/core` (TDD)

- [x] 2.1 Tests for `ConfigApplyField`: set, invalid value, empty clears an optional key to its default, empty `mqtt_host` invalid, `mqtt_user` cleared also clears `bHasUser`
- [x] 2.2 Implement `ConfigApplyField (pKey, pValue, pConfig)` in `src/core/config` (empty → default, else `ConfigValidateField`)
- [x] 2.3 Tests: `WPAConfigRead` returns the quoted PSK and a 64-hex raw key; an unquoted non-hex `psk=` is "set but unknown"
- [x] 2.4 Implement the `PSK` field in `TWiFiStatus` and `wpareader.cpp` (PSK buffers sized for 64 characters)
- [x] 2.5 Tests + implementation: `ConfigPSKIsRawKey` (exactly 64 hex digits, no flag); `ConfigWriteWPA` writes a raw key unquoted and refuses other 64-character values (round trip through `WPAConfigRead`)

## 3. Config merge in the API server

- [x] 3.1 `HandlePostConfig`: load and leniently parse `SD:/raspir-blaster.conf` as the base (defaults if missing), apply given fields with `ConfigApplyField`, collect invalid fields as before
- [x] 3.2 Wi-Fi: keep the current PSK (and `bPSKIsHex`) when `wifi_ssid` equals the current SSID and `wifi_password` is omitted; empty `wifi_password` → open network
- [x] 3.3 Build all targets without warnings (`make`), `make test` green
- [x] 3.4 Hardware check with `curl`: the spec scenarios "Omitted keys keep their value", "Empty value clears a key", "Wi-Fi password kept", "Two saves before a restart"

## 4. mDNS and Home Assistant link

- [x] 4.1 Discovery tests: `configuration_url` in both payloads, identical device objects, payload still fits with `255.255.255.255`
- [x] 4.2 `DiscoveryBuildPayload`/`DiscoveryBuildEventPayload`: new `pConfigurationURL` parameter in the `device` object
- [x] 4.3 `CIRMqttClient`: build `http://<ip>/` from the net config on connect and pass it
- [x] 4.3a Hardware: the device page in Home Assistant shows "Visit" and opens the web page
- [x] 4.4 `CKernel`: add `path=/` to the mDNS TXT records
- [x] 4.4a Hardware: `dns-sd -L` shows the `path=/` record

## 5. Mock server for page development

- [x] 5.1 `scripts/web-mock.py` (stdlib only): serve `src/web/index.html`, `GET /api/status` and `GET`/`POST /api/config` with in-memory state, the merge rule, `--mode setup|normal`, `--ota-password`, 1 s delay on a wrong password
- [x] 5.2 Mock: `POST /api/update` (read the zip's manifest, answer `installed`/`confirm_required`/error by version and build), `confirm`, `cancel`, `restart` (refuse connections for 10 s)

## 6. The web page

- [x] 6.1 Page skeleton: header, segmented control and three views, the CSP meta, a `textContent`-only render helper
- [x] 6.1a Design tokens (D9): colour custom properties for light and dark, type scale, radii, group dividers, action and input styles, focus ring, `--heat` gradient; check AA contrast of every text/background pair in both themes
- [x] 6.1b Signature: generate the NEC pulse-train SVG in JS with the `--heat` gradient stroke, draw it once on load, static under `prefers-reduced-motion`; status light component (colour + label, slow blink in setup mode only)
- [x] 6.2 Status section: poll `GET /api/status` every 5 s while visible (3 s timeout), "unreachable" state, mode badge; status-only notice when `update_enabled` is false in normal mode
- [x] 6.3 Password dialog (`<dialog>`): kept in a closure variable only, asked on first need, reset and re-asked on 403 "wrong password"; never asked in setup mode
- [x] 6.4 Config form: load (GET in setup mode, password-only POST in normal mode), fill every key and the Wi-Fi fields, secret fields with "unchanged (set)"/"not set" placeholder and a "remove" checkbox
- [x] 6.5 Config form: client-side checks from the device-config constraint table; build the request from changed fields only (secrets per design D4, the Wi-Fi group only if changed)
- [x] 6.6 Config form: warnings for `device_id`, `topic_base` and removing `ota_password`; mark the fields of a 400 answer; "saved" message with "Restart now"
- [x] 6.7 Firmware section: file picker (`.zip`, ≤ 8 MB check), XHR upload with progress bar and "checking…" phase, handling of `installed`, error and non-200
- [x] 6.8 Firmware section: `confirm_required` panel (both versions, reason in words, "Install anyway"/"Cancel" with the token)
- [x] 6.9 Restart/reconnect flow: poll every 2 s up to 120 s, show the new version after an update; setup mode or changed `device_id` → show `http://<device_id>.local/` and the rejoin hint
- [x] 6.10 Run the whole page against the mock in Chrome, at 360 px width, in setup and normal mode, and with an SSID of `<img src=x onerror=alert(1)>`
- [x] 6.10b Same check in Safari (macOS and iOS) and Firefox
- [x] 6.10a Design review: screenshots of every view in light and dark at 360 px and 1280 px against the mock; critique against D9 (one accent, no stray decoration, copy in sentence case, focus visible, keys ≥ 44 px) and fix what fails
- [x] 6.11 Remove the spike padding; check the final page stays under the 40 KB budget (`make`)

## 7. Hardware tests

- [x] 7.1 Zero W in setup mode: phone joins the AP, opens `http://192.168.4.1/`, configures broker and Wi-Fi, restarts; device joins the home network and MQTT
- [x] 7.2 Normal mode: change `mqtt_host` only from the page, restart; MQTT credentials are unchanged
- [x] 7.3 Firmware update from the page with a newer release zip and with the same release (confirm and cancel paths); the version shown after the reconnect is right
- 7.4 (Pi 4 or Pi 3 B over Ethernet) moved to `verify-ir-blaster-hardware`, group 12 (tasks 12.1–12.3).

## 7b. Found during the hardware tests

- [x] 7b.1 Start the API server once the network has an IP address (Circle's listener fixes its checksum IP at creation; before, every connection got a RST in normal mode)
- [x] 7b.2 Read the configuration back from the card, not from the running configuration (a reload after a save showed old values)
- [x] 7b.3 Write `wpa_supplicant.conf` in the format of `wpa_supplicant.conf.example` (the Raspberry Pi OS format made the Zero W boot-loop)

## 8. Documentation

- [x] 8.1 `docs/api.md`: the page at `/`, the new `POST /api/config` merge rule (omitted keeps, empty clears, Wi-Fi password kept), `path=/` TXT record; remove "There is no web page"
- [x] 8.2 README: "Web page" section (how to open it in both modes, `ota_password` needed in normal mode, plain HTTP note) and update the setup steps to use the page
- [x] 8.3 `CHANGELOG.md` `[Unreleased]`: Added (web page, HA "Visit" link, mDNS `path`), Changed (`POST /api/config` merge rule)
- [x] 8.4 `CLAUDE.md`: mention `src/web/`, `webpage.h` generation and `scripts/web-mock.py`
- [x] 8.5 `openspec validate add-web-ui --strict` passes
