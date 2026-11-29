## Context

`add-web-update` gave the firmware a JSON-only HTTP API (`CApiServer : CHTTPDaemon`, port 80). It covers status, configuration, firmware update and restart, in normal and setup mode, and it explicitly left HTML out. This change adds the missing user interface: one page served by the device. Its requirements are in `specs/web-ui`; the API changes it needs are in `specs/web-update`.

Constraints from Circle (`toolchain/circle/lib/net/httpdaemon.cpp`, Step51.1.1):
- `Worker()` sends the whole body with one `CSocket::Send (m_pContentBuffer, n, MSG_DONTWAIT)`. The body must fit the content buffer, which has `nMaxContentSize` bytes and is allocated per worker, for up to 10 workers. `CTCPConnection` queues outgoing data up to `TCP_CONFIG_TX_THRESHOLD` (64 KB); with `MSG_DONTWAIT` it queues and returns without waiting.
- The response header is fixed: `Content-Type` (ours), `Content-Length`, `Connection: close`. There is no hook for `Content-Encoding`, `Cache-Control`, `Content-Security-Policy` or `X-Frame-Options`.
- Request headers and the method are not visible to `GetContent()`. A GET has `pFormData == ""`.
- Today `API_MAX_CONTENT_SIZE` is 4096.

The API never returns secrets, and `POST /api/config` currently starts from the defaults (design D6 of `add-web-update`). A form that shows the current configuration can therefore not save one field without wiping the passwords it cannot see.

## Goals / Non-Goals

**Goals:**
- Everything a user does today with `curl` or by editing the card can be done from a browser: status, all `raspir-blaster.conf` keys, Wi-Fi, firmware update, restart.
- The same page works in setup mode (no internet, open AP) and in normal mode (behind `ota_password`).
- No new runtime dependency and no build-tool dependency beyond what macOS ships (`xxd`, `sh`).
- Hardware-independent logic (config merge, `configuration_url`) is host-tested in `src/core`.

**Non-Goals:**
- See the proposal: no HTTPS, no live apply, no IR learning, no Wi-Fi scan, no captive portal, no log viewer, no translations, no accounts or cookies, no gzip.

## Decisions

