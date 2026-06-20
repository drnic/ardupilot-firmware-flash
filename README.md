# fcdetect

Detect the firmware running on a serial-connected flight controller, fetch the
latest ArduPilot firmware for it, and flash the board. Built on
[pymavlink](https://github.com/ArduPilot/pymavlink) (the official ArduPilot /
MAVLink library) and the MIT-licensed
[ap-uploader](https://github.com/skybrush-io/ap-firmware-uploader) bootloader
uploader.

Three subcommands:

- `detect` — identify the attached board (the default; bare `fcdetect` runs it).
- `firmware` — look up / download the latest ArduPilot firmware (no flashing).
- `flash` — fetch the right firmware for the attached board and flash it.

For `detect`, it connects over a serial link, waits for a MAVLink `HEARTBEAT`,
asks the board for `AUTOPILOT_VERSION`, and prints:

- Autopilot vendor (ArduPilot / PX4 / …)
- Vehicle firmware family (Copter / Plane / Rover / Sub / …) and frame type
- Firmware version (`major.minor.patch`) and release type (dev/beta/rc/official)
- Source git hash
- Board version, USB VID:PID, and unique board UID
- Supported MAVLink capabilities
- Any boot-banner `STATUSTEXT` lines seen on the link

## Requirements

[`uv`](https://docs.astral.sh/uv/) — it manages the Python version and all
dependencies. No manual `pip install` needed. Python **3.13+** is required
(`ap-uploader` uses 3.13-only typing syntax); `uv` installs it automatically.

## Usage

### Detect

```bash
# Auto-detect the port and firmware:
uv run fcdetect

# List candidate serial ports:
uv run fcdetect detect --list-ports

# Target a specific port / baud, or emit JSON:
uv run fcdetect detect --port /dev/tty.usbmodem1101 --baud 115200
uv run fcdetect detect --json
```

### Look up / download firmware

```bash
# Latest stable ArduPlane version + the boards it's available for:
uv run fcdetect firmware --vehicle arduplane

# A specific board, beta channel, and download the .apj into the cache:
uv run fcdetect firmware --vehicle copter --channel beta --board CubeOrange --download
```

`--vehicle` accepts `arduplane`/`plane`, `arducopter`/`copter`, `rover`, `sub`,
`tracker`, `blimp`, `heli`. `--channel` is `stable` (default), `beta`, or
`latest` (dev).

### Flash

```bash
# Detect the board, auto-match it to a firmware platform, download + flash:
uv run fcdetect flash --vehicle arduplane

# Override the auto-matched board, pick beta, skip the prompt:
uv run fcdetect flash --vehicle arduplane --board CubeOrange --channel beta --yes

# Flash a local .apj directly (bypasses the manifest):
uv run fcdetect flash --file ./arduplane.apj
```

Before flashing, the board is rebooted into its bootloader and its `board_id`
is checked against the firmware's; a mismatch aborts the flash (use `--force` to
override). The bootloader itself is never touched, so a wrong/failed flash is
recoverable by re-flashing.

### Caching

The manifest is cached under `$XDG_CACHE_HOME/fcdetect` (default
`~/.cache/fcdetect`) for an hour; downloaded `.apj` files are cached there
indefinitely, keyed by version + git sha. `--refresh` ignores the cache.

### Options

`detect`:

| Flag | Description |
| --- | --- |
| `-p, --port` | Serial device. Auto-detected if omitted. |
| `-b, --baud` | Baud rate. If omitted, common rates are tried (115200, 57600, 921600, 230400). |
| `-t, --timeout` | Seconds to wait for HEARTBEAT / AUTOPILOT_VERSION (default 7). |
| `-l, --list-ports` | List detected serial ports and exit. |
| `--json` | Emit JSON instead of a formatted table. |

`flash`:

| Flag | Description |
| --- | --- |
| `--vehicle` | Vehicle type to flash (not needed with `--file`). |
| `--channel` | `stable` (default), `beta`, or `latest`. |
| `--board` | Manifest platform name; overrides auto-detection. |
| `--file` | Flash a local `.apj` instead of the manifest. |
| `--refresh` | Ignore cached manifest/firmware. |
| `--yes` | Skip the confirmation prompt. |
| `--force` | Flash even if the board id doesn't match. |
| `-p/-b/-t` | Port / baud / timeout for the detection step. |

## Tests

```bash
uv run pytest
```

The decode and detection logic is covered by tests that use a fake MAVLink
connection, so the suite runs without any hardware attached.

## How it works

| Module | Responsibility |
| --- | --- |
| `decode.py` | Pure functions: unpack `flight_sw_version`, map `MAV_TYPE`/`MAV_AUTOPILOT`, decode git hash, capabilities, UID. |
| `detect.py` | Connect, wait for HEARTBEAT, request & parse `AUTOPILOT_VERSION`, harvest banner text. |
| `ports.py` | Enumerate serial ports and rank the most likely flight controller. |
| `firmware.py` | Fetch + cache the ArduPilot manifest, alias vehicle/channel names, select and download the right `.apj`. |
| `boards.py` | Map a detected board to candidate manifest `platform` names via USB VID:PID and the boot banner. |
| `flash.py` | Verify the board id, then drive `ap-uploader` (erase/program/verify/reboot) with a `rich` progress bar. |
| `cli.py` | `detect` / `firmware` / `flash` subcommands and `rich`-formatted / JSON output. |

## Notes

- Over USB the baud rate is irrelevant (USB CDC ignores it); it matters for
  telemetry radios (commonly 57600).
- If auto-detection can't pick a port, run `--list-ports` and pass `--port`.
