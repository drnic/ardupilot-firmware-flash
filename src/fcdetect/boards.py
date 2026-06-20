"""Map a *connected* flight controller to candidate manifest ``platform`` names.

Detection (:mod:`fcdetect.detect`) tells us what is running on the board but not
directly which firmware ``platform`` it is (e.g. ``CubeOrange``). We narrow the
manifest down to the boards that plausibly match the attached hardware using two
independent signals:

* **USB VID:PID** -- compared against each manifest entry's ``USBID`` list. This
  comes from the ``AUTOPILOT_VERSION`` message and/or the serial port itself.
* **Boot banner** -- ArduPilot's STATUSTEXT boot lines usually name the board,
  so we substring-match candidate ``platform`` names against the banner.

The matching is pure (no I/O) so it can be unit-tested. The caller is expected
to require an explicit ``--board`` when this returns zero or many candidates.
"""

from __future__ import annotations

from .detect import FlightControllerInfo
from .firmware import FirmwareEntry

# Many boards share the generic pid.codes ArduPilot USB id (e.g. 1209:5741), so a
# USB match can resolve to *hundreds* of platforms. Above this count we treat the
# USB signal as non-discriminating and fall back to the banner / an explicit
# --board, rather than dumping an unusable candidate list.
USB_AMBIGUITY_LIMIT = 12


def _banner_tokens(banner: list[str]) -> set[str]:
    """First whitespace-delimited token of each banner line, lower-cased.

    ArduPilot's banner names the board on its own line as ``<platform> <uid…>``,
    so the first token is the platform name (e.g. ``MatekF405-Wing``). Matching
    the token exactly avoids false positives from substring overlap between
    related platform names (``MatekF405`` vs ``MatekF405-Wing``).
    """
    tokens = set()
    for line in banner:
        parts = line.split()
        if parts:
            tokens.add(parts[0].lower())
    return tokens


def match_platforms(
    info: FlightControllerInfo,
    entries: list[FirmwareEntry],
    vehicle: str,
    *,
    port_vid: int | None = None,
    port_pid: int | None = None,
) -> list[str]:
    """Return candidate ``platform`` names for the attached board.

    Platform identity is channel-independent, so this considers every build for
    ``vehicle`` (the stable channel usually carries the richest USBID metadata);
    the caller then selects firmware in the desired channel. ``port_vid`` /
    ``port_pid`` let the caller pass the USB IDs of the chosen serial port in
    addition to the ones reported over MAVLink.

    The boot banner is the strongest signal (it names the board); USB ids are
    used to confirm it, or as a fallback only when they are not hopelessly
    ambiguous. Returns a sorted list -- 0 or >1 entries means the caller should
    ask for an explicit ``--board``.
    """
    candidates = [e for e in entries if e.vehicletype == vehicle]
    banner_tokens = _banner_tokens(info.banner)
    usb_pairs = {
        (vid, pid)
        for vid, pid in ((info.vendor_id, info.product_id), (port_vid, port_pid))
        if vid is not None and pid is not None
    }

    banner_hits = {e.platform for e in candidates if e.platform.lower() in banner_tokens}
    usb_hits = {
        e.platform
        for e in candidates
        if any(e.matches_usb(vid, pid) for vid, pid in usb_pairs)
    }

    if banner_hits and usb_hits:
        # Prefer the intersection (both signals agree); fall back to the banner.
        matched = (banner_hits & usb_hits) or banner_hits
    elif banner_hits:
        matched = banner_hits
    elif 0 < len(usb_hits) <= USB_AMBIGUITY_LIMIT:
        matched = usb_hits
    else:
        matched = set()
    return sorted(matched)