### D1 — One hand-written HTML file, embedded at build time
`src/web/index.html` holds the markup, an inline `<style>` and an inline `<script>`. It uses plain JavaScript (ES2017: `fetch`, `async`/`await`, `<dialog>`) with no framework and no build step of its own. The top-level Makefile gets a `web-header` step, run like `version-header`. It calls `scripts/embed-web.sh`, which does three things:
1. Strips indentation, blank lines, HTML comments and whole-line `//` comments (the source stays commented; the page must not rely on leading whitespace), then checks the budget. It fails if the result is over 40 KB, or if it finds a `src=`/`href=` with `http:`, `https:` or `//`, a CSS `url(` with a scheme, or an `@import`.
2. Writes `build/generated/webpage.h` with `xxd -i` (`static const unsigned char s_WebPage[]`, `s_WebPage_len`).
3. Replaces the header only when its content changed, and then deletes the objects that depend on it (the same approach as `firmware_version.h`, because of make 3.81's one-second timestamps).

`tests/scripts/test-embed-web.sh` runs the script on good and bad sample pages, so `make test` covers the check.
*Alternatives:*
- A minifier or bundler: rejected. It would add a Node or Python dependency to the firmware build; the `awk` strip above is enough.
- *Budget 32 KB (first plan)*: raised to 40 KB once the page existed. The complete page is about 33 KB stripped, and cutting the copy or the checks to fit an estimate would hurt the page more than 8 KB of flash. The response buffer grows to 48 KB per worker. The hardware spike (task 1.6) checks the larger single `Send()`.
- Several static files (CSS, JS, page): rejected. That means more requests and more dispatch code for no gain.
- Storing the page on the SD card: rejected. It could drift from the firmware version, and a firmware update installs only the kernel image.

### D2 — Serving the page from `CApiServer`
`GetContent()` checks `/` and `/index.html` before the API paths. It copies `s_WebPage` into `pBuffer`, sets `*ppContentType = "text/html; charset=utf-8"` and returns `HTTPOK`. `API_MAX_CONTENT_SIZE` grows to 48 KB. A `static_assert (sizeof s_WebPage <= API_MAX_CONTENT_SIZE)` turns a page that outgrows the buffer into a compile error instead of a truncated page. The existing activity timestamp (setup-mode timeout) is updated for page requests too. Every other path keeps the JSON 404.

A CSP cannot be sent as a header, so the page carries `<meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:">`. With it, a mistake can't make the page load anything from another host, and `fetch` can only reach the device.
*Alternative:* a separate `CHTTPDaemon` subclass for the page on the same port. Rejected: one port has only one listener.

### D3 — `POST /api/config` merges with the file on the card
`HandlePostConfig` reads `SD:/raspir-blaster.conf` (if present) and parses it leniently with `ConfigParse` into the base `TConfig` (invalid keys fall back to their defaults, as at boot). It then applies the request field by field with a new core function, `ConfigApplyField (pKey, pValue, pConfig)`:
- an empty value resets the key to its default and clears the `bHas…` flags. For `mqtt_host`, an empty value is invalid.
- any other value goes through `ConfigValidateField`.

It merges with the **file**, not the `TConfig` the firmware booted with. That way two saves before a restart accumulate, and a save never brings back values the user already changed on disk.

Wi-Fi: `WPAConfigRead` additionally returns the current PSK in a new field, `TWiFiStatus::PSK`. That field is used internally only, and `WriteConfigJSON` never writes it. When `wifi_ssid` equals the current SSID and `wifi_password` is omitted, the current PSK is reused. A raw key (64 hex digits, unquoted in hand-written files) is passed through. No flag is needed for it: wpa_supplicant passphrases have at most 63 characters, so `ConfigPSKIsRawKey` recognises a raw key by its form, and `ConfigWriteWPA` writes it unquoted. A `psk=` line in any other unquoted form counts as "set but unknown", and keeping it is refused with `wifi_password` listed as invalid. `raspir-blaster.conf` is written only if one of its keys was given; both files are rendered before either is written, so a value the writers refuse is a 400 that changes nothing.

`ConfigApplyField` and the PSK handling live in `src/core` and get host tests: keep, set, clear, empty `mqtt_host`, hex PSK round trip.
*Alternatives:*
- Returning secrets to the page: rejected, because the spec forbids it.
- A special "unchanged" marker value such as `********`: rejected. It is ambiguous for a real password and leaks the rule into every client.

### D4 — Page structure and state
One page with three views (Status, Settings, Firmware), switched with a segmented control below the header. The visual design follows D9.
- **Mode.** The page reads `GET /api/status` first. `mode` and `update_enabled` decide what is shown: setup mode shows everything without a password; normal mode without `ota_password` shows status and the explanation only.
- **Password.** `let password = null` in the script's closure. A `<dialog>` asks for it when an action needs it. On a 403 "wrong password" the variable is reset and the dialog shown again. There is no storage API: no cookie, `localStorage` or `sessionStorage`.
- **Form.** It is filled from the config response. Secret fields are empty inputs with a placeholder "unchanged (set)" or "not set", plus a "remove" checkbox. On save, only fields whose value differs from the loaded one are sent, plus a secret with a non-empty input or a checked "remove" (sent empty), plus the Wi-Fi group (SSID, country and password if entered) when any Wi-Fi field changed. Client-side checks copy the constraint table of `device-config`; the server's `"fields"` list is still applied.
- **Output.** All dynamic text goes through `textContent` or `value`, never `innerHTML` (spec: safe display).
- **Polling.** Status is polled every 5 s while `document.visibilityState === "visible"`, with `fetch` plus an `AbortController` (3 s timeout).

### D5 — Firmware upload with progress
`XMLHttpRequest` with `FormData` (`file`, `password`) and `upload.onprogress`, because `fetch` has no upload progress. Files over 8 MB are refused before sending. After the upload completes the bar switches to "checking…", since validation (inflate and SHA-256) takes seconds on a Zero W. The answer is handled as the spec says. A non-200 status (413 from Circle) is reported as "refused, nothing changed" without parsing the body. Confirm and Cancel use the token in a `POST`. After `installed`, the reconnect loop (D6) starts.

### D6 — Restart and reconnect
After `restarting` or `installed`, the page waits 3 s and then polls `GET /api/status` every 2 s for up to 120 s, and reports what it finds. In setup mode, or when `device_id` was changed, the page does not poll, because the old address will not come back. It shows `http://<device_id>.local/` (built with `textContent`) and tells the user to rejoin their home network.

### D7 — Integrations: mDNS `path=/` and HA `configuration_url`
- **mDNS.** `CKernel` adds `"path=/"` to the TXT array (5 of at most 10 records).
- **Home Assistant.** `DiscoveryBuildPayload` and `DiscoveryBuildEventPayload` get a `pConfigurationURL` parameter and add it to the `device` object. `CIRMqttClient` builds `http://<ip>/` from `CNetConfig::GetIPAddress()` when it connects, before publishing discovery.

The IP address is used rather than `<device_id>.local`, because Home Assistant in Docker or HA OS often cannot resolve mDNS names. The discovery tests get the new field and a long-IP size check.

### D8 — Development without hardware: `scripts/web-mock.py`
This is a Python 3 standard-library server. It serves `src/web/index.html` at `/` and fakes every `/api/*` endpoint with in-memory state:
- the mode is set by flag (`--mode setup|normal`, `--ota-password`), along with whether `ota_password` is set,
- it adds the 1 s wrong-password delay,
- it applies the merge rule of D3, and inspects an uploaded zip for its manifest so that `installed` and `confirm_required` can be exercised,
- it simulates a restart by refusing connections for 10 s.

It is a development aid only: not part of `make` or CI, and run as `python3 -I scripts/web-mock.py`.

### D9 — Visual design: infrared made visible
**Subject.** `raspir-blaster` connects Home Assistant to anything with an infrared remote: TV, air conditioner, fan, projector, lights, an amplifier. The page must not favour one kind of device. Its users are home-automation tinkerers, usually on a phone. Its job is to get the device online and keep it updated. The design therefore takes its cues from infrared itself, not from any appliance. Infrared is light nobody can see, and the page shows it the way an infrared (thermal) camera does: deep indigo through magenta to orange and yellow. Calm, cool neutrals carry everything else.

**Colour tokens** (CSS custom properties, light / dark):

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `--bg` | `#F6F5FA` | `#16132A` | page background (cool, slightly violet; the dark theme is the cold end of the thermal scale, not grey-black) |
| `--surface` | `#FFFFFF` | `#1F1B38` | the one surface per view, inputs |
| `--line` | `#DDDAE8` | `#332E52` | dividers between groups, input borders |
| `--ink` | `#1D1838` | `#ECEAF6` | text |
| `--ink-soft` | `#5D5878` | `#A6A1C2` | secondary text, units, hints |
| `--ir` | `#B4175F` | `#FF5C8A` | the one accent: primary action, focus ring, active segment |
| `--heat` | `#3B0F70 → #B4175F → #F1711F → #FCCB3A` | same | thermal gradient, used **only** on the pulse train and the upload progress, where it means "signal" |
| `--ok` / `--warn` / `--err` | `#1A7A43` / `#A86200` / `#C62828` | `#45D483` / `#F5B041` / `#FF6B5E` | status lights, always with a label |

**Type.** System stacks only, with no font files: they cost budget, and setup mode has no internet.
- Display (device name, view titles): `system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`, weight 700, tracking −0.02em.
- Body and labels: the same stack, 16 px / 1.5.
- Readouts (version, IP, uptime): the same face with `font-variant-numeric: tabular-nums`, 20 px, with the unit in `--ink-soft`. No monospace face.
- Scale, ratio 1.25: 13 / 16 / 20 / 25 / 31 px. Sentence case throughout, no all-caps labels.

**Layout.** One left-aligned column, `max-width: 40rem`, centred on wide screens, 16 px gutters at 360 px.

```
┌──────────────────────────────────────┐
│ living-room-ir             ● Online  │  device name (display 31) + status light
│ Raspberry Pi Zero W, 2026.12.0       │  ink-soft
│ ▁▁█████▁▁▁██▁█▁█▁▁▁█▁██▁█▁▁█▁▁▁▁▁▁   │  IR pulse train in the thermal gradient (signature)
│                                      │
│ ( Status )( Settings )( Firmware )   │  segmented control
│ ╭──────────────────────────────────╮ │
│ │ Home Assistant      ● Connected  │ │  one surface per view; readout rows:
│ │ Network             Wi-Fi        │ │  label left, value right, tabular numerals
│ │ Address             192.168.1.42 │ │
│ │ Running for         3 d 4 h      │ │
│ ╰──────────────────────────────────╯ │
│ Settings view: groups on the surface │  groups separated by a --line rule and
│ "Home Assistant connection", "Wi-Fi",│  a group heading, not by separate cards
│ "Device", "Access protection"        │
│                    ( Save settings ) │  primary action in --ir
└──────────────────────────────────────┘
```

**Shapes.** The radius shows hierarchy instead of being one value everywhere: actions and the segmented control are pills (999 px), each view's surface 16 px, inputs 10 px. There are no drop shadows: surfaces separate from the background by colour alone.

**Signature.** The header pulse train is an inline SVG path generated in JavaScript from a real NEC frame: a 9 ms mark and 4.5 ms space, then 32 bits. It is generated rather than stored, which is cheaper than a stored path. The stroke uses the `--heat` gradient. On load it draws once from left to right with `stroke-dashoffset` (about 900 ms); with `prefers-reduced-motion` it is drawn static. During a firmware upload the progress bar reuses the motif: the pulse train fills with the gradient as bytes go out. This is the only decorative motion. The status light blinks only in setup mode, matching the device's own slow ACT LED pattern.

**Copy.** Device-neutral and named by what the user gets:
- views: "Status", "Settings", "Firmware"
- groups: "Home Assistant connection", "Wi-Fi", "Device", "Access protection"
- actions: "Save settings" → "Settings saved. Restart to apply them.", "Restart now", "Upload firmware", "Install anyway", "Keep current version"

Errors say what happened and what to do, for example: "The file is for a Compute Module 4 with eMMC. Download the SD card release instead."

*Alternatives considered:*
- An appliance look (hi-fi front panel, remote-control keys): rejected, because the blaster serves any kind of device, and an appliance theme would suggest it is made for one.
- A dark "terminal / hacker" look (near-black with a neon accent): rejected as a generic default.
- A SaaS card dashboard (many identical shadowed cards): rejected for the same reason, and because cards add bulk on a phone.
- An embedded web font: rejected, because a subset WOFF2 costs 5–15 KB of the 40 KB budget for little gain over tabular system numerals.

## Risks / Trade-offs

- [One `Send()` of up to 40 KB with `MSG_DONTWAIT` has not been tried with Circle's TCP on the Zero W's Wi-Fi] → the first implementation task is a hardware spike that serves a 40 KB test page. If it truncates, the fallback is to lower the page budget, or to send through `MSG_MORE` chunks from a `Worker` override. That override is impossible today, so the budget would be the remaining lever.
- [Memory: a 48 KB content buffer per worker, up to 10 workers, about 480 KB] → acceptable on 512 MB boards. Upload memory is unchanged.
- [No security headers (X-Frame-Options, CSP header): another site could frame the page (clickjacking)] → every state-changing action in normal mode needs the password typed into the page's own dialog, and the meta CSP limits what the page itself loads. Accepted for a home LAN; documented.
- [Cross-site POST from another web page in the same browser (CSRF)] → normal mode needs `ota_password`, which another site doesn't know. In setup mode the API is open anyway, by the existing design.
- [Polling keeps the setup access point open while the page is visible, because every request resets the 30-minute timer] → intended: someone is actively using it. Polling stops when the tab is hidden, so the timeout still applies to a forgotten phone.
- [Plain HTTP: `ota_password` and the Wi-Fi password travel unencrypted in the LAN or over the open AP] → unchanged from the API, documented in the README. HTTPS is a non-goal.
- [40 KB limits the page's features] → enough for vanilla JS. The budget is enforced by the build, so growth is a conscious decision.
- [A browser could show a stale page after a firmware update] → without `Last-Modified` or `ETag`, browsers don't apply heuristic caching and refetch. A manual reload is the fallback.

## Migration Plan

Existing devices get the page with the next firmware update, either through `POST /api/update` with `curl` or by copying the release to the card. There is nothing to migrate on the card. Devices without `ota_password` show a status-only page until one is added to `raspir-blaster.conf`. Rollback: install the previous release. The API has no external clients yet, so the change to the merge rule needs no compatibility handling.

## Open Questions

- None blocking. The hardware spike (D2 risk) confirms the 40 KB budget.
