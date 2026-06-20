"""Tests for serial-port scoring and auto-detection."""

from fcdetect.ports import PortInfo, guess_fc_port


def make_port(**kw):
    base = dict(
        device="/dev/tty.usbmodem1101",
        description="",
        vid=None,
        pid=None,
        serial_number=None,
        manufacturer=None,
    )
    base.update(kw)
    return PortInfo(**base)


def test_known_vendor_scores_high():
    cube = make_port(vid=0x2DAE, description="Cube Orange")
    plain = make_port(device="/dev/tty.Bluetooth-Incoming-Port")
    assert cube.score() > plain.score()


def test_vendor_label():
    assert make_port(vid=0x2DAE).vendor_label.startswith("Hex")
    assert make_port(vid=0x1234).vendor_label is None


def test_bluetooth_penalised():
    bt = make_port(device="/dev/tty.Bluetooth-Incoming-Port")
    assert bt.score() < 0


def test_usbmodem_keyword_bonus():
    p = make_port(device="/dev/tty.usbmodem1101")
    assert p.score() > 0


def test_guess_fc_port_picks_best():
    ports = [
        make_port(device="/dev/tty.Bluetooth-Incoming-Port"),
        make_port(device="/dev/tty.usbmodem1101", vid=0x2DAE, description="Cube"),
    ]
    assert guess_fc_port(ports) == "/dev/tty.usbmodem1101"


def test_guess_fc_port_none_when_no_signal():
    ports = [make_port(device="/dev/tty.Bluetooth-Incoming-Port")]
    assert guess_fc_port(ports) is None


def test_guess_fc_port_empty():
    assert guess_fc_port([]) is None
