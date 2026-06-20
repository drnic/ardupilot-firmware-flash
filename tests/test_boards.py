"""Tests for mapping a detected board to manifest platform candidates."""

from fcdetect import boards
from fcdetect import firmware as fw
from fcdetect.detect import FlightControllerInfo

from test_firmware import make_manifest


def info(**kw):
    base = dict(port="/dev/ttyACM0", baud=115200)
    base.update(kw)
    return FlightControllerInfo(**base)


def entries():
    return fw.parse_entries(make_manifest())


def test_match_by_usb_id():
    fc = info(vendor_id=0x2DAE, product_id=0x1016)
    matched = boards.match_platforms(fc, entries(), "Plane")
    assert matched == ["CubeOrange"]


def test_match_by_port_usb_id():
    fc = info()  # no MAVLink vendor/product id
    matched = boards.match_platforms(
        fc, entries(), "Plane", port_vid=0x0483, port_pid=0x5740)
    assert matched == ["Pixhawk1"]


def test_match_by_banner():
    fc = info(banner=["ArduPlane V4.5.7", "CubeOrange 00410033"])
    matched = boards.match_platforms(fc, entries(), "Plane")
    assert matched == ["CubeOrange"]


def test_no_match_returns_empty():
    fc = info(vendor_id=0x1111, product_id=0x2222, banner=["mystery board"])
    matched = boards.match_platforms(fc, entries(), "Plane")
    assert matched == []


def test_ambiguous_banner_returns_multiple():
    # Each banner line's first token is a platform name; two lines -> two hits.
    fc = info(banner=["CubeOrange 00410033", "Pixhawk1 002C0046"])
    matched = boards.match_platforms(fc, entries(), "Plane")
    assert matched == ["CubeOrange", "Pixhawk1"]


def test_banner_first_token_avoids_substring_false_positive():
    # "MatekF405-Wing" must not also match a hypothetical "MatekF405".
    es = entries() + [
        boards.FirmwareEntry(
            vehicletype="Plane", platform="CubeOrangePlus", board_id=140,
            usbids=(), version="4.5.7", version_tuple=(4, 5, 7),
            version_type="OFFICIAL", git_sha="deadbeef", url="x.apj", latest=False,
        )
    ]
    fc = info(banner=["CubeOrange 00410033 32385112"])
    assert boards.match_platforms(fc, es, "Plane") == ["CubeOrange"]


def test_match_is_channel_independent():
    # The USBID only appears on the stable CubeOrange entry, but platform
    # identity should resolve regardless of which channel will be flashed.
    fc = info(vendor_id=0x2DAE, product_id=0x1016)
    matched = boards.match_platforms(fc, entries(), "Plane")
    assert matched == ["CubeOrange"]
