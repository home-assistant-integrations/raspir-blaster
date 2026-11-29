# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# `raspir-blaster`

Bare-metal IR blaster and receiver for a Raspberry Pi Zero W, built on the [Circle](https://github.com/rsta2/circle) C++ framework (no Linux). It bridges Home Assistant and infrared over MQTT: payloads from HA are transmitted as IR, and IR from physical remotes is published back to HA.

Technical details are described in the [technical design document](docs/dev/raspir-blaster-home-assistant.md). The authoritative requirements are in `openspec/specs/`; the design decisions behind them are in the `design.md` files of the archived changes in `openspec/changes/archive/` (`add-ir-blaster-firmware`: firmware architecture; `add-multi-board-builds`: build targets and boot media; `add-ci-release-workflows`: CI, releases and versioning; `add-release-changelog`: changelog in releases; `add-ethernet-support`: Ethernet and network selection; `add-usb-serial-log`: log over USB; `add-web-update`: HTTP API, firmware update, setup mode, mDNS; `add-ir-event-entity`: HA event entity for received frames; `add-web-ui`: the web page, its design (D9), the `POST /api/config` merge rule).

## Commands

```sh
make                    # bootstrap toolchain/ on first run, then build all targets into build/images/<target>/
make TARGETS=rpi3       # build only some targets (rpi0w rpi3 rpi4 rpi4-emmc)
make test               # host unit tests for src/core (clang++, ASan/UBSan)
make sdcard             # build/sdcard/ (universal card) + build/cm4-emmc/; needs all four images
make firmware-checksums # refresh scripts/firmware-files.txt after bumping a pinned firmware commit
make clean / distclean  # distclean also removes toolchain/
make WATCHDOG_TEST=1    # test images whose main loop hangs after 30 s (watchdog must reboot it)
make DIAG_SDLOG=1       # diagnostic images that also append the log to SD:/raspir-diag.log (no UART/USB needed)
make VERSION=2026.11.0  # firmware version; default: VERSION file (release branches only), else "dev"
scripts/package-release.sh <version>   # release zips + SHA256SUMS.txt after `make VERSION=<version> sdcard`
python3 -I scripts/web-mock.py [--mode setup]   # mock API on :8080 for developing src/web/index.html
```

`make test` also runs the shell tests in `tests/scripts/` (version calculation, changelog).

## CI and releases (`.github/`)

- `workflows/ci.yml`: every push except `rel-*` branches, on `macos-15` (arm64). `actions/build-and-test` (composite, shared with the release) does `make` (fails on compiler warnings), `make test`, `make sdcard`; it caches `toolchain/` except the extracted toolchains, keyed on `versions.env`, `bootstrap.sh` and `firmware-files.txt`.
- `workflows/release.yml`: manual from `main` only; `scripts/next-version.sh` computes `yyyy.mm.rm` from the `rel-*` branches/tags. `scripts/changelog.sh release` moves `[Unreleased]` in `CHANGELOG.md` into a dated section (fails if it is empty or the previous release's changelog was not copied back to `main`). It creates `rel-<version>` with one commit of `VERSION` + `CHANGELOG.md`, builds there, publishes a GitHub release `<version>` (notes: header + `changelog.sh section` + generated notes), and deletes the branch/tag/release on failure. A final `sync-changelog` job (`needs: [prepare, build, publish]`, not in `cleanup`'s `needs`, so its failure never undoes a published release) then pushes `CHANGELOG.md` straight to `main` as its own commit (no PR): `scripts/changelog.sh backport <rel-branch's CHANGELOG.md>` re-adds, under `[Unreleased]`, whatever was merged to `main` while the release was building (it drops every `[Unreleased]` entry whose exact text is in the released section, since `main` still has them), and is idempotent (no-ops if `main` already has the version's section). It retries on a push race with another `main` commit. If it exhausts its retries, bring `CHANGELOG.md` back by hand before the next release (which refuses to start otherwise): take it from `rel-<version>` and re-add, under `[Unreleased]`, the entries merged to `main` after the release started (`git diff rel-<version>~1 main -- CHANGELOG.md`); a plain `git checkout rel-<version> -- CHANGELOG.md` drops them.
- Add a `CHANGELOG.md` entry under `## [Unreleased]` for every user-visible change (Keep a Changelog 1.1.0). `scripts/changelog.sh` uses POSIX `awk` only: it runs with BSD awk locally and mawk on the Ubuntu release runner.
- Never commit a `VERSION` file on `main`: it would set the version of every build. The `VERSION` environment variable is ignored on purpose.
- Pass `${{ }}` values to `run:` only via `env:`.
- The firmware version reaches the code through `build/generated/firmware_version.h` (rewritten only on change; the top-level Makefile then deletes dependent objects because macOS's make 3.81 has one-second timestamp resolution). `src/core/version.h` falls back to `"dev"` via `__has_include`.

`WATCHDOG_TEST` and `DIAG_SDLOG` only change `DEFINE`, which make does not track: `rm -rf build/obj/<target>` when switching either on or off, or objects built with and without it get linked together (`CLogTee` changes size with `DIAG_SDLOG`).

There is no single-test filter: `make test` runs every `TEST (...)` in `tests/*.cpp` (fast, < 1 s). New test files are picked up by wildcard.

## Toolchain & build

- The corresponding toolchain as well as the Circle sources are downloaded during the first build into the git-ignored `toolchain/` directory, by `scripts/bootstrap.sh`. Never commit it or vendor its contents elsewhere. Versions (toolchain release + SHA-256, Circle tag) are pinned in `scripts/versions.env`; the bootstrap steps are guarded by stamp files that encode these versions.
- Build host: macOS on Apple Silicon only (ARM publishes no Intel macOS build of the pinned toolchains).
- **Build targets** (`openspec/specs/board-support`):

  | Target | Boards | Circle config | Image |
  | --- | --- | --- | --- |
  | `rpi0w` | Zero W (BCM2835, ARMv6) | `RASPPI=1 AARCH=32`, `arm-none-eabi-` | `kernel.img` |
  | `rpi3` | Zero 2 W, 3B/B+/A+ | `RASPPI=3 AARCH=64`, `aarch64-none-elf-` | `kernel8.img` |
  | `rpi4` | 4B, CM4 Lite | `RASPPI=4 AARCH=64` | `kernel8-rpi4.img` |
  | `rpi4-emmc` | CM4 with eMMC | as `rpi4` + `-DUSE_EMBEDDED_MMC_CM` | `kernel8-rpi4.img` |

  Pi 5/CM5 are out of scope (RP1 I/O chip). Never assume a single SoC: code that touches clocks or peripherals must work on BCM2835, BCM2837 and BCM2711.
- Circle builds its libraries inside its source tree, for one configuration. `toolchain/circle/` is a pristine checkout (with the hostap submodule); the bootstrap makes one APFS clone per target, `toolchain/circle-<target>/`, writes its `Config.mk` and builds it there. Do not build inside `toolchain/circle/`.
- The firmware is built out of tree: the top-level Makefile runs `src/fw/Makefile` in `build/obj/<target>/` with `SRCROOT`/`CIRCLEHOME`. Nothing is written to `src/fw/`.
- Boot files (`raspberrypi/firmware`) and Wi-Fi firmware (`RPi-Distro/firmware-nonfree`) are downloaded by `scripts/sdcard.sh` with `curl` at commits pinned in `versions.env`, listed with SHA-256 in `scripts/firmware-files.txt` (shared helpers in `scripts/firmware-lib.sh`). Circle's own download Makefiles need `wget`, which macOS lacks. The SD card `config.txt` files are tracked in `config/` (board filters `[pi0w]`, `[pi02]`, `[pi3]`, `[pi3+]`, `[pi4]`, `[cm4]`).

## Code layout and architecture

- `src/core/` — hardware-independent logic, compiled both by the host tests and into the firmware: config parser, JSON tokenizer, IR message codec, frame assembler, carrier calculator, backoff, discovery builder, TX queue, plus (`add-web-update`) SHA-256, release manifest parsing, DEFLATE/ZIP reading, a JSON writer, hostname/config-file/WPA-config writers and readers, a minimal DHCP server (raw UDP payload in/out) and a constant-time string compare. It may only include `<stdint.h>`/`<stddef.h>` (no libc, no libc++, no Circle headers); the host build enforces this with `-nostdinc++`, and `coreheaders.cpp` includes every header in both builds. Put new testable logic here.
- `src/fw/` — Circle-dependent code: `CKernel` (devices, main loop), `CIRReceiver` (GPIO23 ISR), `CIRTransmitter` (PWM on GPIO18), `CIRMqttClient`, `CApiServer` (HTTP API, `CHTTPDaemon` subclass), `CFirmwareUpdater` (validates/installs an uploaded release zip), `CDHCPServerTask` (UDP port 67 wrapper around `src/core/dhcpserver`, setup mode only). The fw `Makefile` compiles all `src/core/*.cpp` via `vpath`; add new fw files to `FW_OBJS`. SoC differences are handled with `#if RASPPI ...` in `src/fw` only; `src/core` gets them as parameters (e.g. the oscillator frequency for `IRCarrierCompute`).
- `src/web/index.html` — the device's web page (`add-web-ui`): one file with inline CSS/JS, no external resources, design D9 of that change. `scripts/embed-web.sh` strips indentation, blank lines, HTML comments and whole-line `//` comments, enforces the 40 KB budget and the "nothing from another host" rule, and writes `build/generated/webpage.h` (the `web-header` make step; it deletes dependent objects on change, like `version-header`). `CApiServer` serves it at `/` from a 48 KB per-worker content buffer, because `CHTTPDaemon` sends the whole body in one `Send()`. Never insert device data with `innerHTML`.
- `tests/` — tiny self-made test framework (`test.h`: `TEST`, `CHECK`, `CHECK_EQ`, `CHECK_STR`).

Runtime model (single core, cooperative `CScheduler`):
- **Main task** (`CKernel::Run`): feeds the 10 s watchdog, drains completed RX frames and publishes them, drains the TX queue, updates the ACT LED, then `MsSleep`s to yield. It must never block for long.
- **MQTT task** (`CIRMqttClient`, a `CTask`): runs the connect/backoff state machine in `OnLoop()`, because `CMQTTClient::Connect()` blocks on DNS + TCP. `OnMessage()` only parses and pushes to the TX queue.
- **ISR** (`CIRReceiver::InterruptHandler`): only stores edge timestamps in `CIRFrameAssembler`. The assembler does gap segmentation itself, with two capture buffers, so frames survive the main loop being busy (up to 2 s per transmission). Main-loop calls into the assembler are wrapped in `EnterCritical`/`LeaveCritical`.
- Raw timings everywhere, by design: no protocol decoding. Even index = mark, odd = space. Messages are validated strictly (rejected, never clamped); limits: 4096 B payload, 512 timings, each 1–65535 µs, ≤ 2 s total, `freq` 20–60 kHz.
- States: config missing/invalid → *degraded* (no MQTT, slow ACT blink, watchdog fed, no reboot loop), or *setup* on boards with a Wi-Fi chip (`openspec/specs/web-update`: open AP `raspir-blaster-<xxxx>` at 192.168.4.1, `CDHCPServerTask`, API + mDNS without a password, same slow blink, closes after 30 min idle → degraded); driver failure → *fatal* (fast blink, watchdog reboots after 10 s).
- HTTP API (`CApiServer`, port 80, `openspec/specs/web-update`): every response is HTTP 200 — Circle's `CHTTPDaemon` substitutes its own HTML body for any other status with no override point, so error semantics live only in the JSON body (`"result":"error"`, `"status"`, `"message"`); see the Circle API facts below. `CFirmwareUpdater::Validate()` extracts the manifest and the board's own kernel image from the uploaded zip (`src/core/zipreader`, `manifest`), checks the SHA-256 and compares versions (`manifest::VersionCompare`), then either installs at once or keeps the image pending (128-bit hex token from `CBcmRandomNumberGenerator`, 10 min expiry) for `POST /api/update/confirm`. `Install()` writes `<image>.new`, reads it back, then renames `<image>` → `<image>.bak` → `<image>.new` → `<image>`; the kernel reboots ~2 s later via `CBcmWatchdog::Restart()` from the main loop (`CFirmwareUpdater::IsRebootPending()`/`GetRebootAtMs()`).
- Network (`openspec/specs/connectivity`, "Network interface selection"): one interface per boot, chosen in `CKernel::Initialize` via `NetSelect()` (`src/core/netselect.h`). Boards with Ethernet (`BoardHasEthernet()`: 3B, 3B+, 4B, CM4) use Ethernet if `wpa_supplicant.conf` is missing, otherwise Ethernet only with link within 5 s. Pi 3 B/B+ probe the USB chip before the net subsystem exists; Pi 4/CM4 start the net subsystem on Ethernet and, without link, write `SD:/raspir-blaster.wifi` and reboot (`CBcmWatchdog::Restart()`); the next boot deletes the marker first and uses Wi-Fi. The Wi-Fi chip is only initialized for Wi-Fi.
- Log path: `CLogger` → `CLogTee` (`src/fw/logtee.*`) → UART0 unchanged + `CLogRing` (`src/core/logring.*`, 16 KB, LF → CR LF). `CLogTee::Process()` (main, degraded and fatal loops) polls the USB gadget and sends the ring to `utty1` while DTR is set (replay on every terminal open, `[log: N bytes lost]` on overrun). Gadget only on Zero W, Zero 2 W, 3 A+, 4 B (`BoardHasUSBDevice()`); never on Pi 3 B/B+ (their DWC is the USB host for Ethernet) or CM4 (`otg_mode=1`). USB ID `0x1209:0x0001` (pid.codes test PID) in `logtee.h` until an own PID is assigned.
- Pins (identical on all boards): IR TX = GPIO18 / header pin 12 (PWM0, ALT5, `PWM_CHANNEL1`); IR RX = GPIO23 / header pin 16. Serial log on UART0 (GPIO14/15, 115200). The boot log names the board (`CMachineInfo::GetMachineName()`), which is also the HA discovery `model`.

## Circle API facts (verified against Step51.1.1)

The design doc's code snippets predate the implementation and do not match Circle. Trust the headers in `toolchain/circle/include` and the code in `src/fw/`.
- `CMQTTClient::Publish()` always appends a packet identifier, which corrupts QoS 0 PUBLISH packets. **Publish with QoS ≥ 1 only.**
- `CMQTTClient::Connect(host, port, clientId, user, pass, keepAlive, cleanSession, willTopic, willQoS, willRetain, willPayload, willLen)` returns `void`; results arrive via `OnConnect`/`OnDisconnect` (the latter may be called synchronously from `Connect`). Default max packet size is 1024 — the client uses 5120.
- GPIO has no "both edges" interrupt: use `EnableInterrupt(GPIOInterruptOnRisingEdge)` + `EnableInterrupt2(GPIOInterruptOnFallingEdge)`; interrupts need a `CGPIOManager`.
- `CPWMOutput(GPIOClockSourceOscillator, divider, range, bMSMode)` has no runtime frequency setter: the transmitter re-creates it when `freq` changes. It does not mux the pin; set GPIO18 to `GPIOModeAlternateFunction5` yourself. The oscillator is 19.2 MHz on BCM2835/2837 but **54 MHz on BCM2711** (Pi 4/CM4).
- `USE_EMBEDDED_MMC_CM` (CM4 eMMC instead of SD card) is a compile-time switch for all of Circle, including the layout of `CEMMCDevice` in `SDCard/emmc.h`; it is set via `DEFINE +=` in the target's `Config.mk`, which the firmware build inherits through `Rules.mk`.
- 64-bit images are not gzipped (`GZIP_KERNEL` defaults to 0 in Circle's `Rules.mk`).
- `CBcmWatchdog::Start(seconds)` both starts and reloads the watchdog (max 15 s).
- On RASPPI ≤ 3, `USE_SDHOST` is the default: the SD card uses SDHOST, the WLAN uses the EMMC controller.
- `CMQTTClient::Connect` warns if the client ID exceeds 23 characters; `device_id` allows 31.
- `CNetSubSystem` is a singleton with one `TNetDeviceType`; `Initialize()` starts a `CNetTask` that is never stopped, so it cannot be replaced by one of another type. On `RASPPI == 4` the GENET driver (`CBcm54213Device`) is a member of Circle's net device layer and only exists after `CNetSubSystem::Initialize()`. Pi 3 B/B+ Ethernet are USB devices (`CSMSC951xDevice`, `CLAN7800Device`), registered when `CUSBHCIDevice::Initialize()` enumerates them. Link state: `CNetDevice::GetNetDevice (NetDeviceTypeEthernet)`, then `UpdatePHY()` + `IsLinkUp()`.
- USB gadget: `CUSBCDCGadget (pInterrupt, VID, PID)` (VID 0x0000 is rejected; no Circle rebuild needed), `UpdatePlugAndPlay()` must be polled and then creates `utty1`. Its `Write()` is non-blocking (8 KB queue, returns bytes accepted); with `SERIAL_OPTION_ONLCR` the return value counts converted bytes, so convert line endings yourself. DTR is only visible by overriding `CDWUSBGadget::OnClassOrVendorRequest()` (`SET_CONTROL_LINE_STATE`, 0x22; IRQ context). QEMU's DWC2 is host-only: `CDWUSBGadget::Initialize()` fails there ("Unknown vendor"); QEMU's watchdog resets at once when armed.
- **`CHTTPDaemon` (`lib/net/httpdaemon.cpp`) cannot deliver a JSON body on a non-200 response.** `Worker()` is private and non-virtual; whenever `GetContent()` returns anything but `HTTPOK`, it unconditionally overwrites the content buffer with its own generated HTML page and resets `Content-Type` to `text/html` before sending — the only three virtuals are `CreateWorker`, `GetContent` and `WriteAccessLog`, none of which can intercept this. `raspir-blaster`'s `CApiServer` therefore always returns `HTTPOK`; the logical status for an error lives in the JSON body (see `openspec/changes/add-web-update/design.md`, D2). The one exception is a request `ParseRequest()` itself rejects before `GetContent()` ever runs (e.g. a multipart body over `nMaxMultipartSize`) — that gets a real status with Circle's HTML body, unavoidably. Request headers are not exposed at all, so HTTP Basic auth is impossible; a password must be a form/multipart field. `GetMultipartFormPart()` (protected) returns one part's header/data/length per call until it returns `FALSE`; match the field by scanning its header text for `name="..."`.
- `CmDNSDaemon::Get()` (singleton, auto-created) answers `<hostname>.local`, resolving conflicts with a `-2`, `-3`, … suffix. **`Get()` blocks** (`MsSleep` loop) until the daemon has probed its name on the network, about 1 s — and forever while the network is not up. `CmDNSPublisher`'s constructor calls `Get()` too. So start mDNS only once `CNetSubSystem::IsRunning()` (normal mode: `LogNetworkState()` in the main loop; setup mode: the AP's static IP), never right after starting the watchdog: on the Zero W that blocked `Run()` past the 10 s watchdog, a reboot loop. `PublishService (name, type, port, ppText)` takes up to 10 TXT records. Circle has no mDNS *resolver*: `CDNSClient` asks the unicast DNS server only, so `mqtt_host` cannot be a `.local` name.
- `CBcm4343Device::CreateOpenNet (pSSID, nChannel, bHidden)` / `DestroyOpenNet()` create an **open** (unencrypted) access point only — there is no WPA2 AP in Circle's WLAN driver. `GetMACAddress()->CopyTo()` gives the 6 raw bytes for an SSID suffix. Circle has no DHCP server; `src/core/dhcpserver` + `src/fw/dhcpservertask` supply one.
- `CTask::Terminate()` is callable **from the task itself only**; `WaitForTermination()` is callable **from another task only**. To stop a task with a blocking loop (e.g. `CDHCPServerTask`) from the outside: give the loop a short `SetOptionReceiveTimeout()` so it polls a `volatile boolean` stop flag, let `Run()` return on its own (`CTask`'s doc: "the task terminates on return from `Run()` too"), then call `WaitForTermination()` from the caller. The scheduler `delete`s a `TaskStateTerminated` task itself (`lib/sched/scheduler.cpp`) — never `delete` a task object directly while it may still be running.
- `CSocket (pNet, IPPROTO_UDP)`: a bare `Bind (nPort)` is enough for a UDP server — it sets the connection handle itself (unlike TCP), so `Receive()`/`ReceiveFrom()` work without ever calling `Connect()`. Use `SendTo (pBuffer, nLength, nFlags, rForeignIP, nForeignPort)` to reply (a `CIPAddress` with `SetBroadcast()` for a broadcast reply), and `SetOptionBroadcast (TRUE)` before sending to one.
- `CBcmRandomNumberGenerator::GetNumber()` returns one `u32`; call it 4× for a 128-bit token.
- **A listening TCP socket must be created after the network has its IP address.** `CNetConnection` fixes the own IP for its checksum calculator when the connection is created; a listener made before DHCP finished keeps 0.0.0.0, every incoming SYN fails the checksum and the client gets a RST ("connection refused"). So `CApiServer` (a `CHTTPDaemon` listener) is started from `LogNetworkState()` once `IsRunning()`, like mDNS; in setup mode the static IP is set from the start.

## Conventions

- Every file that allows comments starts with the header from [docs/dev/development-guidelines.md](docs/dev/development-guidelines.md) (file name, module, author/date, Apache-2.0 license).
- Follow Circle's code style: `C`-prefixed classes, `T`-prefixed types, `m_` members, `p`/`n`/`b` prefixes, tabs; `boolean`/`TRUE`/`FALSE` in `src/fw`, `bool` in `src/core`.
- Use conventional commits.

## Workflow: OpenSpec

The project is spec-driven via OpenSpec (`openspec/config.yaml`). Changes go through `/opsx:propose` → `/opsx:apply` → `/opsx:archive`. The workflow also offers `/opsx:explore`, `/opsx:update` and `/opsx:sync`. Specs live in `openspec/specs/`, and in-flight changes in `openspec/changes/`. Rules from the config:
- Proposals stay under 1000 words and always include a "Non-goals" section.
- Tasks are broken into chunks of at most 15 minutes.
