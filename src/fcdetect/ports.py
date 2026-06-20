"""Serial port discovery and flight-controller auto-detection.

Wraps :mod:`serial.tools.list_ports` and applies some heuristics to guess which
attached serial port is most likely a flight controller, so the user can run
the tool without passing ``--port``.
"""

from __future__ import annotations

from dataclasses import dataclass

# USB vendor IDs commonly seen on ArduPilot-capable boards and their bootloaders.
# Used only to *rank* candidate ports, never to exclude them.
KNOWN_FC_VENDOR_IDS = {
    0x1209: "Generic / ArduPilot (pid.codes)",
    0x26AC: "3DR",
    0x2DAE: "Hex / ProfiCNC (Cube)",
    0x35A7: "Holybro",
    0x3162: "Holybro",
    0x0483: "STMicroelectronics (STM32 / DFU)",
    0x27AC: "Laser Navigation / VRBrain",
    0x1FC9: "NXP",
}


@dataclass(frozen=True)
class PortInfo:
    device: str
    description: str
    vid: int | None
    pid: int | None
    serial_number: str | None
    manufacturer: str | None

    @property
    def vendor_label(self) -> str | None:
        if self.vid is None:
            return None
        return KNOWN_FC_VENDOR_IDS.get(self.vid)

    def score(self) -> int:
        """Higher = more likely to be a flight controller."""
        s = 0
        if self.vid in KNOWN_FC_VENDOR_IDS:
            s += 100
        haystack = " ".join(
            filter(None, [self.description, self.manufacturer, self.device])
        ).lower()
        for kw in ("ardupilot", "px4", "pixhawk", "cube", "fmu", "holybro"):
            if kw in haystack:
                s += 50
        # USB CDC ACM devices (typical FC over USB) on macOS/Linux.
        for kw in ("usbmodem", "acm", "usbserial"):
            if kw in self.device.lower():
                s += 10
        # Bluetooth / debug-console style ports are almost never the FC.
        for kw in ("bluetooth", "debug-console", "cu.wlan"):
            if kw in self.device.lower():
                s -= 100
        return s


def list_serial_ports() -> list[PortInfo]:
    """Return all serial ports as :class:`PortInfo`, best candidate first."""
    from serial.tools import list_ports

    ports = [
        PortInfo(
            device=p.device,
            description=p.description or "",
            vid=p.vid,
            pid=p.pid,
            serial_number=p.serial_number,
            manufacturer=p.manufacturer,
        )
        for p in list_ports.comports()
    ]
    return sorted(ports, key=lambda p: p.score(), reverse=True)


def guess_fc_port(ports: list[PortInfo] | None = None) -> str | None:
    """Return the device path of the most likely flight controller, or None."""
    ports = list_serial_ports() if ports is None else ports
    if not ports:
        return None
    best = max(ports, key=lambda p: p.score())
    # Only auto-pick if there's a positive signal; otherwise let the user choose.
    if best.score() > 0:
        return best.device
    return None
