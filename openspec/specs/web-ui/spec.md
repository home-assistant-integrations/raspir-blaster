# web-ui Specification

## Purpose
The web page the device serves at `/`. With it, a user with any browser, including a phone on the setup access point without internet, can see the device's status, change every setting and install firmware updates. It covers how the page is served and its size limit, the status, settings and firmware views, password handling in the browser, safe display of device data, and its visual design.
## Requirements
### Requirement: Serving the web page
The firmware SHALL serve one web page at `GET /` and `GET /index.html` in both normal and setup mode, whenever the HTTP API is served. It SHALL need no password. The response SHALL have HTTP status 200 and `Content-Type: text/html; charset=utf-8`. The page SHALL be a single file with its CSS and JavaScript inline. It SHALL be compiled into the kernel image from `src/web/index.html` at build time.

The page SHALL reference no external resource: no URL with a scheme or host, no web font, no CDN. It SHALL therefore work in setup mode, where there is no internet access. The page SHALL carry a `Content-Security-Policy` meta element that allows network requests only to its own origin (`default-src 'self'`, with inline script and style allowed). The embedded page SHALL be at most 40 KB, measured after the build has removed indentation, blank lines and comments.

#### Scenario: Open the page in normal mode
- **WHEN** a browser on the home network opens `http://<device_id>.local/`
- **THEN** the page loads with status 200 and `text/html`, and the browser requests no other host

#### Scenario: Open the page in setup mode
- **WHEN** a phone joined to the setup access point opens `http://192.168.4.1/`
- **THEN** the page loads and works without internet access

#### Scenario: Size budget
- **WHEN** the firmware is built
- **THEN** the build fails if the embedded page (after stripping) is larger than 40 KB, or loads anything from another host: a `src` or `href` attribute, a CSS `url(...)` or an `@import` with a scheme or `//`

### Requirement: Status view
The page SHALL show the fields of `GET /api/status`: device ID, board, firmware version, build, mode, network, IP address, MQTT state, uptime and whether updates are enabled. It SHALL refresh them every 5 s while the page is visible. When the device does not answer, the page SHALL show that it is unreachable, without an error dialog, and SHALL keep retrying.

#### Scenario: MQTT goes down
- **WHEN** the page is open and the device loses its MQTT connection
- **THEN** within 10 s the page shows MQTT as disconnected

#### Scenario: Device offline
- **WHEN** the device is powered off while the page is open
- **THEN** the page shows "unreachable" and updates the status again once the device is back

### Requirement: Password handling in the browser
In setup mode the page SHALL never ask for a password. In normal mode the page SHALL ask for `ota_password` the first time an action needs it: loading the configuration, saving it, restarting, or uploading firmware. It SHALL send the password only as the `password` form field of POST requests, never in a URL. It SHALL keep it only in the page's memory: no cookie, no `localStorage` or `sessionStorage`, gone when the page is reloaded. On a `"status":403` "wrong password" answer, the page SHALL forget the password and ask again.

If `GET /api/status` reports `"update_enabled":false` in normal mode (no `ota_password` configured), the page SHALL show the status only. It SHALL explain that configuration and updates need an `ota_password` in `raspir-blaster.conf` on the SD card.

#### Scenario: Password asked once
- **WHEN** a user in normal mode enters the correct password to load the configuration and then saves it
- **THEN** the page asks for the password only once, and after a reload it asks again

#### Scenario: Wrong password
- **WHEN** the user enters a wrong password
- **THEN** after the device's 1 s delay the page reports the wrong password and asks again, and nothing changes on the device

#### Scenario: No ota_password configured
- **WHEN** the page is opened on a device in normal mode without `ota_password`
- **THEN** the page shows the status and the explanation, and offers no configuration, restart or update actions

### Requirement: Configuration form
The page SHALL offer a form with every `raspir-blaster.conf` key and the Wi-Fi fields (SSID, password, two-letter country). It SHALL load the current values: with `GET /api/config` in setup mode, or with a password-only `POST /api/config` in normal mode.

For `mqtt_password`, `ota_password` and the Wi-Fi password, the form SHALL show only whether a value is set. It SHALL offer to keep the current value (the field left empty, so the field is omitted from the request), set a new one, or remove it (an empty value is sent). The Wi-Fi fields SHALL be sent only if the user changed one of them.

Saving SHALL send the changed fields with `POST /api/config`. The page SHALL check each field against the constraints of the configuration file before sending, so obvious mistakes are flagged without a request. The device's answer SHALL still decide: on `"status":400` the page SHALL mark every field listed in `"fields"`.

Before saving, the page SHALL warn when:
- `device_id` changes: MQTT topics, the Home Assistant device and the `.local` name change,
- `topic_base` changes: learned IR buttons in Home Assistant keep sending to the old topic,
- `ota_password` is removed: configuration and updates from the page will be disabled after the restart.

After `"result":"saved"` the page SHALL say that the new configuration applies after a restart, and offer "Restart now".

#### Scenario: Change only the broker address
- **WHEN** a user in normal mode changes `mqtt_host` and saves, leaving the password fields untouched
- **THEN** the request contains `mqtt_host` and `password` only, and after the restart `mqtt_user` and `mqtt_password` are unchanged

#### Scenario: Remove the MQTT password
- **WHEN** the user chooses "remove" for the MQTT password and saves
- **THEN** the request contains `mqtt_password` with an empty value, and the configuration has no `mqtt_password` afterwards

