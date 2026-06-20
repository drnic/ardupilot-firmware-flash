"""Unit tests for the pure decoding helpers."""

from fcdetect import decode


def test_decode_fw_version_official():
    # ArduCopter 4.5.7 official: major=4, minor=5, patch=7, type=255
    packed = (4 << 24) | (5 << 16) | (7 << 8) | 255
    fw = decode.decode_fw_version(packed)
    assert (fw.major, fw.minor, fw.patch) == (4, 5, 7)
    assert fw.version_type == "official"
    assert str(fw) == "4.5.7"


def test_decode_fw_version_beta_suffix():
    packed = (4 << 24) | (6 << 16) | (0 << 8) | 128
    fw = decode.decode_fw_version(packed)
    assert fw.version_type == "beta"
    assert str(fw) == "4.6.0-beta"


def test_decode_fw_version_rc():
    packed = (4 << 24) | (5 << 16) | (0 << 8) | 192
    fw = decode.decode_fw_version(packed)
    assert fw.version_type == "rc"
    assert str(fw) == "4.5.0-rc"


def test_decode_fw_version_unknown_type():
    packed = (1 << 24) | (2 << 16) | (3 << 8) | 7
    fw = decode.decode_fw_version(packed)
    assert fw.version_type.startswith("unknown")


def test_decode_autopilot():
    assert decode.decode_autopilot(3) == "ArduPilot"
    assert decode.decode_autopilot(12) == "PX4"
    assert decode.decode_autopilot(99).startswith("Unknown")


def test_decode_vehicle_copter():
    assert decode.decode_vehicle(2) == ("Copter", "Quadrotor")
    assert decode.decode_vehicle(13)[0] == "Copter"


def test_decode_vehicle_plane_rover_sub():
    assert decode.decode_vehicle(1)[0] == "Plane"
    assert decode.decode_vehicle(10)[0] == "Rover"
    assert decode.decode_vehicle(12)[0] == "Sub"


def test_decode_vehicle_unknown():
    family, desc = decode.decode_vehicle(200)
    assert family == "Unknown"
    assert "200" in desc


def test_decode_git_hash_from_bytes():
    assert decode.decode_git_hash(b"1a2b3c4d") == "1a2b3c4d"


def test_decode_git_hash_from_list_with_padding():
    data = list(b"abc12345") + [0, 0]
    assert decode.decode_git_hash(data) == "abc12345"


def test_decode_git_hash_empty():
    assert decode.decode_git_hash(None) == ""
    assert decode.decode_git_hash([0, 0, 0]) == ""


def test_decode_capabilities_known_bits():
    flags = (1 << 1) | (1 << 5) | (1 << 13)  # PARAM_FLOAT | FTP | MAVLINK2
    caps = decode.decode_capabilities(flags)
    assert "PARAM_FLOAT" in caps
    assert "FTP" in caps
    assert "MAVLINK2" in caps
    assert caps == sorted(caps)


def test_decode_capabilities_unknown_bit_preserved():
    flags = 1 << 30
    caps = decode.decode_capabilities(flags)
    assert any(c.startswith("UNKNOWN") for c in caps)


def test_format_uid_prefers_uid2():
    assert decode.format_uid(0xDEADBEEF, [0xAA, 0xBB, 0x00, 0x00]) == "aabb"


def test_format_uid_falls_back_to_uid():
    assert decode.format_uid(0x1, None) == "0000000000000001"


def test_format_uid_empty():
    assert decode.format_uid(0, None) == ""
