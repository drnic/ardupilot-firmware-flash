# fcdetect

Detect the firmware running on a serial-connected flight controller and report
the board + ArduPilot/PX4 version details. Built on
[pymavlink](https://github.com/ArduPilot/pymavlink), the official ArduPilot /
MAVLink Python library.

It connects over a serial link, waits for a MAVLink `HEARTBEAT`, asks the board
for `AUTOPILOT_VERSION`, and prints:

- Autopilot vendor (ArduPilot / PX4 / …)
- Vehicle firmware family (Copter / Plane / Rover / Sub / …) and frame type
- Firmware version (`major.minor.patch`) and release type (dev/beta/rc/official)
- Source git hash
- Board version, USB VID:PID, and unique board UID
- Supported MAVLink capabilities
- Any boot-banner `STATUSTEXT` lines seen on the link

## Requirements

[`uv`](https://docs.astral.sh/uv/) — it manages the Python version and all
dependencies. No manual `pip install` needed.

## Usage

```bash
# Auto-detect the port and firmware:
uv run fcdetect

# List candidate serial ports:
uv run fcdetect --list-ports

# Target a specific port / baud:
uv run fcdetect --port /dev/tty.usbmodem1101 --baud 115200

# Machine-readable output:
uv run fcdetect --json
```

`uv run` creates the virtual environment and installs dependencies on first run.

### Options

| Flag | Description |
| --- | --- |
| `-p, --port` | Serial device. Auto-detected if omitted. |
| `-b, --baud` | Baud rate. If omitted, common rates are tried (115200, 57600, 921600, 230400). |
| `-t, --timeout` | Seconds to wait for HEARTBEAT / AUTOPILOT_VERSION (default 7). |
| `-l, --list-ports` | List detected serial ports and exit. |
| `--json` | Emit JSON instead of a formatted table. |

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
| `cli.py` | Argument parsing and `rich`-formatted / JSON output. |

## Notes

- Over USB the baud rate is irrelevant (USB CDC ignores it); it matters for
  telemetry radios (commonly 57600).
- If auto-detection can't pick a port, run `--list-ports` and pass `--port`.
