## MODIFIED Requirements

### Requirement: HTTP API
Once its network is up (normal mode) or its access point is open (setup mode), the firmware SHALL serve an HTTP API on TCP port 80 under `/api/`, next to the web page at `/` and `/index.html` (see web-ui). Requests SHALL carry parameters as `application/x-www-form-urlencoded` (at most 2 KB) or, for uploads, `multipart/form-data`. Every API response the firmware itself decides on SHALL be a JSON object with `Content-Type: application/json`, HTTP status 200 and at least the field `"result"`.

Circle's `CHTTPDaemon` always substitutes its own generic HTML page for any non-200 response and offers no hook to replace it. So errors SHALL also be answered with status 200 and SHALL be distinguished only by the JSON body: `"result":"error"`, a numeric `"status"` and a `"message"`. The `"status"` carries the error's logical HTTP status:
- 400: invalid request,
- 403: wrong or missing password, or not allowed in this mode,
- 404: unknown path (any path other than `/`, `/index.html` and the API endpoints),
- 409: update already in progress.

The one exception is a `POST /api/update` body over 8 MB. Circle's daemon rejects it before the firmware's own request handling runs, so that response is a real HTTP 413 with Circle's own HTML body, not JSON. Responses SHALL never contain the values of `mqtt_password`, `ota_password` or the Wi-Fi password.

#### Scenario: Unknown path
- **WHEN** a client requests `GET /nope`
- **THEN** the response has HTTP status 200 and a JSON body with `"result":"error"`, `"status":404`

#### Scenario: Root serves the page
- **WHEN** a client requests `GET /`
- **THEN** the response is the web page (`text/html`), not a JSON error

### Requirement: Configuration endpoints
`GET /api/config` SHALL work in setup mode only (403 in normal mode) and SHALL require no password. A GET request has no body and the firmware exposes no request headers, so a password would have nowhere to go but the URL, which leaks into logs, browser history and proxies.

`POST /api/config` SHALL be available in both modes. In setup mode it needs no password. In normal mode it SHALL require the form field `password` to equal `ota_password`, under the same rules as [Password in normal mode](#requirement-password-in-normal-mode): 403 without `ota_password` configured, 403 after a 1 s delay on a wrong password. A `POST /api/config` request whose only field is `password` (no `raspir-blaster.conf` or Wi-Fi field) SHALL change nothing and instead answer as `GET /api/config` would. This is the normal-mode way to read the configuration.

- **Reading.** `GET /api/config` and a password-only `POST /api/config` SHALL return the values of all `raspir-blaster.conf` keys and the Wi-Fi `ssid` and `country` as they are on the card, which is what applies after the next restart and what a write merges with. Without a `raspir-blaster.conf` on the card, they SHALL return the configuration the device is running with. `mqtt_password`, `ota_password` and the Wi-Fi password SHALL be replaced by a flag whether they are set.
- **Writing.** `POST /api/config` with at least one `raspir-blaster.conf` or Wi-Fi field SHALL accept the `raspir-blaster.conf` keys and `wifi_ssid`, `wifi_password` and `wifi_country` (two letters).
  - **Merge.** It SHALL start from the values in the `raspir-blaster.conf` currently on the card, or from the defaults if there is none. Keys in that file that are invalid count as absent.
    - A key omitted from the request SHALL keep its current value.
    - A key given with a non-empty value SHALL be set to it.
    - A key given with an empty value SHALL be removed, so its default applies. For `mqtt_host`, which has no default, an empty value SHALL be invalid.
  - **Validation.** It SHALL validate the result with the same rules as the configuration file (see device-config). If any given value is invalid, it SHALL refuse the request with `"status":400` and a list of the invalid fields.
  - **Wi-Fi.** `wpa_supplicant.conf` SHALL be written only if `wifi_ssid` is given:
    - with WPA2-PSK and the given `wifi_password` if one is given and non-empty,
    - as an open network if `wifi_password` is given empty,
    - with the current password if `wifi_password` is omitted and `wifi_ssid` equals the currently configured SSID,
    - as an open network if `wifi_password` is omitted and the SSID differs.
  - **Result.** Each file SHALL be written via a temporary file and rename. The answer SHALL be `"result":"saved"`. The new configuration SHALL take effect after `POST /api/restart`. Two saves before a restart SHALL accumulate, because the second one merges with the file the first one wrote.

#### Scenario: Configure a Zero W
- **WHEN** in setup mode a client posts `mqtt_host=192.168.1.10`, `wifi_ssid=Home`, `wifi_password=secret123`, `wifi_country=DE` and then calls `POST /api/restart`
- **THEN** the card contains a `raspir-blaster.conf` with that `mqtt_host` and a `wpa_supplicant.conf` for the network "Home", and after the restart the device joins "Home" and connects to MQTT

#### Scenario: Invalid value
- **WHEN** a client posts `mqtt_port=70000`
- **THEN** the response has `"status":400` listing `mqtt_port`, and no file is changed

#### Scenario: Omitted keys keep their value
- **WHEN** the card's configuration has `mqtt_user=ha` and `mqtt_password=pw123456`, and a client in normal mode posts only `password` and `mqtt_host=192.168.1.20`
- **THEN** the written `raspir-blaster.conf` has the new `mqtt_host` and still `mqtt_user=ha` and `mqtt_password=pw123456`

#### Scenario: Empty value clears a key
- **WHEN** a client posts `mqtt_password=` (empty)
- **THEN** the written `raspir-blaster.conf` has no `mqtt_password`, and the other keys are unchanged

#### Scenario: Empty mqtt_host
- **WHEN** a client posts `mqtt_host=` (empty)
- **THEN** the response has `"status":400` listing `mqtt_host`, and no file is changed

#### Scenario: Wi-Fi password kept
- **WHEN** `wpa_supplicant.conf` is configured for "Home", and a client posts `wifi_ssid=Home` and `wifi_country=AT` without `wifi_password`
- **THEN** the written `wpa_supplicant.conf` has the country `AT` and still the previous password for "Home"

#### Scenario: Two saves before a restart
- **WHEN** a client posts `mqtt_port=1884` and then, without a restart, `ir_frame_gap_ms=20`
- **THEN** the card's `raspir-blaster.conf` has both `mqtt_port=1884` and `ir_frame_gap_ms=20`

#### Scenario: Reading after a save
- **WHEN** the device booted with `ir_frame_gap_ms=16`, a client posts `ir_frame_gap_ms=15`, and then reads the configuration without a restart
- **THEN** the response has `"ir_frame_gap_ms":15`

#### Scenario: Secrets not returned
- **WHEN** a client requests `GET /api/config` after a password was saved
- **THEN** the response contains `"mqtt_password_set":true` but not the password

#### Scenario: Normal mode requires the password
- **WHEN** a client calls `POST /api/config` on a device in normal mode without `password`
- **THEN** the response has `"status":403` and no file is changed

#### Scenario: Reading in normal mode
- **WHEN** a client in normal mode calls `POST /api/config` with only `password` (correct) and no other field
- **THEN** the response is the current configuration (as `GET /api/config` returns in setup mode), and no file is changed

#### Scenario: GET never carries a password
- **WHEN** a client calls `GET /api/config` on a device in normal mode
- **THEN** the response has `"status":403`, regardless of any query parameter, and no file is changed
