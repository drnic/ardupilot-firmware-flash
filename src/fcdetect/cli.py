"""Command-line interface for fcdetect.

Subcommands:

* ``detect``   -- identify the attached flight controller (the default; bare
  ``fcdetect`` still runs this for backwards compatibility).
* ``firmware`` -- look up / download the latest ArduPilot firmware, no flashing.
* ``flash``    -- fetch the right firmware for the attached board and flash it.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from . import firmware as fw
from .detect import FlightControllerInfo, connect_and_detect
from .ports import PortInfo, guess_fc_port, list_serial_ports

# Baud rates worth trying for a serial link, in order. USB CDC ignores baud,
# but telemetry radios are typically 57600 and some setups use 921600.
COMMON_BAUDS = [115200, 57600, 921600, 230400]

_SUBCOMMANDS = {"detect", "firmware", "flash"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="fcdetect",
        description="Detect ArduPilot/PX4 flight controllers, fetch the latest "
        "ArduPilot firmware, and flash the board.",
    )
    p.add_argument(
        "-V", "--version", action="version", version=f"fcdetect {__version__}",
    )
    sub = p.add_subparsers(dest="command")

    # --- detect -------------------------------------------------------------
    d = sub.add_parser("detect", help="Detect the attached flight controller.")
    d.add_argument("-p", "--port", help="Serial device. Auto-detected if omitted.")
    d.add_argument("-b", "--baud", type=int, default=None,
                   help="Baud rate. Common rates are tried if omitted.")
    d.add_argument("-t", "--timeout", type=float, default=7.0,
                   help="Seconds to wait for HEARTBEAT / AUTOPILOT_VERSION (default: 7).")
    d.add_argument("-l", "--list-ports", action="store_true",
                   help="List detected serial ports and exit.")
    d.add_argument("--json", action="store_true",
                   help="Emit results as JSON instead of a formatted table.")

    # --- firmware -----------------------------------------------------------
    f = sub.add_parser("firmware", help="Look up / download ArduPilot firmware.")
    f.add_argument("--vehicle", required=True,
                   help="Vehicle type, e.g. arduplane, copter, rover, sub, tracker, blimp.")
    f.add_argument("--channel", default="stable",
                   help="Release channel: stable (default), beta, or latest.")
    f.add_argument("--board", help="Manifest platform name, e.g. CubeOrange.")
    f.add_argument("--download", action="store_true",
                   help="Download the selected .apj into the cache (needs --board).")
    f.add_argument("--refresh", action="store_true",
                   help="Ignore the cached manifest/firmware and re-download.")
    f.add_argument("--json", action="store_true", help="Emit results as JSON.")

    # --- flash --------------------------------------------------------------
    fl = sub.add_parser("flash", help="Flash firmware onto the attached board.")
    fl.add_argument("--vehicle",
                    help="Vehicle type to flash, e.g. arduplane (not needed with --file).")
    fl.add_argument("--channel", default="stable",
                    help="Release channel: stable (default), beta, or latest.")
    fl.add_argument("--board", help="Manifest platform name (overrides auto-detection).")
    fl.add_argument("--file", help="Flash a local .apj file instead of the manifest.")
    fl.add_argument("-p", "--port", help="Serial device. Auto-detected if omitted.")
    fl.add_argument("-b", "--baud", type=int, default=None,
                    help="Baud rate for detection. Common rates are tried if omitted.")
    fl.add_argument("-t", "--timeout", type=float, default=7.0,
                    help="Seconds to wait for HEARTBEAT during detection (default: 7).")
    fl.add_argument("--refresh", action="store_true",
                    help="Ignore the cached manifest/firmware and re-download.")
    fl.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")
    fl.add_argument("--force", action="store_true",
                    help="Flash even if the board id does not match the firmware.")
    return p


# --------------------------------------------------------------------------- #
# detect
# --------------------------------------------------------------------------- #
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
            "Run 'fcdetect detect --list-ports' and pass --port explicitly."
        )
    return guessed


def _port_info(device: str) -> PortInfo | None:
    for p in list_serial_ports():
        if p.device == device:
            return p
    return None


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


def cmd_detect(args: argparse.Namespace) -> int:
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


# --------------------------------------------------------------------------- #
# firmware
# --------------------------------------------------------------------------- #
def cmd_firmware(args: argparse.Namespace) -> int:
    from rich.console import Console

    console = Console()
    try:
        vehicle = fw.normalize_vehicle(args.vehicle)
        channel = fw.normalize_channel(args.channel)
        manifest = fw.fetch_manifest(refresh=args.refresh)
        entries = fw.parse_entries(manifest)
    except fw.FirmwareError as exc:
        print(exc, file=sys.stderr)
        return 2

    if args.board:
        try:
            entry = fw.select_firmware(entries, vehicle, channel, args.board)
        except fw.FirmwareError as exc:
            print(exc, file=sys.stderr)
            return 2
        path = None
        if args.download:
            try:
                path = fw.download_firmware(entry, refresh=args.refresh)
            except fw.FirmwareError as exc:
                print(exc, file=sys.stderr)
                return 2
        if args.json:
            out = entry.__dict__ | {"cached_apj": str(path) if path else None}
            out["usbids"] = [f"{v:04x}:{p:04x}" for v, p in entry.usbids]
            print(json.dumps(out, indent=2, default=str))
        else:
            console.print(f"[bold green]{entry.describe()}[/bold green]")
            console.print(f"  board_id: {entry.board_id}   git: {entry.git_sha[:8]}")
            console.print(f"  url: {entry.url}")
            console.print(f"  cache: {fw.firmware_cache_path(entry)}")
            if path:
                console.print(f"[green]✓ downloaded → {path}[/green]")
        return 0

    # No board: report the latest version and list the available platforms.
    matched = fw.find_entries(entries, vehicle, channel)
    if not matched:
        print(f"No {channel} {vehicle} firmware found.", file=sys.stderr)
        return 2
    platforms = fw.available_platforms(entries, vehicle, channel)
    if args.json:
        print(json.dumps(
            {"vehicle": vehicle, "channel": channel,
             "latest_version": matched[0].version, "platforms": platforms},
            indent=2))
    else:
        console.print(
            f"[bold]{vehicle}[/bold] latest {args.channel} version: "
            f"[green]{matched[0].version}[/green]  ({len(platforms)} boards)")
        console.print("Pass --board <NAME> to select/download one of:")
        console.print("  " + ", ".join(platforms))
    return 0


# --------------------------------------------------------------------------- #
# flash
# --------------------------------------------------------------------------- #
def _select_apj_for_flash(args, console) -> tuple[str, str | None]:
    """Return (apj_path, summary). Handles --file, --board and auto-detection.

    Raises SystemExit (caught by caller) with a user-facing message on failure.
    """
    from .flash import read_apj_board_id

    if args.file:
        bid = read_apj_board_id(args.file)
        return args.file, f"local file {args.file} (board_id {bid})"

    if not args.vehicle:
        raise SystemExit("flash needs --vehicle (or --file). See 'fcdetect flash -h'.")

    vehicle = fw.normalize_vehicle(args.vehicle)
    channel = fw.normalize_channel(args.channel)
    manifest = fw.fetch_manifest(refresh=args.refresh)
    entries = fw.parse_entries(manifest)

    board = args.board
    detected: FlightControllerInfo | None = None
    if board is None:
        # Need to identify the board by detecting what is currently running.
        from . import boards

        port = _resolve_port(args.port)
        console.print(f"[dim]Detecting attached board on {port}…[/dim]")
        try:
            detected = _detect_with_baud(port, args.baud, args.timeout)
        except SystemExit as exc:
            raise SystemExit(
                f"{exc}\nCould not auto-detect the board; pass --board explicitly.")
        pinfo = _port_info(port)
        candidates = boards.match_platforms(
            detected, entries, vehicle,
            port_vid=pinfo.vid if pinfo else None,
            port_pid=pinfo.pid if pinfo else None,
        )
        if len(candidates) == 1:
            board = candidates[0]
            console.print(f"[green]✓[/green] Auto-matched board: [bold]{board}[/bold]")
        else:
            available = fw.available_platforms(entries, vehicle, channel)
            hint = (", ".join(candidates) if candidates
                    else ", ".join(available[:20]) + (" …" if len(available) > 20 else ""))
            raise SystemExit(
                ("Multiple boards match the attached hardware: " if candidates
                 else "Could not auto-match the attached board. ")
                + f"pass --board <NAME>. Candidates: {hint}")

    entry = fw.select_firmware(entries, vehicle, channel, board)
    if detected and detected.firmware_version and detected.firmware_version == entry.version:
        console.print(
            f"[yellow]Note:[/yellow] board already runs {entry.version}.")
    console.print(f"Selected: [bold green]{entry.describe()}[/bold green]")
    console.print(f"  board_id {entry.board_id} · git {entry.git_sha[:8]} · {entry.url}")
    path = fw.download_firmware(entry, refresh=args.refresh)
    return str(path), entry.describe()


def cmd_flash(args: argparse.Namespace) -> int:
    from rich.console import Console

    from . import flash as flashmod

    console = Console()
    try:
        port = _resolve_port(args.port)
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2

    try:
        apj_path, summary = _select_apj_for_flash(args, console)
    except (SystemExit, fw.FirmwareError) as exc:
        print(exc, file=sys.stderr)
        return 2

    if not args.yes:
        console.print(
            f"\nAbout to flash [bold]{summary}[/bold] onto [bold]{port}[/bold].")
        try:
            answer = input("Proceed? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            console.print("[yellow]Aborted.[/yellow]")
            return 0

    try:
        flashmod.flash(port, apj_path, baud=args.baud or 115200,
                       force=args.force, console=console)
    except flashmod.BoardIdMismatch as exc:
        console.print(f"[red]✗ {exc}[/red]")
        return 3
    except flashmod.FlashError as exc:
        console.print(f"[red]✗ {exc}[/red]")
        return 3

    console.print("[bold green]✓ Firmware flashed successfully.[/bold green]")
    return 0


# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # Backwards-compat: bare `fcdetect` (and `fcdetect -p ...`) means `detect`.
    if not argv or (argv[0] not in _SUBCOMMANDS and argv[0] not in ("-h", "--help", "-V", "--version")):
        argv = ["detect", *argv]

    args = build_parser().parse_args(argv)

    if args.command == "firmware":
        return cmd_firmware(args)
    if args.command == "flash":
        return cmd_flash(args)
    return cmd_detect(args)


if __name__ == "__main__":
    sys.exit(main())
