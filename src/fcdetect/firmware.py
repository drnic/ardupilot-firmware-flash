"""Fetch, cache and select ArduPilot firmware from the official manifest.

ArduPilot publishes every build it ships in a single gzipped index at
``https://firmware.ardupilot.org/manifest.json.gz``. Each entry points at a
``.apj`` file (the format the serial bootloader accepts) and carries enough
metadata -- vehicle type, board ``platform``/``board_id``, USB IDs, version and
release channel -- to pick the right firmware for a given board.

The manifest download and ``.apj`` download are the only I/O here; everything
else (parsing, vehicle/channel aliasing, entry selection) is kept pure so it can
be unit-tested without the network, the way :mod:`fcdetect.decode` is.
"""

from __future__ import annotations

import gzip
import json
import os
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

MANIFEST_URL = "https://firmware.ardupilot.org/manifest.json.gz"

# Default time-to-live for the cached manifest. The manifest changes when new
# builds are published; an hour keeps "latest" reasonably fresh without
# re-downloading ~2 MB on every invocation.
MANIFEST_TTL = 3600

# User-facing vehicle name -> manifest ``vehicletype``. Accepts both the short
# name ("plane") and the firmware name ("arduplane").
VEHICLE_ALIASES = {
    "plane": "Plane",
    "arduplane": "Plane",
    "copter": "Copter",
    "arducopter": "Copter",
    "rover": "Rover",
    "ardurover": "Rover",
    "sub": "Sub",
    "ardusub": "Sub",
    "tracker": "AntennaTracker",
    "antennatracker": "AntennaTracker",
    "blimp": "Blimp",
    "heli": "Heli",
}

# User-facing channel -> manifest ``mav-firmware-version-type``.
CHANNEL_ALIASES = {
    "stable": "OFFICIAL",
    "official": "OFFICIAL",
    "beta": "BETA",
    "latest": "LATEST",
    "dev": "LATEST",
}


class FirmwareError(Exception):
    """Raised when firmware cannot be located, downloaded or selected."""


def normalize_vehicle(name: str) -> str:
    """Map a user vehicle name to a manifest ``vehicletype`` (e.g. Plane)."""
    key = name.strip().lower()
    try:
        return VEHICLE_ALIASES[key]
    except KeyError:
        choices = ", ".join(sorted(set(VEHICLE_ALIASES)))
        raise FirmwareError(f"Unknown vehicle '{name}'. Try one of: {choices}")


def normalize_channel(name: str) -> str:
    """Map a user channel name to a manifest version type (e.g. OFFICIAL)."""
    key = name.strip().lower()
    try:
        return CHANNEL_ALIASES[key]
    except KeyError:
        choices = ", ".join(sorted(set(CHANNEL_ALIASES)))
        raise FirmwareError(f"Unknown channel '{name}'. Try one of: {choices}")


def cache_dir() -> Path:
    """Return (creating if needed) the cache directory for manifest + firmware."""
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache"
    )
    path = Path(base) / "fcdetect"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass(frozen=True)
class FirmwareEntry:
    """A single ``.apj`` firmware build from the manifest."""

    vehicletype: str
    platform: str
    board_id: int | None
    usbids: tuple[tuple[int, int], ...]
    version: str
    version_tuple: tuple[int, int, int]
    version_type: str  # OFFICIAL / BETA / LATEST / ...
    git_sha: str
    url: str
    latest: bool
    brand_name: str | None = None

    def matches_usb(self, vid: int | None, pid: int | None) -> bool:
        if vid is None or pid is None:
            return False
        return (vid, pid) in self.usbids

    def describe(self) -> str:
        label = self.brand_name or self.platform
        return f"{self.vehicletype} {self.version} ({self.version_type}) for {label}"


def _parse_usbids(raw: object) -> tuple[tuple[int, int], ...]:
    """Parse manifest USBID entries like ``"0x1209/0x5740"`` into (vid, pid)."""
    if not raw:
        return ()
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    out: list[tuple[int, int]] = []
    for item in items:
        try:
            vid_s, pid_s = str(item).split("/", 1)
            out.append((int(vid_s, 16), int(pid_s, 16)))
        except (ValueError, AttributeError):
            continue
    return tuple(out)


def _version_tuple(entry: dict) -> tuple[int, int, int]:
    """Best-effort (major, minor, patch) for ordering builds."""
    try:
        return (
            int(entry.get("mav-firmware-version-major", 0)),
            int(entry.get("mav-firmware-version-minor", 0)),
            int(entry.get("mav-firmware-version-patch", 0)),
        )
    except (TypeError, ValueError):
        return (0, 0, 0)


