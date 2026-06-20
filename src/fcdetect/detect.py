"""Connect to a flight controller and gather firmware / board information.

The MAVLink-specific wire protocol is isolated in :func:`connect_and_detect`,
while :func:`gather_info` works against any object exposing the small slice of
the pymavlink connection API we use (``wait_heartbeat``, ``recv_match`` and the
``mav`` sender). That separation lets the parsing logic be tested with a fake
connection, no hardware required.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

from . import decode

# AUTOPILOT_VERSION message id, used with MAV_CMD_REQUEST_MESSAGE.
_AUTOPILOT_VERSION_MSGID = 148
# MAV_CMD_DO_SEND_BANNER: asks ArduPilot to (re)emit its boot banner as
# STATUSTEXT. The banner names the board (e.g. "MatekF405-Wing 001A0027 …"),
# which is the most reliable way to map a running board to a firmware platform.
_MAV_CMD_DO_SEND_BANNER = 42428


@dataclass
class FlightControllerInfo:
    """Everything we managed to learn about the attached flight controller."""

    port: str
    baud: int
    # From HEARTBEAT
    autopilot: str | None = None
    vehicle_family: str | None = None
    vehicle_description: str | None = None
    system_id: int | None = None
    component_id: int | None = None
    # From AUTOPILOT_VERSION
    firmware_version: str | None = None
    firmware_type: str | None = None
    git_hash: str | None = None
    board_version: int | None = None
    vendor_id: int | None = None
    product_id: int | None = None
    uid: str | None = None
    capabilities: list[str] = field(default_factory=list)
    # Boot banner lines (STATUSTEXT) seen while listening, e.g. "ArduCopter V4.5.7".
    banner: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _request_autopilot_version(conn) -> None:
    """Ask the autopilot to (re)send AUTOPILOT_VERSION and its boot banner.

    Sends both the modern MAV_CMD_REQUEST_MESSAGE and the legacy
    MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES so older firmware also responds, plus
    MAV_CMD_DO_SEND_BANNER so the board re-emits its (board-naming) banner.
    """
    mav = conn.mav
    target_sys = getattr(conn, "target_system", 0) or 0
    target_comp = getattr(conn, "target_component", 0) or 0
    try:
        # MAV_CMD_REQUEST_MESSAGE (512): param1 = message id
        mav.command_long_send(
            target_sys, target_comp, 512, 0,
            _AUTOPILOT_VERSION_MSGID, 0, 0, 0, 0, 0, 0,
        )
        # MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES (520): param1 = 1 -> request
        mav.command_long_send(
            target_sys, target_comp, 520, 0,
            1, 0, 0, 0, 0, 0, 0,
        )
        # MAV_CMD_DO_SEND_BANNER (42428): no params.
        mav.command_long_send(
            target_sys, target_comp, _MAV_CMD_DO_SEND_BANNER, 0,
            0, 0, 0, 0, 0, 0, 0,
        )
    except Exception:
        # Best-effort: some firmware streams AUTOPILOT_VERSION unprompted.
        pass


def gather_info(conn, port: str, baud: int, timeout: float = 7.0) -> FlightControllerInfo:
    """Collect FC info from an open (py)mavlink-style connection.

    Waits for a HEARTBEAT, requests AUTOPILOT_VERSION, and harvests any
    STATUSTEXT boot-banner lines that arrive within ``timeout`` seconds.
    """
    info = FlightControllerInfo(port=port, baud=baud)

    hb = conn.wait_heartbeat(timeout=timeout)
    if hb is None:
        raise TimeoutError(
            f"No MAVLink HEARTBEAT received within {timeout:.0f}s on {port} @ {baud} baud"
        )

    info.autopilot = decode.decode_autopilot(hb.autopilot)
    family, description = decode.decode_vehicle(hb.type)
    info.vehicle_family = family
    info.vehicle_description = description
    info.system_id = getattr(hb, "get_srcSystem", lambda: None)()
    info.component_id = getattr(hb, "get_srcComponent", lambda: None)()

    _request_autopilot_version(conn)

    # Collect AUTOPILOT_VERSION and the banner. We keep listening after the
    # version arrives so the on-demand banner (which names the board) has time
    # to come in, but exit early once we have both to stay responsive.
    deadline = time.monotonic() + timeout
    got_version = False
    while time.monotonic() < deadline:
        msg = conn.recv_match(
            type=["AUTOPILOT_VERSION", "STATUSTEXT"],
            blocking=True,
            timeout=max(0.1, deadline - time.monotonic()),
        )
        if msg is None:
            break
        mtype = msg.get_type()
        if mtype == "STATUSTEXT":
            text = getattr(msg, "text", "")
            if isinstance(text, (bytes, bytearray)):
                text = text.decode("ascii", errors="ignore")
            text = text.strip()
            if text and text not in info.banner:
                info.banner.append(text)
        elif mtype == "AUTOPILOT_VERSION":
            _apply_autopilot_version(info, msg)
            got_version = True
        # A full ArduPilot banner is several STATUSTEXT lines; once we also have
        # the version there is nothing more to wait for.
        if got_version and len(info.banner) >= 3:
            break

    return info


def _apply_autopilot_version(info: FlightControllerInfo, msg) -> None:
    fw = decode.decode_fw_version(msg.flight_sw_version)
    info.firmware_version = str(fw)
    info.firmware_type = fw.version_type
    info.git_hash = decode.decode_git_hash(getattr(msg, "flight_custom_version", None))
    info.board_version = getattr(msg, "board_version", None)
    info.vendor_id = getattr(msg, "vendor_id", None)
    info.product_id = getattr(msg, "product_id", None)
    info.uid = decode.format_uid(getattr(msg, "uid", 0), getattr(msg, "uid2", None))
    info.capabilities = decode.decode_capabilities(getattr(msg, "capabilities", 0))


def connect_and_detect(
    port: str, baud: int = 115200, timeout: float = 7.0
) -> FlightControllerInfo:
    """Open a real serial MAVLink connection and detect the flight controller."""
    from pymavlink import mavutil

    conn = mavutil.mavlink_connection(port, baud=baud)
    try:
        return gather_info(conn, port=port, baud=baud, timeout=timeout)
    finally:
        try:
            conn.close()
        except Exception:
            pass
