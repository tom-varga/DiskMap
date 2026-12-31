"""Entry point for the packaged desktop app (see packaging/diskmap.spec).

Bypasses the Click CLI for the GUI: a double-clicked .app has no argv worth parsing, and macOS
sometimes appends a `-psn_...` launch-services argument that would otherwise reach Click as an
unrecognized option.

The exceptions are ``scan-worker``, which an admin scan runs as root, and ``growth-worker``, which
the home page runs: DiskMap runs this same executable with that argument (see
diskmap.scan.access.worker_command and growth_command), and it goes to the CLI.
"""

import os
import sys

from diskmap.gui import run_gui


def main() -> int:
    """Run the scan worker if asked to, otherwise the GUI; return the exit code."""
    args = sys.argv[1:]
    if args and args[0] in ("scan-worker", "growth-worker"):
        from diskmap.cli import main as cli

        cli(args=args, prog_name="DiskMap")  # exits with the command's status
        return 0
    path = next((a for a in args if os.path.isdir(a)), None)
    return run_gui([sys.argv[0]], path=path)


if __name__ == "__main__":
    sys.exit(main())