def parse_entries(manifest: dict) -> list[FirmwareEntry]:
    """Turn a decoded manifest into a list of ``.apj`` :class:`FirmwareEntry`."""
    entries: list[FirmwareEntry] = []
    for raw in manifest.get("firmware", []):
        if raw.get("format") != "apj":
            continue
        board_id = raw.get("board_id")
        entries.append(
            FirmwareEntry(
                vehicletype=raw.get("vehicletype", ""),
                platform=raw.get("platform", ""),
                board_id=int(board_id) if board_id is not None else None,
                usbids=_parse_usbids(raw.get("USBID")),
                version=str(raw.get("mav-firmware-version", "")),
                version_tuple=_version_tuple(raw),
                version_type=raw.get("mav-firmware-version-type", ""),
                git_sha=str(raw.get("git-sha", "")),
                url=raw.get("url", ""),
                latest=bool(raw.get("latest", 0)),
                brand_name=raw.get("brand_name"),
            )
        )
    return entries


def find_entries(
    entries: list[FirmwareEntry],
    vehicle: str,
    channel: str,
    board: str | None = None,
) -> list[FirmwareEntry]:
    """Filter entries by vehicletype + version type (+ platform), best first.

    ``vehicle`` and ``channel`` are *normalized* values (e.g. "Plane",
    "OFFICIAL"). Results are sorted with the manifest ``latest`` flag first, then
    by descending version.
    """
    matched = [
        e
        for e in entries
        if e.vehicletype == vehicle
        and e.version_type == channel
        and (board is None or e.platform == board)
    ]
    matched.sort(key=lambda e: (e.latest, e.version_tuple), reverse=True)
    return matched


def available_platforms(
    entries: list[FirmwareEntry], vehicle: str, channel: str
) -> list[str]:
    """Sorted, de-duplicated platform names available for vehicle + channel."""
    return sorted({e.platform for e in find_entries(entries, vehicle, channel)})


def select_firmware(
    entries: list[FirmwareEntry],
    vehicle: str,
    channel: str,
    board: str,
) -> FirmwareEntry:
    """Pick the single best firmware for a vehicle/channel/board, or raise."""
    matched = find_entries(entries, vehicle, channel, board)
    if not matched:
        raise FirmwareError(
            f"No {channel} {vehicle} firmware found for board '{board}'."
        )
    return matched[0]


def fetch_manifest(refresh: bool = False, ttl: int = MANIFEST_TTL) -> dict:
    """Return the decoded manifest, caching the gzip to disk with a TTL."""
    cached = cache_dir() / "manifest.json.gz"
    fresh = (
        cached.exists()
        and not refresh
        and (time.time() - cached.stat().st_mtime) < ttl
    )
    if not fresh:
        try:
            req = urllib.request.Request(
                MANIFEST_URL, headers={"User-Agent": "fcdetect"}
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            cached.write_bytes(data)
        except OSError as exc:
            if not cached.exists():
                raise FirmwareError(f"Could not download manifest: {exc}")
            # Network down but we have a stale copy -- use it rather than fail.
    raw = gzip.decompress(cached.read_bytes())
    return json.loads(raw)


def firmware_cache_path(entry: FirmwareEntry) -> Path:
    """Local cache path for an entry's ``.apj`` (keyed by version + git sha)."""
    sha = (entry.git_sha or "nosha")[:8]
    name = f"{entry.version or 'dev'}-{entry.version_type}-{sha}.apj"
    return cache_dir() / "firmware" / entry.vehicletype / entry.platform / name


def download_firmware(entry: FirmwareEntry, refresh: bool = False) -> Path:
    """Download (or reuse the cached) ``.apj`` for ``entry`` and return its path.

    Released builds are immutable, so a present cache file is reused. The git sha
    is part of the cache key, so a new "latest"/dev build re-downloads.
    """
    dest = firmware_cache_path(entry)
    if dest.exists() and not refresh:
        return dest
    if not entry.url:
        raise FirmwareError(f"Manifest entry for {entry.platform} has no URL.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".apj.part")
    try:
        req = urllib.request.Request(entry.url, headers={"User-Agent": "fcdetect"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            tmp.write_bytes(resp.read())
    except OSError as exc:
        raise FirmwareError(f"Could not download firmware from {entry.url}: {exc}")
    tmp.replace(dest)
    return dest
