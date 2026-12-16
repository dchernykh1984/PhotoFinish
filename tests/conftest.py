"""Shared Qt fixtures for the window tests.

main_window is excluded from coverage, so these Qt-level tests are what keeps its
handlers from drifting silently. Every window runs in a folder of its own and starts
no recorder: ``spawned`` lists the cameras it would have started.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QProcess
from PySide6.QtWidgets import QApplication

from app import main_window as mw
from app import output_list, paths, site_upload
from app.recorder import launcher

_app = QApplication.instance() or QApplication([])


class _Process:
    """A recorder that would be running."""

    def poll(self) -> int | None:
        return None


@pytest.fixture(autouse=True)
def copies(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """The output's copies after each change, in a folder of the test's own and
    never in the developer's ``temp/``: patched apart from ``monkeypatch``, which a
    test may undo."""
    folder = tmp_path_factory.mktemp("copies")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(output_list, "_copies", lambda: folder)
        yield folder


class _NoNetwork:
    """The site's transport in a test that sets none: no request leaves the test."""

    def request(self, *args: object) -> tuple[int, bytes]:
        raise OSError("no network in the tests")


@pytest.fixture(autouse=True)
def no_site() -> Iterator[None]:
    """No window reaches a site, nor asks the system for the computer's id: one that
    sends gets a transport with no network, and every test runs on one computer.
    Patched apart from ``monkeypatch``, which a test may undo."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(site_upload, "Http", _NoNetwork)
        patch.setattr(site_upload, "computer_id", lambda: "test-computer")
        yield


@pytest.fixture
def base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder the program keeps its data in, for this test."""
    monkeypatch.setattr(paths, "base_dir", lambda: tmp_path)
    return tmp_path


# The utc5 fixture's state: the span of Unix seconds daylight saving is on for.
type Zone = dict[str, tuple[float, float] | None]


@pytest.fixture
def utc5(monkeypatch: pytest.MonkeyPatch) -> Zone:
    """UTC+5 standard time for the line scale, with daylight saving on for the moments
    in ``["dst"]``, a ``(from, to)`` span of Unix seconds the test sets, and off for
    every other moment, now among them: a time on the line scale is then the same on
    every computer, and one asked about the wrong moment shows. ``time.timezone`` and
    the local time's daylight-saving flag are the two that ``app.lines`` reads. The
    local time is UTC+5's in every field, an hour more in daylight saving, with its
    zone name and offset to match: segment names come out the same everywhere too.
    """
    monkeypatch.setattr(time, "timezone", -5 * 3600)
    zone: Zone = {"dst": None}

    def localtime(seconds: float | None = None) -> time.struct_time:
        at = time.time() if seconds is None else seconds
        span = zone["dst"]
        on = span is not None and seconds is not None and span[0] <= at < span[1]
        hours = 6 if on else 5
        return time.struct_time(
            (*time.gmtime(at + hours * 3600)[:8], int(on)),
            {"tm_zone": f"+{hours:02d}", "tm_gmtoff": hours * 3600},
        )

    monkeypatch.setattr(time, "localtime", localtime)
    return zone


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def spawn(camera_id: str) -> _Process:
        calls.append(camera_id)
        return _Process()

    monkeypatch.setattr(launcher, "spawn", spawn)
    return calls


class Analyzer(QObject):
    """An analyser process that would be running, until its input is closed; one
    ``slow`` still on its segment, until it is killed."""

    def __init__(self, camera_id: str) -> None:
        super().__init__()
        self.camera_id, self.running, self.slow, self.killed = (
            camera_id,
            True,
            False,
            False,
        )

    def state(self) -> QProcess.ProcessState:
        if self.running:
            return QProcess.ProcessState.Running
        return QProcess.ProcessState.NotRunning

    def closeWriteChannel(self) -> None:  # noqa: N802 - QProcess's name
        self.running = self.running and self.slow

    def kill(self) -> None:
        self.running, self.killed = False, True


@pytest.fixture
def analyzers(monkeypatch: pytest.MonkeyPatch) -> list[Analyzer]:
    """The analysers the window starts, none of them a process."""
    started: list[Analyzer] = []

    def start(camera_id: str, parent: object) -> Analyzer:
        started.append(Analyzer(camera_id))
        return started[-1]

    monkeypatch.setattr(mw, "start_analyzer", start)
    return started


def _offline(model: mw.models.Model, *args: object, **kwargs: object) -> Path:
    raise mw.models.FetchError(f"{model.title} cannot be downloaded: no network")


@pytest.fixture
def make_window(
    base: Path,
    spawned: list[str],
    analyzers: list[Analyzer],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[[], mw.MainWindow]]:
    # A model a window would fetch -- the number reader, with a detector chosen --
    # is not, from the tests: one that wants a download patches fetch itself.
    monkeypatch.setattr(mw.models, "fetch", _offline)
    made: list[mw.MainWindow] = []

    def make() -> mw.MainWindow:
        window = mw.MainWindow()
        # As a referee does, the tests look at a frame once it is on screen: the
        # window refuses to time on a picture still on its way.
        for name in MOVES:
            setattr(window, name, _settling(window, getattr(window, name)))
        settled(window)
        made.append(window)
        return window

    yield make
    for window in made:
        window.close()
        window.deleteLater()


@pytest.fixture
def win(make_window: Callable[[], mw.MainWindow]) -> mw.MainWindow:
    """A MainWindow under the offscreen platform, in a folder of its own."""
    return make_window()


MOVES = (
    "step",
    "step_ms",
    "seek_ms",
    "seek_line",
    "go_live",
    "next_rider",
    "previous_rider",
    "poll",
)


def settled(window: mw.MainWindow) -> None:
    """Every camera's frame on screen, none on its way."""
    wait_until(lambda: not any(c.view.waiting for c in window.cameras.values()))


def _settling(
    window: mw.MainWindow, move: Callable[..., object]
) -> Callable[..., object]:
    def moved(*args: object, **kwargs: object) -> object:
        done = move(*args, **kwargs)
        settled(window)
        return done

    return moved


def wait_until(condition: Callable[[], bool], seconds: float = 10) -> None:
    """Run Qt's events until ``condition`` holds."""
    until = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < until, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)
