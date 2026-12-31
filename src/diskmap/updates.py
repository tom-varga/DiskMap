"""Whether a newer DiskMap has been released: asks GitHub for the latest version number.

This is the only time DiskMap itself goes online. It happens when the user chooses Check for
Updates, or once a day if they turned that on. Nothing about the user, the Mac or its files is
sent. Only the version number is read from the answer, and the page to download from is fixed here,
so the answer can't send anyone anywhere else.
"""

from __future__ import annotations

import json
import re

RELEASES_PAGE = "https://github.com/tom-varga/DiskMap/releases/latest"
_LATEST = "https://api.github.com/repos/tom-varga/DiskMap/releases/latest"
#: macOS's own curl: it uses the system's certificates, which the packaged Python doesn't have.
#: ``-q`` leaves out the user's ``.curlrc``.
COMMAND = (
    "/usr/bin/curl", "-q", "--silent", "--fail", "--proto", "=https", "--max-time", "15",
    "--max-filesize", "1000000", "--user-agent", "DiskMap", _LATEST,
)  # fmt: skip
#: Seconds between automatic checks.
EVERY = 86_400


def parse_latest(answer: bytes) -> str | None:
    """Return the version in GitHub's answer, such as "1.2.0", or None if there isn't one."""
    try:
        tag = json.loads(answer)["tag_name"]
    except (ValueError, KeyError, TypeError):
        return None
    found = re.fullmatch(r"v(\d{1,6}\.\d{1,6}\.\d{1,6})", tag) if isinstance(tag, str) else None
    return found[1] if found else None


def _order(version: str) -> tuple[int, int, int, bool]:
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", version)
    if found is None:
        return (0, 0, 0, False)
    # 1.2.0.dev3 is a build on the way to 1.2.0, so it comes before it.
    return (int(found[1]), int(found[2]), int(found[3]), ".dev" not in version)


def is_newer(latest: str, current: str) -> bool:
    """Return whether version ``latest`` came after ``current``."""
    return _order(latest) > _order(current)


def is_due(last: float, now: float) -> bool:
    """Return whether to check again, having last checked at ``last`` (0: never)."""
    return not 0 <= now - last < EVERY
