"""Pure decoding helpers for MAVLink autopilot/version fields.

These functions take the raw integer / byte fields that arrive in MAVLink
``HEARTBEAT`` and ``AUTOPILOT_VERSION`` messages and turn them into
human-readable values. They are deliberately free of any I/O so they can be
unit-tested without a flight controller attached.

Field semantics follow the common MAVLink dialect as implemented by ArduPilot:
https://mavlink.io/en/messages/common.html#AUTOPILOT_VERSION
"""

from __future__ import annotations

from dataclasses import dataclass

# --- MAV_AUTOPILOT (subset that matters for ArduPilot detection) -------------
# https://mavlink.io/en/messages/common.html#MAV_AUTOPILOT
_AUTOPILOT_NAMES = {
    0: "Generic",
    3: "ArduPilot",
    4: "OpenPilot",
    12: "PX4",
}

# --- MAV_TYPE -> ArduPilot firmware family -----------------------------------
# ArduPilot ships a different firmware per vehicle class ("Copter", "Plane"...).
# The HEARTBEAT.type (a MAV_TYPE value) tells us which one is running.
# https://mavlink.io/en/messages/common.html#MAV_TYPE
_VEHICLE_FAMILY = {
    0: ("Generic", "Generic"),
    1: ("Plane", "Fixed-wing"),
    2: ("Copter", "Quadrotor"),
    3: ("Copter", "Coaxial helicopter"),
    4: ("Heli", "Helicopter"),
    5: ("AntennaTracker", "Antenna tracker"),
    6: ("Generic", "GCS"),
    7: ("Plane", "Airship"),
    8: ("Plane", "Free balloon"),
    9: ("Generic", "Rocket"),
    10: ("Rover", "Ground rover"),
    11: ("Rover", "Surface boat"),
    12: ("Sub", "Submarine"),
    13: ("Copter", "Hexarotor"),
    14: ("Copter", "Octorotor"),
    15: ("Copter", "Tricopter"),
    16: ("Plane", "Flapping wing"),
    19: ("Plane", "VTOL Tailsitter Duo"),
    20: ("Plane", "VTOL Tailsitter Quad"),
    21: ("Plane", "VTOL Tiltrotor"),
    22: ("Plane", "VTOL"),
    23: ("Plane", "VTOL"),
    24: ("Plane", "VTOL"),
    25: ("Plane", "VTOL"),
    27: ("Rover", "Surface boat"),
    29: ("Copter", "Dodecarotor"),
}

# --- FIRMWARE_VERSION_TYPE ---------------------------------------------------
# https://mavlink.io/en/messages/common.html#FIRMWARE_VERSION_TYPE
_FW_VERSION_TYPE = {
    0: "dev",
    64: "alpha",
    128: "beta",
    192: "rc",
    255: "official",
}

# --- MAV_PROTOCOL_CAPABILITY (bitmask) ---------------------------------------
# https://mavlink.io/en/messages/common.html#MAV_PROTOCOL_CAPABILITY
_CAPABILITIES = {
    1 << 0: "MISSION_FLOAT",
    1 << 1: "PARAM_FLOAT",
    1 << 2: "MISSION_INT",
    1 << 3: "COMMAND_INT",
    1 << 4: "PARAM_ENCODE_BYTEWISE",
    1 << 5: "FTP",
    1 << 6: "SET_ATTITUDE_TARGET",
    1 << 7: "SET_POSITION_TARGET_LOCAL_NED",
    1 << 8: "SET_POSITION_TARGET_GLOBAL_INT",
    1 << 9: "TERRAIN",
    1 << 10: "RESERVED3",
    1 << 11: "FLIGHT_TERMINATION",
    1 << 12: "COMPASS_CALIBRATION",
    1 << 13: "MAVLINK2",
    1 << 14: "MISSION_FENCE",
    1 << 15: "MISSION_RALLY",
    1 << 16: "RESERVED2",
    1 << 17: "PARAM_ENCODE_C_CAST",
}


@dataclass(frozen=True)
class FirmwareVersion:
    """Decoded ``AUTOPILOT_VERSION.flight_sw_version`` field."""

    major: int
    minor: int
    patch: int
    version_type: str

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        if self.version_type and self.version_type != "official":
            return f"{base}-{self.version_type}"
        return base


def decode_fw_version(packed: int) -> FirmwareVersion:
    """Unpack ``flight_sw_version`` (uint32) into major/minor/patch + type.

    The field is packed as ``(major << 24) | (minor << 16) | (patch << 8) | type``.
    """
    major = (packed >> 24) & 0xFF
    minor = (packed >> 16) & 0xFF
    patch = (packed >> 8) & 0xFF
    type_byte = packed & 0xFF
    return FirmwareVersion(
        major=major,
        minor=minor,
        patch=patch,
        version_type=_FW_VERSION_TYPE.get(type_byte, f"unknown(0x{type_byte:02x})"),
    )


def decode_autopilot(autopilot: int) -> str:
    """Map a ``MAV_AUTOPILOT`` value to a friendly vendor name."""
    return _AUTOPILOT_NAMES.get(autopilot, f"Unknown({autopilot})")


def decode_vehicle(mav_type: int) -> tuple[str, str]:
    """Map a ``MAV_TYPE`` value to ``(ardupilot_firmware_family, description)``.

    e.g. ``2`` (QUADROTOR) -> ``("Copter", "Quadrotor")``.
    """
    return _VEHICLE_FAMILY.get(mav_type, ("Unknown", f"MAV_TYPE {mav_type}"))


def decode_git_hash(custom_version: object) -> str:
    """Decode ``flight_custom_version`` (8 bytes) into the source git hash.

    ArduPilot stores the first characters of the git commit hash there as ASCII.
    Accepts a bytes/bytearray/list-of-int, as pymavlink may hand back any of them.
    """
    if custom_version is None:
        return ""
    if isinstance(custom_version, (bytes, bytearray)):
        raw = bytes(custom_version)
    else:
        raw = bytes(int(b) & 0xFF for b in custom_version)
    # Trim trailing NULs and decode printable ASCII only.
    text = raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
    return text


def decode_capabilities(flags: int) -> list[str]:
    """Expand a ``capabilities`` bitmask into a sorted list of flag names."""
    names = [name for bit, name in _CAPABILITIES.items() if flags & bit]
    # Append any unknown high bits so nothing is silently dropped.
    known = 0
    for bit in _CAPABILITIES:
        known |= bit
    leftover = flags & ~known
    if leftover:
        names.append(f"UNKNOWN(0x{leftover:x})")
    return sorted(names)


def format_uid(uid: int, uid2: object = None) -> str:
    """Format the board UID. Prefers the 18-byte ``uid2`` when present."""
    if uid2:
        raw = bytes(int(b) & 0xFF for b in uid2)
        raw = raw.rstrip(b"\x00")
        if raw:
            return raw.hex()
    if uid:
        return f"{uid:016x}"
    return ""
