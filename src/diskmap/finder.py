"""Hand files to macOS: show them in Finder, open them, move them to the Trash.

Moving to the Trash is one of the three changes DiskMap may make (see CLAUDE.md), and only after
the user confirms it. It goes through ``NSFileManager``, as Finder does, so Put Back works.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def reveal(path: str) -> None:
    """Select ``path`` in a Finder window."""
    subprocess.run(["open", "-R", path], check=False)


def open_item(path: str) -> None:
    """Open ``path`` in its default app (a folder opens in Finder)."""
    subprocess.run(["open", path], check=False)


def trash(path: str) -> str:
    """Move ``path`` to the Trash and return where it went.

    Raises:
        OSError: if it couldn't be moved, with macOS's explanation.
    """
    from Foundation import NSURL, NSFileManager

    url = NSURL.fileURLWithPath_(path)
    ok, new_url, error = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        url, None, None
    )
    if not ok:
        reason = error.localizedDescription() if error is not None else "unknown error"
        raise OSError(f"Couldn't move {Path(path).name} to the Trash: {reason}")
    return str(new_url.path()) if new_url is not None else ""
