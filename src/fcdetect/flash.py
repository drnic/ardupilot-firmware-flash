"""Flash an ``.apj`` firmware onto a connected board via the serial bootloader.

This wraps the MIT-licensed ``ap-uploader`` library, which implements the
px_uploader bootloader protocol (erase, program, CRC verify, reboot).

Two things ``ap-uploader``'s fixed-port API does *not* handle, which we add here:

* **The bootloader enumerates on a different USB node.** When ArduPilot reboots
  from its firmware into the bootloader, the USB CDC device disappears and the
  bootloader appears as a *new* serial port (different ``/dev/cu.usbmodem*`` on
  macOS). So we trigger the reboot ourselves, wait for the new bootloader port
  to appear, and upload to *that* port.
* **board_id is not validated.** ``upload_firmware`` reads the board id but never
  compares it to the firmware, so we check it ourselves (skippable with
  ``force=True``) before erasing anything.
"""

from __future__ import annotations

import time
from pathlib import Path


class FlashError(Exception):
    """Generic flashing failure."""


class BoardIdMismatch(FlashError):
    """The attached board's id does not match the firmware's board id."""

    def __init__(self, expected: int, actual: int) -> None:
        super().__init__(
            f"Firmware is for board_id {expected} but the attached board "
            f"reports board_id {actual}. Refusing to flash (use --force to override)."
        )
        self.expected = expected
        self.actual = actual


