## Why

Configuring `raspir-blaster` and updating its firmware currently needs `curl` against the HTTP API (`docs/api.md`) or editing files on the SD card. The planned companion app does not exist. A web page served by the device itself lets any user with a browser (phone or computer) set up and maintain the device, in normal mode on the home network and in setup mode on the device's own access point.

## What Changes

- The firmware serves one self-contained web page (HTML, CSS and JavaScript in a single file, no external resources) at `GET /` and `GET /index.html`. It is embedded in the kernel image at build time from `src/web/index.html`.
- The page has three parts:
  - **Status:** the fields of `GET /api/status`, refreshed periodically.
  - **Configuration:** a form for every `raspir-blaster.conf` key and the Wi-Fi network (SSID, password, country). It saves via `POST /api/config` and offers "Restart to apply" (`POST /api/restart`).
  - **Firmware update:** select a release zip, upload it with a progress bar, handle `confirm_required` (show both versions and the reason, then Confirm or Cancel), and wait until the device is back with the new version.
- The page has a professional, distinctive design of its own: “infrared made visible”: thermal-camera colours used sparingly, an infrared pulse train as its signature, status lights, and light and dark themes. It is not themed after any kind of appliance, because the blaster works with any device that has an IR remote. It uses system fonts only, so it stays offline-capable and within its size budget.
- In normal mode the page asks for `ota_password` once. It keeps the password only in the page's memory (no cookie, no storage) and sends it as the `password` form field, as the API already requires. Without `ota_password` configured, the page shows status only and explains how to enable configuration and updates.
- `POST /api/config` changes its merge rule. The API has no external clients yet, so this needs no compatibility handling.
  - Old rule: every field not given falls back to its default.
  - New rule: the request starts from the current `raspir-blaster.conf` on the card. A field that is omitted keeps its current value. A field given with an empty value removes an optional key, so the default applies.
  - The same rule applies to `wifi_password`. When it is omitted and the SSID is unchanged, the current Wi-Fi password is kept.
  - This is needed because the API never returns secrets: a form that edits only `mqtt_host` must not erase `mqtt_password`.
  - In setup mode without a configuration file the result is the same as before.
- `GET /` no longer answers the JSON 404. Every other unknown path still does.
- mDNS: the `_http._tcp` service gets the TXT record `path=/`, so Bonjour browsers open the page directly.
- Home Assistant discovery: the device object gets `configuration_url` `http://<ip>/`, so the device page in Home Assistant links to the web page ("Visit").
- `docs/api.md`, README and CHANGELOG are updated.
- A small mock API server for developing the page without hardware (`scripts/web-mock.py`) is added.

## Capabilities

### New Capabilities
- `web-ui`: the embedded web page. Covers serving, the visual design, the status view, the configuration form, the firmware update flow, password handling in the browser, and size and offline constraints.

### Modified Capabilities
- `web-update`: the "HTTP API" requirement changes (`GET /` serves the page, so the unknown-path scenario moves to another path). The "Configuration endpoints" requirement changes (`POST /api/config` merges with the current file: omitted keeps, empty clears; the Wi-Fi password is kept when the SSID is unchanged).
- `connectivity`: the "Local network announcement" requirement changes (TXT record `path=/`).
- `ha-discovery`: the "Device metadata" requirement changes (`configuration_url`).

## Impact

- **Code:**
  - `src/web/index.html` (new).
  - Build step generating `build/generated/webpage.h`.
  - `src/fw/apiserver.cpp`: serve the page; raise the content buffer from 4 KB to fit the page.
  - `HandlePostConfig`: merge with the file.
  - `src/core/wpareader`: return the PSK internally for "keep".
  - `src/core/configwriter`: write a merged config.
  - `src/core/discovery`: `configuration_url`.
  - `CKernel` mDNS TXT records.
- **Tests:**
  - Host tests for merge semantics and `configuration_url`.
  - A shell test for the page budget: size limit and no external URLs.
- **Memory:** the page (budget 40 KB after stripping) lives in the kernel image. Each HTTP worker's content buffer grows to 48 KB (up to 10 workers, about 480 KB, fine on 512 MB boards).
- **No new dependencies:** plain HTML, CSS and JavaScript, no framework, no CDN. Setup mode has no internet.

## Non-goals

- HTTPS or certificate handling. Plain HTTP stays, as for the API; this is documented.
- Live apply of configuration without a restart.
- Learning or sending IR codes from the web page. The Home Assistant scripts cover learning.
- Wi-Fi network scan (pick from a list). The SSID is typed in.
- Captive portal (DNS hijacking in setup mode) and a WPA2-protected setup access point.
- Log viewer, file manager, or editing `config.txt` and other boot files.
- Translations. The page is English only.
- User accounts, sessions or cookies. `ota_password` stays the only credential.
- Gzip-compressed delivery. Circle's `CHTTPDaemon` cannot send a `Content-Encoding` header.
- Changing the existing JSON API beyond the `POST /api/config` merge rule.
