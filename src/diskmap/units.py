"""Formatting sizes and counts for people."""

from __future__ import annotations

_UNITS = ("bytes", "KB", "MB", "GB", "TB", "PB")


def fmt_size(n: int) -> str:
    """Format a byte count the way Finder does, in powers of 1000: ``1.5 GB``, ``812 KB``."""
    if n < 1000:
        return f"{n} bytes" if n != 1 else "1 byte"
    value = float(n)
    for unit in _UNITS[1:]:
        value /= 1000
        if value < 999.95 or unit == _UNITS[-1]:
            return f"{value:.1f} {unit}"
    raise AssertionError("unreachable")


def fmt_count(n: int, word: str, plural: str | None = None) -> str:
    """Format a count with its noun: ``1 file``, ``2,048 files``."""
    return f"{n:,} {word if n == 1 else plural or word + 's'}"
