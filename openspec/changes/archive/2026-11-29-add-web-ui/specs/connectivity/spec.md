## MODIFIED Requirements

### Requirement: Local network announcement
Once the network is up (normal mode) or the access point is open (setup mode), the firmware SHALL announce itself with mDNS (Bonjour):
- it SHALL answer queries for `<hostname>.local` with its IPv4 address; if another host already uses that name, it SHALL use `<hostname>-2.local` (and so on) and log the name it uses,
- it SHALL publish a DNS-SD service of type `_http._tcp` on port 80 named `raspir-blaster (<device_id>)`, with TXT records `version=<firmware version>`, `board=<board name>`, `mode=normal` or `mode=setup`, `api=/api/` and `path=/` (the web page, opened by Bonjour-aware browsers).

#### Scenario: Open by name
- **WHEN** the device `pi-zero-ir` is running and a Mac on the same network requests `http://pi-zero-ir.local/api/status`
- **THEN** the status is returned

#### Scenario: Service browsing
- **WHEN** `dns-sd -B _http._tcp` runs on a Mac on the same network
- **THEN** the list contains "raspir-blaster (pi-zero-ir)", and `dns-sd -L` on it shows port 80 and the version, board, mode, api and path TXT records

#### Scenario: Name conflict
- **WHEN** two devices with the same `device_id` are on the network
- **THEN** the second one answers to `<hostname>-2.local` and logs that name

#### Scenario: Setup mode
- **WHEN** a phone has joined the setup access point
- **THEN** `<hostname>.local` resolves to 192.168.4.1 and the service has `mode=setup`
