"""Closing the app, from the terminal or its window, idle or busy: it ends soon and quietly.

These run the app as a separate process, since they're about how the process ends.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from diskmap.gui.jobs import CancelToken
from diskmap.gui.signals import QUIT_SIGNALS

pytestmark = pytest.mark.gui

# Starts the app with scans that go on until they're stopped, and prints "ready" from its event
# loop, once a scan has started if there's to be one. Then it's closed from outside by a signal,
# or here by HOW.
APP = """
import sys, threading
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
from diskmap.gui import run_gui
from diskmap.gui.main_window import MainWindow
from diskmap.gui.window import scanning
from diskmap.scan import walker

how, path = sys.argv[1], sys.argv[2] or None
scanning.QUIT_WAIT_MS = 500
started = threading.Event()
run = walker.Scanner.run

def endless(self):
    started.set()
    if how == "stuck":
        threading.Event().wait()
    self._cancel.wait()
    return run(self)

walker.Scanner.run = endless
show = MainWindow.show

def shown(self):
    show(self)
    QTimer.singleShot(0, lambda: ready(self))

def ready(window):
    if path:
        started.wait()
    print("ready", flush=True)
    if how == "close":
        window.close()
    elif how == "quit":
        QApplication.quit()
    elif how == "dialog":
        QMessageBox.question(window, "Sure?", "Sure?")

MainWindow.show = shown
sys.exit(run_gui(["diskmap"], path))
"""


@pytest.fixture(autouse=True)
def _signals_not_ignored():
    """Undo ignored signals, which the app would inherit: `pytest &` in a script ignores Ctrl-C."""
    before = {sig: signal.getsignal(sig) for sig in QUIT_SIGNALS}
    for sig, handler in before.items():
        if handler == signal.SIG_IGN:
            signal.signal(sig, signal.SIG_DFL)
    yield
    for sig, handler in before.items():
        signal.signal(sig, handler)


def start(how: str, path: Path | None) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", APP, how, str(path or "")],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )


def wait_ready(app: subprocess.Popen[str]) -> None:
    assert app.stdout is not None
    assert app.stdout.readline() == "ready\n"


def assert_clean_end(app: subprocess.Popen[str]) -> str:
    try:
        _, err = app.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        app.kill()
        app.communicate()
        pytest.fail("the app was still running 20 seconds after it was closed")
    assert app.returncode == 0, err
    for word in ("Traceback", "KeyboardInterrupt", "Exception", "QThread"):
        assert word not in err
    return err


@pytest.mark.parametrize("busy", [False, True], ids=["idle", "scanning"])
@pytest.mark.parametrize("sig", QUIT_SIGNALS)
def test_signals_quit(sig: signal.Signals, busy: bool, sample: Path, support_dir: Path):
    app = start("signal", sample if busy else None)
    wait_ready(app)
    app.send_signal(sig)
    app.send_signal(sig)  # as when both uv and the terminal pass it on
    assert_clean_end(app)
    # It quit properly: the window's place was saved, and the scan it stopped wasn't.
    assert (support_dir / "settings.json").exists()
    assert not list(support_dir.rglob("*.dmscan"))


@pytest.mark.parametrize("busy", [False, True], ids=["idle", "scanning"])
@pytest.mark.parametrize("how", ["close", "quit"])
def test_closing_the_window_and_quit(how: str, busy: bool, sample: Path):
    app = start(how, sample if busy else None)
    wait_ready(app)
    assert_clean_end(app)


def test_a_signal_quits_with_a_dialog_open():
    app = start("dialog", None)
    wait_ready(app)
    app.send_signal(signal.SIGINT)
    assert_clean_end(app)


def test_a_job_that_wont_stop_doesnt_keep_the_app_running(sample: Path):
    app = start("stuck", sample)
    wait_ready(app)
    app.send_signal(signal.SIGINT)
    assert "without waiting any longer" in assert_clean_end(app)


def test_nohup_still_works():
    """A signal ignored from the start stays ignored."""
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # the fixture puts it back
    app = start("signal", None)
    wait_ready(app)
    app.send_signal(signal.SIGHUP)
    with pytest.raises(subprocess.TimeoutExpired):
        app.wait(1)
    app.send_signal(signal.SIGTERM)
    assert_clean_end(app)


@pytest.mark.parametrize("module", ["diskmap.cli", "PySide6.QtWidgets"])
def test_ctrl_c_while_starting_is_quiet(module: str):
    """Ctrl-C while the command, or then Qt, is being imported."""
    code = f"""
import os, signal, sys
class Interrupt:
    def find_spec(self, name, path=None, target=None):
        if name == {module!r}:
            os.kill(os.getpid(), signal.SIGINT)
sys.meta_path.insert(0, Interrupt())
sys.argv = ["diskmap", "gui"]
from diskmap.__main__ import main
main()
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20)
    assert done.returncode == -signal.SIGINT
    assert done.stderr == ""


def test_on_cancel_calls_back_once_even_when_late():
    token, calls = CancelToken(), []
    token.on_cancel(lambda: calls.append("early"))
    assert calls == []
    token.cancel()
    token.cancel()
    token.on_cancel(lambda: calls.append("late"))
    assert calls == ["early", "late"]