#### Scenario: Invalid value from the device
- **WHEN** the device answers `"status":400` with `"fields":["mqtt_port"]`
- **THEN** the page marks the MQTT port field, and nothing on the device changes

#### Scenario: First setup on the access point
- **WHEN** a user in setup mode enters `mqtt_host`, a Wi-Fi SSID, password and country, saves and chooses "Restart now"
- **THEN** the device writes both files and restarts, and the page tells the user to rejoin their home network and open `http://<device_id>.local/`

### Requirement: Firmware update from the page
The page SHALL let the user pick a `.zip` file and upload it with `POST /api/update` as `multipart/form-data` (`file` and, in normal mode, `password`), showing upload progress. It SHALL refuse a file over 8 MB before uploading.

The page SHALL handle each answer:
- `"result":"installed"`: report it and wait for the device to come back (see "Restart and reconnect").
- `"result":"confirm_required"`: show the installed version, the uploaded version and the reason in words ("same version", "older version", "versions not comparable"), with "Install anyway" (`POST /api/update/confirm` with the token) and "Cancel" (`POST /api/update/cancel`).
- `"result":"error"`: show the message (e.g. wrong build, checksum mismatch).
- A non-200 HTTP status: report that the device refused the file and nothing changed.

#### Scenario: Newer release
- **WHEN** a user uploads a newer release zip for the device's build
- **THEN** the page shows the progress, reports the installation, and shows the new version once the device is back

#### Scenario: Same version
- **WHEN** the user uploads the release that is already installed
- **THEN** the page shows both versions with "same version" and installs only after "Install anyway"

#### Scenario: Wrong build
- **WHEN** the user uploads a `-cm4-emmc.zip` to a device with an SD card build
- **THEN** the page shows the device's error message, and nothing is installed

### Requirement: Restart and reconnect
After "Restart now", or after a firmware installation, the page SHALL poll `GET /api/status` every 2 s for up to 2 minutes. It SHALL report success once the device answers again. After an update it SHALL also show the version it now reports. If the device does not answer within 2 minutes, the page SHALL say so and suggest checking the device's LED and log. When the device was in setup mode, or `device_id` was changed, the page SHALL instead show the address under which the device will be reachable (`http://<new device_id>.local/`), because the current address no longer works.

#### Scenario: Restart in normal mode
- **WHEN** the user chooses "Restart now" in normal mode without changing `device_id`
- **THEN** the page shows that the device is restarting and, about 10–30 s later, that it is back

#### Scenario: Update does not come back
- **WHEN** the device does not answer within 2 minutes after an installation
- **THEN** the page says so and points to restoring `<image>.bak` as described in the README

### Requirement: Safe display of device data
The page SHALL insert every value it receives from the device as text, never as HTML: SSID, `device_id`, `topic_base`, `mqtt_host`, `mqtt_user`, versions and error messages. A value containing markup SHALL be displayed literally and SHALL NOT run script.

#### Scenario: SSID with markup
- **WHEN** the configured Wi-Fi SSID is `<img src=x onerror=alert(1)>`
- **THEN** the page shows that text literally in the SSID field, and no script runs

### Requirement: Visual design
The page SHALL have a distinctive, professional visual design built from the design system in design.md (D9), and not a browser-default or generic template look.
- **Theme.** It SHALL follow the system's light or dark appearance (`prefers-color-scheme`), with both themes designed.
- **Colour.** It SHALL use the defined colour tokens only. Text SHALL meet WCAG 2.1 AA contrast (4.5:1 for body text, 3:1 for large text and controls) in both themes.
- **Status lights.** They SHALL use colour as a meaning (green: connected or normal; amber: setup or attention; red: error or offline), and always together with a text label, never colour alone.
- **Fonts.** The page SHALL use system font stacks only, with no font files.
- **Signature element.** One header graphic draws an infrared pulse train (marks and spaces of a real IR frame). It SHALL be animated once on page load, and not at all with `prefers-reduced-motion: reduce`. No other decorative motion SHALL be used. Motion that answers an action (dialog opening, progress, saved confirmation) is allowed.
- **Controls.** Interactive controls SHALL have a visible keyboard focus indicator and a touch target of at least 44 × 44 px.
- **Copy.** Text SHALL use sentence case. Labels SHALL describe what the user gets, not the implementation; for example, "Home Assistant connection" rather than "MQTT config". An action SHALL keep its name through its flow ("Save settings" → "Settings saved").

#### Scenario: Dark mode
- **WHEN** the phone is set to dark appearance and the page is opened
- **THEN** the page uses the dark theme, and all text passes AA contrast

#### Scenario: Reduced motion
- **WHEN** the system setting "reduce motion" is on
- **THEN** the pulse train is drawn without animation, and nothing on the page moves by itself, except progress indicators while an action runs

#### Scenario: Status not by colour alone
- **WHEN** MQTT is disconnected
- **THEN** the status light turns red and its label reads "Home Assistant not connected"

#### Scenario: Keyboard use
- **WHEN** a user tabs through the page
- **THEN** every focused control shows a clearly visible focus ring

### Requirement: Usable on phones
The page SHALL be usable without horizontal scrolling at a viewport width of 360 px, and on current Safari (iOS, macOS), Chrome (Android, desktop) and Firefox. It SHALL use no browser feature unavailable in these browsers.

#### Scenario: Phone in setup mode
- **WHEN** the page is opened on a phone 360 px wide
- **THEN** all fields and buttons are reachable by vertical scrolling only

