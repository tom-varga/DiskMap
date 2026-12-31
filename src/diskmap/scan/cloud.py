"""iCloud Drive: where macOS keeps it, what to call its folders, and the space left in the plan.

Everything in iCloud Drive has an entry in one folder in the user's Library, whether or not it's
downloaded: the user's own files in ``com~apple~CloudDocs``, and one folder for each app that
stores documents there. Photos, device backups, Messages and Mail use iCloud space too, but
aren't there.
"""

from __future__ import annotations

import os
import re

from .tree import Tree

FOLDER = os.path.expanduser("~/Library/Mobile Documents")
NAME = "iCloud Drive"
#: The folder in it that holds what the user put in iCloud Drive, rather than an app.
OWN_FILES = "com~apple~CloudDocs"
#: Prints the space left in the user's iCloud plan. macOS has no public call for it.
QUOTA_COMMAND = ("/usr/bin/brctl", "quota")


def exists() -> bool:
    """Return whether this Mac has an iCloud Drive folder."""
    return os.path.isdir(FOLDER)


def is_cloud(real_root: str) -> bool:
    """Return whether a scan of ``real_root`` is of the whole of iCloud Drive."""
    return os.path.abspath(real_root) == FOLDER


def holds(real_path: str) -> bool:
    """Return whether ``real_path`` is in iCloud Drive."""
    return os.path.abspath(real_path).startswith(FOLDER + "/")


def parse_quota(output: str) -> int | None:
    """Return the bytes left in the plan from what ``QUOTA_COMMAND`` printed, or None."""
    found = re.match(r"\s*(\d+) bytes of quota remaining", output)
    return int(found[1]) if found else None


def add_labels(tree: Tree) -> None:
    """Give iCloud Drive's own folders the names Finder shows, such as "Pages".

    On the disk they're called things like ``com~apple~Pages``.
    """
    if not is_cloud(tree.real_root):
        return
    try:
        from Foundation import NSFileManager
    except ImportError:  # not macOS
        return
    shown = NSFileManager.defaultManager().displayNameAtPath_
    for d in tree.root.dirs:
        if d.name == OWN_FILES:
            d.label = "Your files"
        elif "~" in d.name and not d.label:
            # Some apps' names start with an invisible mark for the direction of the text.
            d.label = str(shown(tree.real_path(d)) or "").strip("\u200e\u200f ")
