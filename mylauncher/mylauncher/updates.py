"""Finding, downloading and starting a newer haptixJI installer.

The launcher asks GitHub for the repository's releases, picks the newest
launcher release, and if it is newer than this copy offers to download its
installer. Nothing is installed without the person saying yes, the file is
checked against the release's ``SHA256SUMS.txt`` before it runs, and only
files from this project's own releases are accepted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__

REPO = "haptixJI/haptixJI"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases?per_page=15"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
SETUP_NAME = "MyLauncher-Setup.exe"
SUMS_NAME = "SHA256SUMS.txt"
TAG = re.compile(r"^launcher-(\d+)\.(\d+)\.(\d+)-build(\d+)$")
USER_AGENT = "haptixJI-updater"


class UpdateError(Exception):
    """Something went wrong in a way worth telling the person plainly."""


@dataclass(frozen=True)
class Release:
    tag: str
    name: str
    version: tuple[int, int, int, int]
    build: int
    setup_url: str
    sums_url: str


def current_build() -> int | None:
    """The build number baked in when this copy was made, or ``None`` for a
    copy run from source."""
    try:
        from . import buildinfo  # written by the build workflow, not kept in git

        return int(buildinfo.BUILD)
    except Exception:  # noqa: BLE001 - absent or unreadable means "not a release"
        return None


def current_version() -> tuple[int, int, int, int] | None:
    build = current_build()
    if build is None:
        return None
    major, minor, patch = (int(p) for p in __version__.split(".")[:3])
    return (major, minor, patch, build)


def parse_tag(tag: str) -> tuple[int, int, int, int] | None:
    match = TAG.match(tag or "")
    return tuple(int(g) for g in match.groups()) if match else None  # type: ignore[return-value]


def newest(releases: list[dict]) -> Release | None:
    """The newest usable launcher release in GitHub's list."""
    best: Release | None = None
    for item in releases:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        version = parse_tag(str(item.get("tag_name", "")))
        if version is None:
            continue
        urls = {
            a.get("name"): a.get("browser_download_url", "")
            for a in item.get("assets", [])
            if isinstance(a, dict)
        }
        setup, sums = urls.get(SETUP_NAME, ""), urls.get(SUMS_NAME, "")
        if not (setup.startswith(DOWNLOAD_PREFIX) and sums.startswith(DOWNLOAD_PREFIX)):
            continue
        if best is None or version > best.version:
            best = Release(str(item["tag_name"]), str(item.get("name") or item["tag_name"]), version, version[3], setup, sums)
    return best


def is_newer(release: Release, mine: tuple[int, int, int, int] | None) -> bool:
    return mine is not None and release.version > mine


def _get(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:  # noqa: S310 - https URLs built above
        return reply.read()


def check(timeout: float = 10.0) -> Release | None:
    """The newest release if it is newer than this copy, else ``None``."""
    try:
        releases = json.loads(_get(RELEASES_URL, timeout))
    except Exception as exc:  # noqa: BLE001 - offline, rate-limited, bad JSON: all "could not check"
        raise UpdateError(f"Could not reach GitHub ({exc}).") from exc
    latest = newest(releases if isinstance(releases, list) else [])
    return latest if latest and is_newer(latest, current_version()) else None


def expected_hash(sums_text: str, name: str) -> str | None:
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == name and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    return None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(release: Release, progress: Callable[[float], None] | None = None, folder: Path | None = None) -> Path:
    """Fetch the installer, check it against the release's hash list and
    return its path. A file that does not match is deleted."""
    folder = folder or Path(tempfile.gettempdir()) / "haptixJI-update"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / SETUP_NAME
    try:
        sums = _get(release.sums_url, 20.0).decode("utf-8", "replace")
        want = expected_hash(sums, SETUP_NAME)
        if want is None:
            raise UpdateError("The release has no checksum for the installer, so it was not downloaded.")
        request = urllib.request.Request(release.setup_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as reply, open(target, "wb") as out:  # noqa: S310
            total = int(reply.headers.get("Content-Length") or 0)
            done = 0
            while chunk := reply.read(1 << 18):
                out.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(min(done / total, 1.0))
    except UpdateError:
        raise
    except Exception as exc:  # noqa: BLE001
        target.unlink(missing_ok=True)
        raise UpdateError(f"The download failed ({exc}).") from exc
    if sha256_of(target) != want:
        target.unlink(missing_ok=True)
        raise UpdateError("The downloaded installer did not match its checksum, so it was deleted.")
    return target


def start_installer(path: Path) -> None:
    """Start the installer on its own, so it keeps going after this program
    closes."""
    if os.name != "nt":
        raise UpdateError("Updating from inside the launcher only works on Windows.")
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    subprocess.Popen([str(path)], close_fds=True, creationflags=flags)  # noqa: S603
