"""Command-line interface for fcdetect."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .detect import FlightControllerInfo, connect_and_detect
from .ports import guess_fc_port, list_serial_ports

# Baud rates worth trying for a serial link, in order. USB CDC ignores baud,
# but telemetry radios are typically 57600 and some setups use 921600.
COMMON_BAUDS = [115200, 57600, 921600, 230400]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="fcdetect",
        description="Detect ArduPilot/PX4 firmware and board details on a serial-connected flight controller.",
    )
    p.add_argument(
        "-p", "--port",
        help="Serial device (e.g. /dev/tty.usbmodem1101, COM5). Auto-detected if omitted.",
    )
    p.add_argument(
        "-b", "--baud", type=int, default=None,
        help="Baud rate. If omitted, common rates are tried automatically.",
    )
    p.add_argument(
        "-t", "--timeout", type=float, default=7.0,
        help="Seconds to wait for HEARTBEAT / AUTOPILOT_VERSION (default: 7).",
    )
    p.add_argument(
        "-l", "--list-ports", action="store_true",
        help="List detected serial ports and exit.",
    )
    p.add_argument(
        "--json", action="store_true",
        help="Emit results as JSON instead of a formatted table.",
    )
    p.add_argument(
        "-V", "--version", action="version", version=f"fcdetect {__version__}",
    )
    return p


def _print_ports(as_json: bool) -> int:
    ports = list_serial_ports()
    if as_json:
        print(json.dumps([p.__dict__ for p in ports], indent=2))
        return 0

    from rich.console import Console
    from rich.table import Table

    console = Console()
    if not ports:
        console.print("[yellow]No serial ports found.[/yellow]")
        return 1
    table = Table(title="Detected serial ports", header_style="bold cyan")
    table.add_column("Device", style="bold")
    table.add_column("Description")
    table.add_column("VID:PID")
    table.add_column("Vendor")
    table.add_column("Likely FC", justify="center")
    for p in ports:
        vidpid = (
            f"{p.vid:04x}:{p.pid:04x}" if p.vid is not None and p.pid is not None else "—"
        )
        likely = "[green]●[/green]" if p.score() > 0 else ""
        table.add_row(p.device, p.description or "—", vidpid, p.vendor_label or "—", likely)
    console.print(table)
    return 0


def _resolve_port(requested: str | None) -> str:
    if requested:
        return requested
    guessed = guess_fc_port()
    if guessed is None:
        raise SystemExit(
            "Could not auto-detect a flight controller port. "
            "Run 'fcdetect --list-ports' and pass --port explicitly."
        )
    return guessed


def _detect_with_baud(port: str, baud: int | None, timeout: float) -> FlightControllerInfo:
    """Detect, trying a sequence of baud rates when none is specified."""
    candidates = [baud] if baud is not None else COMMON_BAUDS
    last_error: Exception | None = None
    for rate in candidates:
        try:
            return connect_and_detect(port, baud=rate, timeout=timeout)
        except TimeoutError as exc:
            last_error = exc
            continue
    raise SystemExit(f"No flight controller responded on {port}. Last error: {last_error}")


def _render(info: FlightControllerInfo, as_json: bool) -> None:
    if as_json:
        print(json.dumps(info.to_dict(), indent=2))
        return

    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table

    console = Console()
    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold cyan", justify="right")
    table.add_column()

    def row(label: str, value: object) -> None:
        if value not in (None, "", []):
            table.add_row(label, str(value))

    row("Port", f"{info.port} @ {info.baud} baud")
    row("Autopilot", info.autopilot)
    row("Vehicle", f"{info.vehicle_family} ({info.vehicle_description})"
        if info.vehicle_family else None)
    row("Firmware", info.firmware_version)
    row("Release type", info.firmware_type)
    row("Git hash", info.git_hash)
    row("Board version", info.board_version)
    if info.vendor_id is not None and info.product_id is not None:
        row("USB VID:PID", f"{info.vendor_id:04x}:{info.product_id:04x}")
    row("Board UID", info.uid)
    row("MAVLink IDs", f"sys={info.system_id} comp={info.component_id}"
        if info.system_id is not None else None)
    if info.capabilities:
        row("Capabilities", ", ".join(info.capabilities))
    if info.banner:
        row("Boot banner", "\n".join(info.banner))

    title = "Flight controller detected"
    if info.firmware_version and info.autopilot:
        title = f"{info.autopilot} {info.vehicle_family or ''} {info.firmware_version}".strip()
    console.print(Panel(table, title=f"[bold green]{title}[/bold green]", expand=False))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.list_ports:
        return _print_ports(args.json)

    try:
        port = _resolve_port(args.port)
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2

    if not args.json:
        from rich.console import Console
        Console().print(f"[dim]Connecting to {port}…[/dim]")

    info = _detect_with_baud(port, args.baud, args.timeout)
    _render(info, args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
