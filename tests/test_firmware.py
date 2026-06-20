"""Tests for manifest parsing, selection and caching (no network)."""

import gzip
import json

import pytest

from fcdetect import firmware as fw


def make_manifest():
    def entry(vehicletype, platform, ver, vtype, latest=0, board_id=9, usbid=None,
              fmt="apj"):
        major, minor, patch = (int(x) for x in ver.split("."))
        return {
            "vehicletype": vehicletype,
            "platform": platform,
            "board_id": board_id,
            "USBID": usbid or [],
            "format": fmt,
            "url": f"https://firmware.ardupilot.org/{vehicletype}/{platform}/{ver}.apj",
            "mav-firmware-version": ver,
            "mav-firmware-version-major": major,
            "mav-firmware-version-minor": minor,
            "mav-firmware-version-patch": patch,
            "mav-firmware-version-type": vtype,
            "git-sha": "abcdef1234567890",
            "latest": latest,
        }

    return {
        "firmware": [
            entry("Plane", "CubeOrange", "4.5.7", "OFFICIAL", latest=1,
                  usbid=["0x2DAE/0x1016"]),
            entry("Plane", "CubeOrange", "4.5.6", "OFFICIAL"),
            entry("Plane", "CubeOrange", "4.6.0", "BETA"),
            entry("Plane", "Pixhawk1", "4.5.7", "OFFICIAL", board_id=9,
                  usbid=["0x0483/0x5740"]),
            entry("Copter", "CubeOrange", "4.5.7", "OFFICIAL"),
            # A non-apj entry that must be filtered out.
            entry("Plane", "CubeOrange", "4.5.7", "OFFICIAL", fmt="hex"),
        ]
    }


def test_normalize_vehicle_and_channel():
    assert fw.normalize_vehicle("arduplane") == "Plane"
    assert fw.normalize_vehicle("Copter") == "Copter"
    assert fw.normalize_channel("stable") == "OFFICIAL"
    assert fw.normalize_channel("latest") == "LATEST"
    with pytest.raises(fw.FirmwareError):
        fw.normalize_vehicle("spaceship")


def test_parse_entries_filters_non_apj():
    entries = fw.parse_entries(make_manifest())
    assert all(e.url.endswith(".apj") for e in entries)
    # 6 raw entries, one is format=hex -> 5 apj entries.
    assert len(entries) == 5


def test_parse_usbids():
    entries = fw.parse_entries(make_manifest())
    cube = next(e for e in entries if e.platform == "CubeOrange" and e.version == "4.5.7"
                and e.version_type == "OFFICIAL")
    assert cube.usbids == ((0x2DAE, 0x1016),)
    assert cube.matches_usb(0x2DAE, 0x1016)
    assert not cube.matches_usb(0x1209, 0x5740)


def test_select_prefers_latest_then_version():
    entries = fw.parse_entries(make_manifest())
    chosen = fw.select_firmware(entries, "Plane", "OFFICIAL", "CubeOrange")
    assert chosen.version == "4.5.7"
    assert chosen.latest is True


def test_find_entries_channel_filtering():
    entries = fw.parse_entries(make_manifest())
    beta = fw.find_entries(entries, "Plane", "BETA", "CubeOrange")
    assert [e.version for e in beta] == ["4.6.0"]


def test_select_no_match_raises():
    entries = fw.parse_entries(make_manifest())
    with pytest.raises(fw.FirmwareError):
        fw.select_firmware(entries, "Plane", "OFFICIAL", "NoSuchBoard")


def test_available_platforms():
    entries = fw.parse_entries(make_manifest())
    assert fw.available_platforms(entries, "Plane", "OFFICIAL") == [
        "CubeOrange", "Pixhawk1"]


def test_cache_path_includes_version_and_sha(monkeypatch, tmp_path):
    monkeypatch.setattr(fw, "cache_dir", lambda: tmp_path)
    entries = fw.parse_entries(make_manifest())
    entry = fw.select_firmware(entries, "Plane", "OFFICIAL", "CubeOrange")
    path = fw.firmware_cache_path(entry)
    assert path.name == "4.5.7-OFFICIAL-abcdef12.apj"
    assert path.parent == tmp_path / "firmware" / "Plane" / "CubeOrange"


def test_fetch_manifest_caches(monkeypatch, tmp_path):
    monkeypatch.setattr(fw, "cache_dir", lambda: tmp_path)
    payload = gzip.compress(json.dumps(make_manifest()).encode())

    calls = {"n": 0}

    class FakeResp:
        def __init__(self, data):
            self._data = data

        def read(self):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        calls["n"] += 1
        return FakeResp(payload)

    monkeypatch.setattr(fw.urllib.request, "urlopen", fake_urlopen)

    m1 = fw.fetch_manifest()
    assert "firmware" in m1
    assert calls["n"] == 1
    # Second call within TTL should hit the on-disk cache, not the network.
    fw.fetch_manifest()
    assert calls["n"] == 1
    # refresh=True forces a re-download.
    fw.fetch_manifest(refresh=True)
    assert calls["n"] == 2


def test_download_firmware_uses_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(fw, "cache_dir", lambda: tmp_path)
    entries = fw.parse_entries(make_manifest())
    entry = fw.select_firmware(entries, "Plane", "OFFICIAL", "CubeOrange")

    calls = {"n": 0}

    class FakeResp:
        def read(self):
            return b"APJ-BYTES"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        calls["n"] += 1
        return FakeResp()

    monkeypatch.setattr(fw.urllib.request, "urlopen", fake_urlopen)

    p1 = fw.download_firmware(entry)
    assert p1.read_bytes() == b"APJ-BYTES"
    assert calls["n"] == 1
    # Cached -> no second download.
    p2 = fw.download_firmware(entry)
    assert p1 == p2
    assert calls["n"] == 1
