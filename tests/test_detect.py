"""Tests for the detection flow using a fake MAVLink connection."""

import pytest

from fcdetect.detect import gather_info


class FakeMsg:
    """A stand-in for a pymavlink message object."""

    def __init__(self, mtype, src_system=1, src_component=1, **fields):
        self._type = mtype
        self._src_system = src_system
        self._src_component = src_component
        for k, v in fields.items():
            setattr(self, k, v)

    def get_type(self):
        return self._type

    def get_srcSystem(self):
        return self._src_system

    def get_srcComponent(self):
        return self._src_component


class FakeMav:
    def __init__(self):
        self.sent = []

    def command_long_send(self, *args):
        self.sent.append(args)


class FakeConnection:
    """Minimal stand-in for a pymavlink connection.

    ``heartbeat`` is returned by wait_heartbeat; ``queue`` is drained by
    recv_match in order.
    """

    def __init__(self, heartbeat, queue):
        self.target_system = 1
        self.target_component = 1
        self._heartbeat = heartbeat
        self._queue = list(queue)
        self.mav = FakeMav()

    def wait_heartbeat(self, timeout=None):
        return self._heartbeat

    def recv_match(self, type=None, blocking=False, timeout=None):
        wanted = set(type) if isinstance(type, (list, tuple)) else {type}
        while self._queue:
            msg = self._queue.pop(0)
            if msg.get_type() in wanted:
                return msg
        return None


def make_autopilot_version():
    return FakeMsg(
        "AUTOPILOT_VERSION",
        flight_sw_version=(4 << 24) | (5 << 16) | (7 << 8) | 255,
        flight_custom_version=list(b"1a2b3c4d"),
        board_version=0x00BA0021,
        vendor_id=0x2DAE,
        product_id=0x1011,
        uid=0xABCDEF0123456789,
        uid2=[0] * 18,
        capabilities=(1 << 1) | (1 << 5) | (1 << 13),
    )


def test_gather_info_full():
    hb = FakeMsg("HEARTBEAT", autopilot=3, type=2, src_system=1, src_component=1)
    conn = FakeConnection(hb, [make_autopilot_version()])

    info = gather_info(conn, port="/dev/fake", baud=115200, timeout=1.0)

    assert info.autopilot == "ArduPilot"
    assert info.vehicle_family == "Copter"
    assert info.vehicle_description == "Quadrotor"
    assert info.firmware_version == "4.5.7"
    assert info.firmware_type == "official"
    assert info.git_hash == "1a2b3c4d"
    assert info.vendor_id == 0x2DAE
    assert "FTP" in info.capabilities
    assert info.system_id == 1
    # A request for AUTOPILOT_VERSION should have been sent.
    assert conn.mav.sent


def test_gather_info_collects_banner():
    hb = FakeMsg("HEARTBEAT", autopilot=3, type=1)
    banner = FakeMsg("STATUSTEXT", text="ArduPlane V4.5.7 (1a2b3c4d)")
    conn = FakeConnection(hb, [banner, make_autopilot_version()])

    info = gather_info(conn, port="/dev/fake", baud=57600, timeout=1.0)

    assert info.vehicle_family == "Plane"
    assert any("ArduPlane" in line for line in info.banner)


def test_gather_info_decodes_bytes_statustext():
    hb = FakeMsg("HEARTBEAT", autopilot=3, type=10)
    banner = FakeMsg("STATUSTEXT", text=b"ArduRover V4.5.7")
    conn = FakeConnection(hb, [banner, make_autopilot_version()])

    info = gather_info(conn, port="/dev/fake", baud=115200, timeout=1.0)

    assert info.vehicle_family == "Rover"
    assert "ArduRover V4.5.7" in info.banner


def test_gather_info_no_heartbeat_raises():
    conn = FakeConnection(None, [])
    with pytest.raises(TimeoutError):
        gather_info(conn, port="/dev/fake", baud=115200, timeout=0.5)


def test_gather_info_to_dict_serialisable():
    import json

    hb = FakeMsg("HEARTBEAT", autopilot=3, type=2)
    conn = FakeConnection(hb, [make_autopilot_version()])
    info = gather_info(conn, port="/dev/fake", baud=115200, timeout=1.0)
    # Must be JSON-serialisable for the --json output path.
    json.dumps(info.to_dict())
