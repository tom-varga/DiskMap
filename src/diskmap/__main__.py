"""Where the ``diskmap`` command starts, and ``python -m diskmap``, which admin scans run as root.

Ctrl-C while Python is still importing the command would print a traceback, so until that's done
it just ends the process, quietly.
"""

import signal


def main() -> None:
    """Import the command-line interface and run it."""
    before = signal.getsignal(signal.SIGINT)
    if before == signal.default_int_handler:
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    from diskmap.cli import main as cli

    signal.signal(signal.SIGINT, before)
    cli()


if __name__ == "__main__":
    main()
