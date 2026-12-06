"""새 버전 알림: at start, whether the latest build on the download page is newer than this program.

The download page (the GitHub release ``fundus-viewer-latest``) carries the release notes, whose first
"### 버전 X.Y.Z" is the version of its build. Nothing is sent but the request for that page (no patient, no
computer details); without the internet, or when GitHub does not answer in a few seconds, nothing is said.
Installing stays by hand: the program only shows where to download.
"""
from __future__ import annotations

import json
import re
import urllib.request

API = "https://api.github.com/repos/kukje1980/Image-capture/releases/tags/fundus-viewer-latest"
PAGE = "https://github.com/kukje1980/Image-capture/releases/tag/fundus-viewer-latest"
DOWNLOADS = "https://github.com/kukje1980/Image-capture/releases/download/fundus-viewer-latest/"
TIMEOUT = 5.0
_VER = re.compile(r"버전\s+(\d+(?:\.\d+){1,3})")


def installer_name(version: str) -> str:
    """The file of a build: one installer, its version in its name (0.13.39; the workflow makes it)."""
    return f"FundusViewer-{version}-Setup.exe"


def download_url(version: str) -> str:
    """Where the installer of ``version`` is downloaded; the page when the version is not a version."""
    return DOWNLOADS + installer_name(version) if parse(version) else PAGE


def parse(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(version).strip().split("."))
    except ValueError:
        return ()


def version_in(notes: str) -> str:
    """The first version the release notes name ("" if none)."""
    m = _VER.search(notes or "")
    return m.group(1) if m else ""


def fetch(url: str = API, timeout: float = TIMEOUT) -> str:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "FundusViewer"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8")).get("body") or ""


def newer(current: str, fetch_notes=fetch) -> str:
    """The version on the download page when it is newer than ``current``; "" otherwise or on any failure."""
    try:
        latest = version_in(fetch_notes())
    except Exception:
        return ""
    return latest if latest and parse(latest) > parse(current) else ""
