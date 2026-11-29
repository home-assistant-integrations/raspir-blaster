## MODIFIED Requirements

### Requirement: Device metadata
Every discovery configuration SHALL include a `device` object with:
- `identifiers` `["<device_id>"]`,
- `name` `raspir-blaster (<device_id>)`,
- `model` `<board name> (Circle bare-metal)`,
- `manufacturer` `DIY`,
- `sw_version` set to the firmware version,
- `configuration_url` `http://<ip>/`, the device's current IPv4 address in dotted notation, pointing to its web page.

`<board name>` is the board model detected at runtime (e.g. `Raspberry Pi Zero W`, `Raspberry Pi 4 Model B`, `Compute Module 4`). The IP address SHALL be used rather than the `.local` name, because Home Assistant is often not able to resolve mDNS names. The discovery configurations are published again on every MQTT connect, so a changed address is picked up. The `device` object SHALL be identical in the sensor and the event configuration.

#### Scenario: Device grouping
- **WHEN** Home Assistant processes the discovery configurations
- **THEN** the sensor and the event entity are grouped under one device whose model and firmware version match the running firmware

#### Scenario: Model reflects the board
- **WHEN** the firmware runs on a Raspberry Pi 3 Model B+
- **THEN** each discovery configuration contains `"model":"Raspberry Pi 3 Model B+ (Circle bare-metal)"`

#### Scenario: Link to the web page
- **WHEN** the device has the address `192.168.1.42` and connects to MQTT
- **THEN** each discovery configuration contains `"configuration_url":"http://192.168.1.42/"`, and the device page in Home Assistant shows a "Visit" link that opens the web page