def _root_cause(exc: BaseException) -> str:
    """Flatten anyio/ExceptionGroup wrappers to a readable root message."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return f"{type(exc).__name__}: {exc}"


def read_apj_board_id(apj_path: str | Path) -> int:
    """Return the ``board_id`` declared in an ``.apj`` file (no hardware)."""
    from ap_uploader.firmware import APJFirmware

    fw = APJFirmware()
    with open(apj_path, "rb") as fp:
        fw.read_sync(fp)
    return int(fw.board_id)


def _serial_nodes() -> set[str]:
    """Current set of serial device paths reported by the OS."""
    from serial.tools import list_ports

    return {p.device for p in list_ports.comports()}


def _trigger_bootloader(port: str, baud: int) -> None:
    """Ask the running firmware to reboot into (and hold in) its bootloader."""
    from pymavlink import mavutil

    conn = mavutil.mavlink_connection(port, baud=baud)
    try:
        if conn.wait_heartbeat(timeout=10) is None:
            raise FlashError(f"No MAVLink heartbeat on {port}; cannot reboot to bootloader.")
        # MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN, param1=3 -> reboot and hold in bootloader.
        conn.mav.command_long_send(
            conn.target_system, conn.target_component,
            mavutil.mavlink.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN, 0,
            3, 0, 0, 0, 0, 0, 0,
        )
        time.sleep(0.2)
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


async def _probe_board_id(port: str) -> int:
    """Read the board id IFF ``port`` is a live bootloader, else raise.

    Unlike :meth:`ensure_in_bootloader`, this never falls back to a MAVLink
    reboot, so it is safe to probe a port that might still be running firmware
    (it just times out) without accidentally rebooting it.
    """
    from anyio import fail_after
    from ap_uploader.connection import BootloaderConnection
    from ap_uploader.io.serial import SerialPortTransport

    async with BootloaderConnection(SerialPortTransport.from_url(port)) as conn:
        with fail_after(3):
            return int(await conn.get_board_id())


def _try_probe(port: str) -> int | None:
    import anyio

    try:
        return anyio.run(_probe_board_id, port)
    except BaseException:  # noqa: BLE001 - any failure means "not a live bootloader"
        return None


def _enter_bootloader(port: str, baud: int, console) -> tuple[str, int]:
    """Reboot the board into its bootloader; return ``(bl_port, board_id)``.

    The bootloader may keep the same serial node (with a brief USB disconnect)
    or enumerate as a brand-new one, so rather than guessing by node identity we
    probe every plausible node for a live bootloader and use the first that
    answers.
    """
    before = _serial_nodes()
    try:
        _trigger_bootloader(port, baud)
    except FlashError:
        # Maybe the board is already sitting in its bootloader -- fall through
        # and probe whatever serial nodes are present.
        pass

    deadline = time.time() + 25
    while time.time() < deadline:
        time.sleep(0.7)  # let the USB device settle / re-enumerate
        now = _serial_nodes()
        # Prefer freshly-appeared nodes, then the original port.
        candidates = sorted(now - before)
        if port in now:
            candidates.append(port)
        for cand in candidates:
            board_id = _try_probe(cand)
            if board_id is not None:
                console.print(f"[dim]Bootloader ready on {cand}.[/dim]")
                return cand, board_id

    raise FlashError(
        "Timed out waiting for the bootloader to respond. "
        "Is the board connected directly over USB?"
    )


async def _bl_reboot_to_firmware(port: str) -> None:
    """Boot the main firmware from a port that is in the bootloader."""
    from ap_uploader.connection import BootloaderConnection
    from ap_uploader.io.serial import SerialPortTransport

    async with BootloaderConnection(SerialPortTransport.from_url(port)) as conn:
        await conn.ensure_in_bootloader()
        await conn.reboot()


async def _upload(port: str, apj_path: str, on_event) -> None:
    from ap_uploader.uploader import Uploader

    uploader = Uploader()
    async with uploader.use():
        await uploader.load_firmware(apj_path)
        await uploader.upload_firmware(port, on_event=on_event)


def flash(
    port: str,
    apj_path: str | Path,
    *,
    baud: int = 115200,
    force: bool = False,
    console=None,
) -> None:
    """Flash ``apj_path`` onto the board at ``port``, showing progress.

    Reboots the board into its bootloader, verifies the board id (unless
    ``force``), and uploads. Raises :class:`BoardIdMismatch` or
    :class:`FlashError` on failure.
    """
    import anyio
    from ap_uploader.uploader import (
        CRCMismatchEvent,
        UploaderLifecycleEvent,
        UploadProgressEvent,
        UploadStepEvent,
    )
    from rich.console import Console
    from rich.progress import (
        BarColumn,
        Progress,
        SpinnerColumn,
        TaskProgressColumn,
        TextColumn,
    )

    console = console or Console()
    apj_path = str(apj_path)
    expected_board_id = read_apj_board_id(apj_path)

    console.print("[dim]Rebooting into the bootloader…[/dim]")
    bl_port, actual = _enter_bootloader(port, baud, console)

    if force:
        console.print(f"[yellow]Board id {actual}; check skipped (--force).[/yellow]")
    elif actual != expected_board_id:
        try:
            anyio.run(_bl_reboot_to_firmware, bl_port)  # recover before aborting
        except BaseException:  # noqa: BLE001
            pass
        raise BoardIdMismatch(expected_board_id, actual)
    else:
        console.print(f"[green]✓[/green] Board id {actual} matches firmware.")

    # Drive the upload, mapping uploader events onto a single rich progress bar.
    crc_failed: dict[str, int] = {}

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console,
        transient=False,
    ) as progress:
        task = progress.add_task("Starting…", total=1.0)

        def on_event(event) -> None:
            if isinstance(event, UploadStepEvent):
                progress.update(task, description=event.step.description)
            elif isinstance(event, UploadProgressEvent):
                progress.update(task, completed=float(event.progress))
            elif isinstance(event, CRCMismatchEvent):
                crc_failed["expected"] = event.expected
                crc_failed["observed"] = event.observed
            elif isinstance(event, UploaderLifecycleEvent):
                if event.type == "finished" and event.success:
                    progress.update(task, completed=1.0)

        try:
            anyio.run(_upload, bl_port, apj_path, on_event)
        except BaseException as exc:  # noqa: BLE001
            raise FlashError(f"Flashing failed: {_root_cause(exc)}")

    if crc_failed:
        raise FlashError(
            f"CRC mismatch after upload (expected {crc_failed['expected']}, "
            f"got {crc_failed['observed']}). The board was not flashed correctly."
        )
