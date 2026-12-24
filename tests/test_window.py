"""The window: cameras, the video, moving through it."""

from __future__ import annotations

import html
import json
import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import av
import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QAction, QImage, QKeySequence, QScreen, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStyle,
)

from app import analysis, output_list, phone_status, playback, session
from app import main_window as mw
from app.analysis import models
from app.lines import parse_time, scale_time, to_line_scale
from app.main_window import start_analyzer
from app.recorder import free_ids, launcher
from app.recorder.segments import SegmentWriter
from app.recorder.testcam import read_time, render
from app.version import version
from app.widgets.camera_dialog import CameraDialog
from tests.conftest import Zone, settled, wait_until
from tests.test_sound import beeping, recorded


def downloading(win: mw.MainWindow) -> models.Model | None:
    """The model the window is downloading, if one."""
    return None if win._job is None else win._job.model


START = 1_761_716_129_587
CAMERA = {"id": "cam1", "name": "Side", "connection": "test", "settings": {"fps": 30}}


def record(base: Path, start: int, frames: int, camera_id: str = "cam1") -> None:
    writer = SegmentWriter(base / "video" / camera_id, fps=30)
    for k in range(frames):
        writer.write(render(start + k * 33, 640, 360), start + k * 33)
    writer.close()


def beating(base: Path, camera_id: str = "cam1", **info: Any) -> None:
    """A recorder that is running, as its heartbeat says."""
    folder = base / "video" / camera_id
    folder.mkdir(parents=True, exist_ok=True)
    beat = {"state": "recording", "frames": 70, "detail": "", "version": version()}
    beat |= info
    beat["heartbeat_ms"] = time.time_ns() // 1_000_000
    (folder / "recorder.json").write_text(json.dumps(beat))


def shown(win: mw.MainWindow) -> int:
    """The moment the frame on screen shows, read from its pixels."""
    image = win.view.image.convertToFormat(QImage.Format.Format_RGB888)
    width, height = image.width(), image.height()
    pixels = np.frombuffer(image.constBits(), np.uint8)
    rows = pixels.reshape(height, image.bytesPerLine())[:, : width * 3]
    return read_time(rows.reshape(height, width, 3))


def showing(win: mw.MainWindow, ms: int) -> Callable[[], bool]:
    return lambda: not win.view.image.isNull() and shown(win) == ms


def test_window_title_names_the_app(win: mw.MainWindow) -> None:
    assert win.windowTitle() == "PhotoFinish"
    assert win.view.text == "Add a camera"
    assert win.recording_banner.isHidden()  # no camera records: nothing to say


@pytest.fixture
def recording(base: Path) -> Path:
    session.save({**session.DEFAULTS, "cameras": [CAMERA]})
    record(base, START, 70)
    beating(base)
    return base


def test_the_newest_frame_is_shown_and_followed(
    recording: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    win = make_window()
    assert spawned == []  # its recorder is running: attached, not started
    wait_until(showing(win, START + 69 * 33))
    assert win.time_label.text().endswith("LIVE")
    assert win.camera_list.item(0).text() == "Side: recording, 70 frames"
    record(recording, START + 5000, 10)
    win.poll()
    wait_until(showing(win, START + 5000 + 9 * 33))
    assert win.timeline.gaps == [(START + 69 * 33, START + 5000)]


def test_stepping_moves_by_frames_and_by_seconds(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-1)
    wait_until(showing(win, START + 68 * 33))
    assert not win.time_label.text().endswith("LIVE")
    win.step(-10)
    wait_until(showing(win, START + 58 * 33))
    win.step_ms(-1000)
    wait_until(showing(win, START + 28 * 33))
    win.step(-100)
    wait_until(showing(win, START))
    win.step_ms(1000)
    wait_until(showing(win, START + 30 * 33))
    win.go_live()
    wait_until(showing(win, START + 69 * 33))


def test_the_keys_step_and_go_live(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    win.show()
    win.activateWindow()
    wait_until(win.isActiveWindow)  # keys reach the shortcuts of the active window
    wait_until(showing(win, START + 69 * 33))
    for key, modifier, place in (
        (Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier, 68),
        (Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier, 58),
        (Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier, 59),
        (Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier, 69),
        (Qt.Key.Key_Left, Qt.KeyboardModifier.ControlModifier, 39),
        (Qt.Key.Key_Right, Qt.KeyboardModifier.ControlModifier, 69),
        (Qt.Key.Key_Home, Qt.KeyboardModifier.NoModifier, 69),
    ):
        QTest.keyClick(win, key, modifier)
        wait_until(showing(win, START + place * 33))
    win.step(-5)
    QTest.keyClick(win, Qt.Key.Key_L)
    wait_until(showing(win, START + 69 * 33))


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The window's clock, moved by hand: playing shows the frame due by it."""
    now = [1000.0]
    monkeypatch.setattr(mw, "time", SimpleNamespace(monotonic=lambda: now[0]))
    return now


def test_play_runs_the_video_at_its_own_speed_and_pause_holds_it(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    assert win.play_button.text() == "Pause"  # live, the video plays on
    win.step(-60)
    assert win.play_button.text() == "Play >"
    win.play()
    assert win.play_timer.isActive()
    assert win.play_button.text() == "Pause"
    clock[0] += 0.33  # ten frames on
    win._play_tick()
    wait_until(showing(win, START + 19 * 33))
    assert not win._frame_on_screen()  # no crossing timed on a moving picture
    win.pause()
    assert not win.play_timer.isActive()
    assert win.play_button.text() == "Play >"
    clock[0] += 1.0
    win._play_tick()  # a tick already on its way moves nothing
    settled(win)
    assert shown(win) == START + 19 * 33
    assert win._frame_on_screen()


def test_a_file_played_to_its_end_stops_on_its_last_frame(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.cameras["cam1"].settings["record"] = False  # a file opened as it is
    win.step(-9)
    win.play()
    clock[0] += 5.0
    win._play_tick()
    assert not win.live
    assert not win.playing
    assert win.play_button.text() == "Play >"
    assert not win.time_label.text().endswith("LIVE")
    settled(win)
    assert shown(win) == START + 69 * 33


def test_stop_stops_playing_even_with_no_frame_to_go_back_to(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    win.play()
    camera = win.cameras["cam1"]
    monkeypatch.setattr(camera.index, "nearest", lambda *a, **k: None)
    win.stop()
    assert not win.playing
    assert not win.play_timer.isActive()
    assert win.play_button.text() == "Play >"


def test_play_starts_from_the_moment_shown_where_the_camera_has_no_frame(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    win.place = None  # a camera chosen that did not film this moment
    win.play()
    assert win.playing
    clock[0] += 0.33
    win._play_tick()
    wait_until(showing(win, START + 19 * 33))


def test_stop_goes_back_to_where_play_started_and_playing_on_reaches_live(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    win.play()
    clock[0] += 0.33
    win._play_tick()
    wait_until(showing(win, START + 19 * 33))
    win.stop()
    wait_until(showing(win, START + 9 * 33))
    assert not win.playing
    assert win.play_button.text() == "Play >"
    win.play()
    clock[0] += 5.0  # past the newest frame
    win._play_tick()
    assert win.live
    assert not win.play_timer.isActive()
    assert win.play_button.text() == "Pause"
    wait_until(showing(win, START + 69 * 33))


def test_the_speed_buttons_halve_and_double_it_x1_always_there(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    names = lambda: (  # noqa: E731
        win.slower_button.text(),
        win.normal_button.isEnabled(),
        win.faster_button.text(),
        win.speed_label.text(),
    )
    assert names() == ("x0.5", False, "x2", "x1")
    win.faster_button.click()
    assert names() == ("x1", True, "x4", "x2")
    for _ in range(4):
        win.faster_button.click()
    assert win.speed_label.text() == "x16"
    assert not win.faster_button.isEnabled()  # x16 at most
    assert win.faster_button.text() == "x16"  # never a speed not offered, x32
    win.normal_button.click()
    assert names() == ("x0.5", False, "x2", "x1")
    for _ in range(4):
        win.slower_button.click()
    assert names() == ("x1/16", True, "x1/8", "x1/16")  # never x1/32
    assert not win.slower_button.isEnabled()  # x1/16 at least
    win.slower_button.click()
    assert win.speed_label.text() == "x1/16"


def test_play_at_a_speed_and_a_speed_changed_while_playing_goes_on_from_the_frame(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    win.faster_button.click()  # x2
    win.play()
    clock[0] += 0.165  # ten frames on at x2
    win._play_tick()
    wait_until(showing(win, START + 19 * 33))
    win.slower_button.click()  # x1, from the frame shown
    clock[0] += 0.33
    win._play_tick()
    wait_until(showing(win, START + 29 * 33))
    win.stop()
    wait_until(showing(win, START + 9 * 33))
    assert win.speed_label.text() == "x1"  # kept through Stop, until changed


def test_play_backwards_and_back_to_forwards_and_pause(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    assert win.back_button.text() == "< Play"
    win.step(-29)  # frame 40
    win.back_button.click()
    assert win.playing
    assert (win.back_button.text(), win.play_button.text()) == ("Pause", "Play >")
    clock[0] += 0.33  # ten frames back
    win._play_tick()
    wait_until(showing(win, START + 30 * 33))
    win.play_button.click()  # forwards from the frame shown
    assert (win.back_button.text(), win.play_button.text()) == ("< Play", "Pause")
    clock[0] += 0.33
    win._play_tick()
    wait_until(showing(win, START + 40 * 33))
    win.back_button.click()
    win.back_button.click()  # pressed again: held
    assert not win.playing
    assert (win.back_button.text(), win.play_button.text()) == ("< Play", "Play >")
    win.stop()  # back to where playing started
    wait_until(showing(win, START + 40 * 33))


def test_backwards_past_the_first_frame_the_first_is_held(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-64)  # frame 5
    win.back_button.click()
    clock[0] += 1.0
    win._play_tick()
    assert not win.playing
    assert not win.play_timer.isActive()
    assert win.back_button.text() == "< Play"
    wait_until(showing(win, START))


def test_playing_backwards_from_live_leaves_live(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    assert win.live
    win.back_button.click()
    assert not win.live
    assert win.playing
    clock[0] += 0.33
    win._play_tick()
    wait_until(showing(win, START + 59 * 33))


def test_stop_after_the_video_was_moved_only_holds_it(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    win.play()
    clock[0] += 0.33
    win._play_tick()
    wait_until(showing(win, START + 19 * 33))
    win.pause()
    win.step(-5)
    win.stop()
    settled(win)
    assert shown(win) == START + 14 * 33  # not back at 9, where Play started
    win.play()
    clock[0] += 5.0
    win._play_tick()  # caught up: Live
    wait_until(showing(win, START + 69 * 33))
    win.stop()
    assert not win.live
    settled(win)
    assert shown(win) == START + 69 * 33


def test_playing_asks_for_the_next_frame_once_the_one_on_its_way_is_shown(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    """On a decoder slower than the camera every frame shown is one asked for:
    the next waits for it, and a late answer never shows on a camera that has
    no frame at the moment."""
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    camera = win.cameras["cam1"]
    red, blue = (QImage(8, 8, QImage.Format.Format_RGB888) for _ in range(2))
    red.fill(Qt.GlobalColor.red)
    blue.fill(Qt.GlobalColor.blue)
    win.play()
    camera.pending = True  # frame 9 still on its way
    asked = camera.wanted
    assert asked is not None
    clock[0] += 0.33
    win._play_tick()
    assert camera.wanted == asked  # frame 19 waits
    win._decoded(asked, red)
    assert win.view.image == red
    win._play_tick()
    wait_until(lambda: win.view.image != red)  # frame 19, asked now
    assert shown(win) == START + 19 * 33
    late = (camera.id, camera.index.frame(0))
    camera.wanted, camera.pending = None, False  # no frame at this moment
    win._decoded(late, blue)
    assert win.view.image != blue


def test_pause_on_a_frame_already_on_screen_asks_for_nothing_again(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    win.play()
    clock[0] += 0.33
    win._play_tick()
    wait_until(showing(win, START + 19 * 33))
    camera = win.cameras["cam1"]
    assert not camera.pending
    asked = camera.wanted
    win.pause()
    assert camera.wanted == asked  # not asked again: no seek, no dimming
    assert not win.view.waiting
    assert win._frame_on_screen()


def test_a_move_while_playing_dims_until_the_frame_moved_to_is_on_screen(
    recording: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    """A frame asked for while playing is not dimmed. Moved to it -- a crossing
    clicked, a seek -- the window must still wait for it before timing."""
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    win.play()
    clock[0] += 0.33
    win._play_tick()  # frame 19 asked for, not dimmed
    mw.MainWindow.seek_ms(win, START + 19 * 33)  # straight away, before it arrives
    assert not win.playing
    assert win.view.waiting
    assert not win._frame_on_screen()
    settled(win)
    assert shown(win) == START + 19 * 33
    assert win._frame_on_screen()


def test_playing_does_nothing_while_the_frame_asked_is_on_its_way(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    moves: list[int] = []
    real = win._go
    monkeypatch.setattr(win, "_go", moves.append)
    win.play()
    camera = win.cameras["cam1"]
    camera.pending = True
    for _ in range(5):
        clock[0] += 0.015
        win._play_tick()
    assert moves == []
    camera.pending = False
    win._play_tick()
    assert moves == [11]
    monkeypatch.setattr(win, "_go", real)


def test_playing_follows_the_lists_a_few_times_a_second_not_at_every_frame(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.step(-60)
    followed: list[int] = []
    monkeypatch.setattr(win, "_follow_lists", followed.append)
    win.play()
    for _ in range(5):  # five frames, a sixth of a second
        clock[0] += 0.033
        win._play_tick()
        win.cameras["cam1"].pending = False
    assert followed == []
    clock[0] += 0.1
    win._play_tick()
    assert len(followed) == 1
    win.pause()
    assert len(followed) == 2  # a held frame: at once


def test_pause_holds_the_live_picture_while_recording_goes_on(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.play_or_pause()
    assert not win.live
    assert win.play_button.text() == "Play >"
    record(recording, START + 5000, 10)
    win.poll()
    settled(win)
    assert shown(win) == START + 69 * 33
    win.play_or_pause()
    assert win.playing


def test_a_click_on_the_timeline_moves_the_video_there(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    win.resize(1000, 600)
    wait_until(showing(win, START + 69 * 33))
    x = win.timeline.x_at(START + 20 * 33)
    QTest.mouseClick(
        win.timeline, Qt.MouseButton.LeftButton, pos=QPointF(x, 20).toPoint()
    )
    wait_until(showing(win, START + 20 * 33))
    assert not win.live


def test_a_phone_sharing_a_port_says_so_in_the_camera_list(
    make_window: Callable[[], mw.MainWindow],
) -> None:
    phone = {"connection": "rtmp", "settings": {"port": 1935, "path": "live/a"}}
    session.save(
        {
            **session.DEFAULTS,
            "cameras": [
                {**phone, "id": "cam1", "name": "Line"},
                {**phone, "id": "cam2", "name": "Side"},
            ],
        }
    )
    win = make_window()
    lines = [win.camera_list.item(i).text() for i in range(2)]
    assert lines[0].startswith("Line: port 1935 is also Side's: each phone needs")
    assert lines[1].startswith("Side: port 1935 is also Line's: each phone needs")


def test_a_camera_added_is_saved_and_its_recorder_started(
    win: mw.MainWindow, spawned: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        CameraDialog, "exec", lambda self: CameraDialog.DialogCode.Accepted
    )
    win.add_camera()
    (camera,) = session.load()["cameras"]
    assert (camera["id"], camera["connection"], camera["record"]) == (
        "cam1",
        "rtmp",  # a phone's streaming app, the dialog's first choice
        True,
    )
    assert spawned == ["cam1"]
    assert win.camera_list.item(0).text() == "Camera 1: starting"
    assert win.view.text == "No video yet"
    monkeypatch.setattr(
        CameraDialog, "exec", lambda self: CameraDialog.DialogCode.Rejected
    )
    win.add_camera()
    assert len(session.load()["cameras"]) == 1


def test_a_phone_with_several_lenses_adds_a_camera_for_each(
    win: mw.MainWindow, spawned: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def accept(dialog: CameraDialog) -> CameraDialog.DialogCode:
        dialog.lenses["ultrawide"].setChecked(True)
        return CameraDialog.DialogCode.Accepted

    monkeypatch.setattr(CameraDialog, "exec", accept)
    saved_first: list[bool] = []
    real = launcher.spawn

    def spawn(camera_id: str) -> Any:  # a recorder reads its camera from the session
        saved_first.append(camera_id in {c["id"] for c in session.load()["cameras"]})
        return real(camera_id)

    monkeypatch.setattr(launcher, "spawn", spawn)
    win.add_camera()
    added = [(c["id"], c["name"]) for c in session.load()["cameras"]]
    assert added == [("cam1", "Camera 1 main"), ("cam2", "Camera 1 ultra-wide")]
    assert spawned == ["cam1", "cam2"]
    assert saved_first == [True, True]
    assert win.camera_list.currentRow() == 0  # the first of them chosen


def test_a_lens_the_phone_leaves_out_is_said_amber_and_the_banner_stays_green(
    base: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    # 007, FR-012: four lenses asked for, the phone cannot run the front beside them.
    phone: dict[str, Any] = {"connection": "rtmp", "phone": "cam2"}
    main = {**phone, "id": "cam2", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam2"}
    front = {**phone, "id": "cam3", "name": "Mi front", "lens": "front"}
    front["settings"] = {"port": 2000, "path": "live/cam3"}
    session.save({**session.DEFAULTS, "cameras": [main, front]})
    record(base, START, 70, "cam2")
    now = time.time_ns() // 1_000_000
    status = {"battery": "80", "left": "front", "at_ms": now, "heard_ms": now}
    beating(base, "cam2", phone=status)
    now_said = {"at_ms": now, "phone_ms": now, "heard_ms": now}
    left = {
        "text": "left out: the phone cannot stream it beside the others",
        **now_said,
    }
    beating(
        base,
        "cam3",
        state="connecting",
        detail="waiting for the phone",
        phone_said=left,
    )
    win = make_window()
    win.poll()
    banner = win.recording_banner
    assert banner.text() == "RECORDING"
    assert mw.GREEN in banner.styleSheet()
    item = win.cameras["cam3"].item
    assert item.text() == "Mi front: the phone leaves this lens out"
    amber = item.data(Qt.ItemDataRole.ForegroundRole)
    assert amber is not None
    assert amber.name() == mw.LEVELS[phone_status.WARN]
    beating(base, "cam2", phone={**status, "left": ""})  # it streams the front now
    win.poll()
    assert banner.text().startswith("NOT RECORDING")
    assert item.text().startswith("Mi front: connecting")
    assert item.data(Qt.ItemDataRole.ForegroundRole) is None


def test_a_lens_left_out_by_an_old_status_is_a_recording_lost(
    base: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    # The main lens was once left out; the phone now streams it alone, and the tele's
    # recorder keeps the last status it heard. Main losing its stream is said red.
    phone: dict[str, Any] = {"connection": "rtmp", "phone": "cam2"}
    main = {**phone, "id": "cam2", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam2"}
    tele = {**phone, "id": "cam3", "name": "Mi tele", "lens": "tele"}
    tele["settings"] = {"port": 2000, "path": "live/cam3"}
    session.save({**session.DEFAULTS, "cameras": [main, tele]})
    long_ago = time.time_ns() // 1_000_000 - 60_000
    old = {"left": "main", "at_ms": long_ago, "heard_ms": long_ago}
    beating(base, "cam2", state="connecting", detail="waiting for the phone")
    beating(base, "cam3", state="connecting", detail="waiting for the phone", phone=old)
    win = make_window()
    win.poll()
    assert win.cameras["cam2"].item.text().startswith("Mi main: connecting")
    assert "Mi main" in win.recording_banner.text()


def test_a_lens_camera_beside_a_garbled_phone_status_is_shown_as_it_is(
    base: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    # A heartbeat of another version, or edited, may hold no table for the phone: the
    # window's tick must not raise on it, as a slot that raises ends the program.
    phone: dict[str, Any] = {"connection": "rtmp", "phone": "cam2"}
    main = {**phone, "id": "cam2", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam2"}
    tele = {**phone, "id": "cam3", "name": "Mi tele", "lens": "tele"}
    tele["settings"] = {"port": 2000, "path": "live/cam3"}
    session.save({**session.DEFAULTS, "cameras": [main, tele]})
    beating(base, "cam2", state="connecting", detail="waiting for the phone")
    beating(base, "cam3", phone="left=main")
    win = make_window()
    win.poll()
    assert win.cameras["cam2"].item.text().startswith("Mi main: connecting")


def test_a_lens_left_out_still_says_what_else_keeps_it_from_recording(
    base: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    # The phone's word replaces what its recorder says, not a clash of ports the
    # referee has to mend before the lens can record at all.
    phone: dict[str, Any] = {"connection": "rtmp", "phone": "cam2"}
    main = {**phone, "id": "cam2", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam2"}
    front = {**phone, "id": "cam3", "name": "Mi front", "lens": "front"}
    front["settings"] = {"port": 1999, "path": "live/cam3"}
    session.save({**session.DEFAULTS, "cameras": [main, front]})
    now = time.time_ns() // 1_000_000
    status = {"left": "front", "at_ms": now, "heard_ms": now}
    beating(base, "cam2", phone=status)
    beating(base, "cam3", state="connecting", detail="waiting for the phone")
    win = make_window()
    win.poll()
    assert win.cameras["cam3"].item.text() == (
        "Mi front: port 1999 is also Mi main's: each phone needs its own; "
        "the phone leaves this lens out"
    )


def test_a_camera_that_does_not_record_says_what_its_phone_said_last(
    base: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    # specs/008: the phone's own words, not only that the connection broke.
    phone: dict[str, Any] = {"connection": "rtmp", "phone": "cam2-0123abcd"}
    main = {**phone, "id": "cam2", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam2"}
    tele = {**phone, "id": "cam3", "name": "Mi tele", "lens": "telephoto"}
    tele["settings"] = {"port": 2000, "path": "live/cam3"}
    session.save({**session.DEFAULTS, "cameras": [main, tele]})
    now = time.time_ns() // 1_000_000
    said = {
        "level": "E",
        "lens": "-",
        "text": "camera error 4: the camera device failed",
    }
    beating(
        base,
        "cam2",
        state="reconnecting",
        detail="[Errno 5] Input/output error",
        phone_said={**said, "at_ms": now, "phone_ms": now, "heard_ms": now},
    )
    beating(
        base,
        "cam3",
        phone_said={**said, "at_ms": now, "phone_ms": now, "heard_ms": now},
    )
    win = make_window()
    win.poll()
    assert win.cameras["cam2"].item.text() == (
        "Mi main: reconnecting: [Errno 5] Input/output error; "
        "the phone: camera error 4: the camera device failed"
    )
    assert win.cameras["cam3"].item.text() == "Mi tele: recording, 70 frames"
    old = now - 120_000  # said two minutes ago, and nothing since: still its word
    old_word = {**said, "at_ms": old, "phone_ms": old, "heard_ms": old}
    beating(base, "cam2", state="connecting", phone_said=old_word)
    win.poll()
    assert win.cameras["cam2"].item.text() == (
        "Mi main: connecting; "
        "the phone, 2 min ago: camera error 4: the camera device failed"
    )


def test_a_recorder_that_runs_no_more_tells_no_word_of_its_phone(
    base: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    # Yesterday's recorder.json holds its phone's last word: not today's reason.
    session.save({**session.DEFAULTS, "cameras": [CAMERA]})
    day_ago = time.time_ns() // 1_000_000 - 86_400_000
    said = {"text": "connection lost", "at_ms": day_ago}
    beating(
        base,
        state="stopped",
        phone_said={**said, "phone_ms": day_ago, "heard_ms": day_ago},
    )
    win = make_window()
    win.poll()
    assert "the phone" not in win.camera_list.item(0).text()


def test_one_camera_alone_and_the_keys_that_switch_between_cameras(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    second = {**CAMERA, "id": "cam2", "name": "Wide"}
    session.save({**session.DEFAULTS, "cameras": [CAMERA, second]})
    record(recording, START, 70, "cam2")
    beating(recording, "cam2")
    win = make_window()
    win.show()
    win.activateWindow()
    wait_until(win.isActiveWindow)  # keys reach the shortcuts of the active window
    side, wide = win.cameras["cam1"], win.cameras["cam2"]
    wait_until(showing(win, START + 69 * 33))
    assert side.view.isVisible() and wide.view.isVisible()
    win.one_camera.click()
    assert side.view.isVisible() and not wide.view.isVisible()
    asked = wide.wanted
    win.step(-10)  # the hidden camera follows the moment, but is not decoded
    wait_until(showing(win, START + 59 * 33))
    assert wide.wanted == asked
    win.number.setFocus()
    QTest.keyClick(win.number, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert win.current == "cam2"
    assert wide.view.isVisible() and not side.view.isVisible()
    wait_until(showing(win, START + 59 * 33))  # at the same moment
    QTest.keyClick(win.number, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
    assert win.current == "cam1"
    QTest.keyClick(win, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert (win.current, win.one_camera.isChecked()) == ("cam2", True)
    QTest.keyClick(win, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
    assert not win.one_camera.isChecked()
    assert side.view.isVisible() and wide.view.isVisible()
    QTest.keyClick(win, Qt.Key.Key_9, Qt.KeyboardModifier.ControlModifier)
    assert (win.current, win.one_camera.isChecked()) == ("cam2", False)  # no camera 9


def test_with_no_camera_chosen_up_is_the_last_and_down_the_first(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    three = [{**CAMERA, "id": f"cam{n}", "name": f"C{n}"} for n in (1, 2, 3)]
    session.save({**session.DEFAULTS, "cameras": three})
    win = make_window()
    win.camera_list.setCurrentRow(-1)
    win.next_camera(-1)
    assert win.camera_list.currentRow() == 2
    win.camera_list.setCurrentRow(-1)
    win.next_camera(1)
    assert win.camera_list.currentRow() == 0


def test_choosing_a_camera_lays_the_views_out_again_only_in_one_camera_mode(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    second = {**CAMERA, "id": "cam2", "name": "Wide"}
    session.save({**session.DEFAULTS, "cameras": [CAMERA, second]})
    win = make_window()
    laid: list[int] = []
    real = win._arrange

    def arrange() -> None:
        laid.append(1)
        real()

    win._arrange = arrange  # type: ignore[method-assign]
    win.camera_list.setCurrentRow(1)
    assert laid == []  # side by side: nothing moves
    win.one_camera.setChecked(True)
    win.camera_list.setCurrentRow(0)
    assert len(laid) == 2  # the mode turned on, then the camera chosen


def test_a_removed_camera_stops_recording_and_keeps_its_video(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: answers.pop(0))
    win.remove_camera()
    assert session.load()["cameras"] == [CAMERA]
    win.remove_camera()
    assert session.load()["cameras"] == []
    folder = recording / "video" / "cam1"
    assert (folder / "stop.request").exists()
    assert list(folder.glob("*-*-*.mkv"))
    assert win.camera_list.count() == 0
    assert win.view.text == "Add a camera"
    win.remove_camera()  # nothing chosen: nothing happens
    assert free_ids(win.cameras, 1) == ["cam2"]  # cam1's recording is still on disk


def test_the_timeline_marks_the_riders_of_the_camera_chosen_from_its_choice(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Another camera chosen, or the one left when the chosen is removed: the
    # rider marks of the camera before stayed on the timeline till the next poll.
    second = {**CAMERA, "id": "cam2", "name": "Front", "offset_ms": 250}
    session.save({**session.DEFAULTS, "cameras": [CAMERA, second]})
    for camera_id in ("cam1", "cam2"):
        record(base, START, 70, camera_id)
        beating(base, camera_id)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
    )
    win = make_window()
    wait_until(lambda: win.moment is not None)
    monkeypatch.setattr(win.analysis_box, "isChecked", lambda: True)
    win.cameras["cam1"].activity.stretches = [(START, START + 500)]
    win.cameras["cam2"].activity.stretches = [(START + 100, START + 300)]
    theirs = [(START + 350, START + 550)]  # cam2's, on its offset
    win.timeline.set_stretches([(START, START + 500)])  # cam1's, as a poll sets them
    win.camera_list.setCurrentRow(1)
    assert win.timeline.stretches == theirs
    win.camera_list.setCurrentRow(0)
    assert win.timeline.stretches == [(START, START + 500)]
    win.remove_camera()
    assert win.current == "cam2"
    assert win.timeline.stretches == theirs


def test_the_timeline_paints_after_the_last_camera_is_removed_with_riders_marked(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Find riders on: the removed camera's stretches stayed till the next poll,
    # the timeline already empty. Its paint failed and left its painter open, and
    # the window crashed at a later paint (0.14.0, twice on 2026-11-22).
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
    )
    win = make_window()
    wait_until(lambda: win.moment is not None)
    first = int(win.cameras["cam1"].index.ms[0])
    win.timeline.set_stretches([(first, first + 500)])
    win.remove_camera()
    win.timeline.grab()


def test_the_list_says_how_much_video_the_phone_still_holds_and_when_it_is_in(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    now = time.time_ns() // 1_000_000
    beating(recording, phone={"unsent_ms": "600000", "heard_ms": str(now - 30_000)})
    win.poll()
    text = win.camera_list.item(0).text()
    assert text.startswith("Side: recording, 70 frames; 10:00 of video on the phone")
    beating(recording, phone={"unsent_ms": "540000", "heard_ms": str(now)})
    win.poll()
    assert win.camera_list.item(0).text().endswith("10%, in about 5 min")
    beating(recording, phone={"unsent_ms": "0", "heard_ms": str(now + 1)})
    win.poll()
    assert win.camera_list.item(0).text() == "Side: recording, 70 frames"


def test_export_video_writes_a_file_for_each_camera_ticked(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    win = make_window()
    out = tmp_path / "out"
    out.mkdir()
    asked: list[dict[str, str]] = []
    told: list[str] = []

    def choose(_parent: object, names: dict[str, str]) -> list[str]:
        asked.append(names)
        return list(names)

    monkeypatch.setattr(mw.export_dialog, "choose_cameras", choose)
    monkeypatch.setattr(mw.QFileDialog, "getExistingDirectory", lambda *_: str(out))
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a: told.append(a[2]))
    win.export_video()
    (progress,) = win.findChildren(mw.QProgressDialog)
    assert progress.windowModality() == Qt.WindowModality.NonModal  # the window on
    wait_until(lambda: bool(told))
    assert asked == [{"cam1": "Side"}]
    assert told == [f"Written:\n{out / 'Side.mp4'}"]
    assert (out / "Side.mp4").stat().st_size > 0
    assert win._export_job is None
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not win.findChildren(mw.QProgressDialog)  # gone with the export


def test_an_export_that_wrote_nothing_says_so_and_one_ended_by_the_close_says_nothing(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    win = make_window()
    warned: list[str] = []
    monkeypatch.setattr(mw.QMessageBox, "warning", lambda *a: warned.append(a[2]))
    job = mw.export_dialog.ExportJob([])
    progress = mw.QProgressDialog()
    win._export_job = job
    win._exported(job, progress, [], "", 2)
    assert warned == [
        "No video could be written.\n2 pieces could not be read and were left out."
    ]
    win._exported(job, progress, [tmp_path / "x.mp4"], "", 0)  # its job gone
    assert len(warned) == 1
    one = mw.export_dialog.ExportJob([])
    win._export_job = one
    win._exported(one, mw.QProgressDialog(), [], "", 1)
    assert warned[-1] == (
        "No video could be written.\n1 piece could not be read and was left out."
    )


def test_a_cancelled_export_s_progress_stays_hidden(win: mw.MainWindow) -> None:
    progress = mw.QProgressDialog("Exporting", "Cancel", 0, 1000, win)
    progress.setMinimumDuration(0)
    mw._progressed(progress, 10)
    progress.cancel()
    mw._progressed(progress, 500)  # the piece under way done after the Cancel
    assert not progress.isVisible()
    assert progress.value() != 500


def test_no_second_export_starts_while_one_is_ending(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[str] = []
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a: told.append(a[2]))
    win._export_job = mw.export_dialog.ExportJob([])
    win.export_video()
    assert told == [
        "An export is under way: wait for it to end, or cancel it, then try again."
    ]


def test_export_video_with_nothing_recorded_says_so(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[str] = []
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a: told.append(a[2]))
    win.export_video()
    assert told == ["No camera has video to export."]


def test_the_list_says_how_each_recorder_is(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    beating(recording, detail="low disk")
    win.poll()
    assert (
        win.camera_list.item(0).text() == "Side: recording, 70 frames, under 2 GB free"
    )
    beating(recording, state="disk_full")
    win.poll()
    assert win.camera_list.item(0).text() == "Side: disk full, recording stopped"


def test_the_list_says_a_recorder_of_another_version_is_being_replaced(
    base: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    # specs/007: the window found 0.5.0's recorder at work after an update.
    session.save({**session.DEFAULTS, "cameras": [CAMERA]})
    beating(base, version="0.5.0")
    win = make_window()
    assert (base / "video" / "cam1" / "stop.request").exists()  # asked to stop
    assert spawned == ["cam1"]  # and this one's at once, to take the camera over
    win.poll()
    assert win.camera_list.item(0).text() == (
        "Side: replacing the recorder of PhotoFinish 0.5.0 with this one's"
    )
    beating(base)  # this one's took the camera over, its heartbeat now
    win.poll()
    assert spawned == ["cam1"]  # no other
    assert win.camera_list.item(0).text() == "Side: recording, 70 frames"


def test_the_corner_says_whether_every_camera_records(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    session.save({**session.load(), "cameras": [{**CAMERA, "offset_ms": 2_000}]})
    win = make_window()
    banner = win.recording_banner
    assert not banner.isHidden()
    assert banner.text() == "RECORDING"
    assert mw.GREEN in banner.styleSheet()
    beating(recording, state="reconnecting", detail="the stream ended")
    win.poll()
    last = scale_time(to_line_scale(START + 69 * 33 + 2_000, False)).split(" ")[1]
    assert banner.text().startswith("NOT RECORDING<br>")  # its time on the line's scale
    assert f"Side: no video since {last.split('.')[0]}</span>" in banner.text()
    assert mw.RED in banner.styleSheet()
    beating(recording)  # the camera is back
    win.poll()
    assert banner.text() == "RECORDING"
    assert mw.GREEN in banner.styleSheet()


def test_under_the_banner_each_phone_says_what_may_stop_its_stream(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    session.save({**session.load(), "cameras": [{**CAMERA, "offset_ms": 2_000}]})
    now = time.time_ns() // 1_000_000
    beating(
        recording,
        phone={"battery": "9", "charging": "0", "wifi": "-61"}
        | {"at_ms": now, "heard_ms": now},
    )
    win = make_window()
    text = win.phones.text()
    assert not win.phones.isHidden()
    assert text.startswith("Side: ")
    assert f"<span style='color: {mw.RED}'>{phone_status.BATTERY} 9%</span>" in text
    assert f"{phone_status.WIFI} -61 dBm" in text  # fine: no colour of its own
    assert "gray" not in text
    old = {"battery": "57", "charging": "1", "at_ms": START, "heard_ms": START}
    beating(recording, phone=old)
    win.poll()  # a status heard long ago: the phone's last word, greyed, with its time
    last = scale_time(to_line_scale(START + 2_000, False)).split(" ")[1].split(".")[0]
    assert "color: gray" in win.phones.text()
    assert f"at {last}" in win.phones.text()
    beating(recording, phone={"at_ms": now, "heard_ms": now})  # nothing it could tell
    win.poll()
    assert win.phones.isHidden()
    beating(recording)  # a camera that is no phone has no line
    win.poll()
    assert win.phones.isHidden()


def test_a_camera_that_no_longer_records_has_no_phone_line(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    now = time.time_ns() // 1_000_000
    beating(recording, phone={"battery": "57", "at_ms": now, "heard_ms": now})
    session.save({**session.load(), "cameras": [{**CAMERA, "record": False}]})
    win = make_window()
    win.poll()
    assert win.phones.isHidden()


def test_a_phone_s_line_greys_once_its_recorder_stops_beating(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    frozen = time.time_ns() // 1_000_000 - 8_000  # its last beat, 8 s ago
    beat = {"state": "recording", "frames": 70, "detail": "", "heartbeat_ms": frozen}
    heard = frozen - 500  # just before
    beat["phone"] = {"battery": "57", "at_ms": heard, "heard_ms": heard}
    (recording / "video" / "cam1" / "recorder.json").write_text(json.dumps(beat))
    win.poll()
    assert "color: gray" in win.phones.text()


def test_the_corner_counts_only_cameras_that_record_and_names_them_as_text(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    card = {"id": "cam9", "name": "Card", "connection": "file", "record": False}
    session.save({**session.DEFAULTS, "cameras": [card]})
    win = make_window()
    assert win.recording_banner.isHidden()  # a file opened as it is records nothing
    session.save({**session.DEFAULTS, "cameras": [card, {**CAMERA, "name": "<i>"}]})
    win = make_window()
    win.poll()  # its recorder only started: nothing recorded yet
    assert not win.recording_banner.isHidden()
    assert win.recording_banner.text().endswith("&lt;i&gt;: no video yet</span>")


def journal(path: Path) -> list[dict[str, Any]]:
    text = path.with_name(path.name + ".journal.txt").read_text()
    return [json.loads(line) for line in text.splitlines()]


def choose(monkeypatch: pytest.MonkeyPatch, path: Path | str) -> None:
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))


def test_enter_adds_a_crossing_at_the_frame_shown(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = recording / "results_video.txt"
    win = make_window()
    choose(monkeypatch, out)
    win.choose_output()
    assert session.load()["output"] == out.name  # inside the folder: goes with its copy
    assert win.output_button.text() == f"Output: {out.name}"
    assert win.output_button.toolTip() == str(out)
    wait_until(showing(win, START + 69 * 33))
    win.step(-9)
    win.number.setText(" 15 ")
    QTest.keyClick(win.number, Qt.Key.Key_Return)
    moment = scale_time(to_line_scale(START + 60 * 33, False))
    assert out.read_text() == f"15#{moment}#nextLap#\n"
    assert win.number.text() == ""
    assert win.statusBar().currentMessage() == f"Added 15 at {moment}"
    (entry,) = journal(out)
    frame = win.cameras["cam1"].index.frame(60)
    assert entry["op"] == "add"
    assert entry["method"] == "frame"
    assert entry["camera"] == "cam1"
    assert entry["frames"] == [[frame.path.name, frame.pts, START + 60 * 33]]
    assert entry["offsets"] == {"camera_ms": 0, "source_ms": 0}
    win.finish.setChecked(True)
    assert session.load()["finish_mode"] is True
    win.number.setText("16")
    win.add_crossing()
    assert out.read_text().splitlines()[-1] == f"16#{moment}#finish#"


@pytest.mark.parametrize(
    ("summer", "dst"),
    [(False, False), (False, True), (True, True), (True, False)],
    ids=[
        "option-off-winter",
        "option-off-summer",
        "option-on-summer",
        "option-on-winter",
    ],
)
def test_the_time_shown_is_the_time_a_crossing_at_the_frame_gets(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    utc5: Zone,
    summer: bool,
    dst: bool,
) -> None:
    """The referee times by the label: a crossing added at the frame shown gets the
    time it shows, the camera's offset and the timing source's in both, and the
    summer hour too while daylight saving is on, and only then: not in a winter race."""
    # Daylight saving on for the race's moments, an hour back too, and not for now.
    utc5["dst"] = (START / 1000 - 7200, START / 1000 + 3600) if dst else None
    # Every time below is written out, not worked out with the window's arithmetic:
    # at UTC+5, an hour later in summer time, on day 20390 of the line scale.
    hour = 11 if summer and dst else 10
    newest = f"{hour}:35:33.690"  # the newest frame, with the first offsets
    moment = f"{hour}:35:30.607"  # frame 60, with the second
    # The timing source's line for the rider at the newest frame, a second before the
    # video's moment for it with the camera's offset: aligning on it gives -1000 ms.
    passing = f"{hour}:35:33.924"
    (base / "results.txt").write_text(f"7#20390 {passing}#nextLap#\n")
    session.save(
        {
            **session.DEFAULTS,
            "cameras": [{**CAMERA, "offset_ms": 40}],
            "input": "results.txt",
            "output": "out.txt",
            "source_offset_ms": -1234,
            "summer_time": summer,
        }
    )
    record(base, START, 70)
    beating(base)
    win = make_window()
    wait_until(showing(win, START + 69 * 33))  # live, on the newest frame
    record(base, START + 5000, 10)  # and frames go on coming in
    win.poll()
    wait_until(showing(win, START + 5000 + 9 * 33))
    assert win.time_label.text() == f"{newest} LIVE"  # the live label moved on too
    win.number.setText("14")
    win.add_crossing()
    win.input_view.selectRow(0)
    win.align_source()  # the referee aligns again, on that rider
    assert win.session["source_offset_ms"] == -1000
    assert win.time_label.text() == f"{passing} LIVE"  # moved with the alignment
    win.step(-19)
    wait_until(showing(win, START + 60 * 33))  # the frame the referee looks at
    assert win.time_label.text() == moment  # and the time read before the click
    win.number.setText("15")
    win.add_crossing()
    added = (base / "out.txt").read_text().splitlines()
    assert added == [  # in time order, the input's line followed into the output too
        f"15#20390 {moment}#nextLap#",
        f"14#20390 {newest}#nextLap#",
        f"7#20390 {passing}#nextLap#",
    ]
    # Each crossing's entry: its line, the frame it was timed on, the offsets then.
    adds = [e for e in journal(base / "out.txt") if e["op"] == "add"]
    first = {"camera_ms": 40, "source_ms": -1234}
    second = {"camera_ms": 40, "source_ms": -1000}
    assert [(e["after"], e["frames"][0][2], e["offsets"]) for e in adds] == [
        (f"14#20390 {newest}#nextLap#", START + 5000 + 9 * 33, first),
        (f"15#20390 {moment}#nextLap#", START + 60 * 33, second),
    ]
    # And from a line back to the video, with the summer hour or without: crossing 15's
    # opens on frame 60, mid-recording, where an hour off either way is another frame.
    win.seek_line(parse_time(f"20390 {moment}") or 0)
    wait_until(showing(win, START + 60 * 33))
    assert win.time_label.text() == moment


def test_the_keys_move_the_video_while_a_number_is_typed(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    win.show()
    win.activateWindow()
    wait_until(win.isActiveWindow)  # keys reach the shortcuts of the active window
    wait_until(showing(win, START + 69 * 33))
    win.number.setFocus()
    QTest.keyClicks(win.number, "15")
    QTest.keyClick(win.number, Qt.Key.Key_Left)
    wait_until(showing(win, START + 68 * 33))
    QTest.keyClick(win.number, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
    wait_until(showing(win, START + 58 * 33))
    QTest.keyClick(win.number, Qt.Key.Key_End)
    wait_until(showing(win, START + 69 * 33))
    assert win.number.text() == "15"
    win.step(-5)
    QTest.keyClicks(win.number, "L")  # a number may hold an L: it is typed
    assert win.number.text() == "15L"
    assert not win.live
    QTest.keyClick(win.number, Qt.Key.Key_Backspace)
    assert win.number.text() == "15"


def test_a_crossing_needs_an_output_a_frame_and_a_number(
    make_window: Callable[[], mw.MainWindow],
    base: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    win.add_crossing()
    assert win.statusBar().currentMessage() == "Choose the output file first"
    choose(monkeypatch, "")
    win.choose_output()
    assert win.output is None
    session.save({**session.DEFAULTS, "input": "results.txt"})
    win.session = session.load()
    choose(monkeypatch, base / "results.txt")
    win.choose_output()
    assert win.output is None
    assert "only read" in win.statusBar().currentMessage()
    choose(monkeypatch, "out.txt")
    win.choose_output()
    assert win.output is not None
    win.add_crossing()
    assert (
        win.statusBar().currentMessage() == "There is no frame to time the crossing on"
    )


def test_a_copy_of_the_output_the_disk_refuses_is_said(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    choose(monkeypatch, recording / "out.txt")
    win.choose_output()
    wait_until(lambda: win.place is not None)
    monkeypatch.setattr(output_list, "_copies", lambda: recording / "out.txt")
    win.number.setText("15")
    win.add_crossing()
    assert win.output is not None
    assert win.output.texts()  # written, whatever the copy
    win._follow_files()  # the poll
    assert "its copy in temp/ cannot be written" in win.statusBar().currentMessage()
    assert win.output.copy_refused is None  # said once


def test_a_copy_refused_is_said_though_the_files_cannot_be_followed(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    choose(monkeypatch, recording / "out.txt")
    win.choose_output()
    assert win.output is not None
    win.output.copy_refused = OSError("temp is read-only")

    def held() -> bool:
        raise OSError("output held")

    monkeypatch.setattr(win.output, "check_outside", held)
    win._follow_files()  # the poll
    assert "its copy in temp/ cannot be written" in win.statusBar().currentMessage()


def test_a_copy_refused_never_hides_a_word_said_once(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    choose(monkeypatch, recording / "out.txt")
    win.choose_output()
    assert win.output is not None
    win.output.copy_refused = OSError("temp is read-only")
    win.output.outside_kept = True  # an outside version kept by the same change
    win._follow_files()  # the poll
    assert win.statusBar().currentMessage() == mw.OUTSIDE
    win._follow_files()  # the next one
    assert "its copy in temp/ cannot be written" in win.statusBar().currentMessage()


def test_a_crossing_without_a_number_or_a_disk_is_refused(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    choose(monkeypatch, recording / "out.txt")
    win.choose_output()
    wait_until(lambda: win.place is not None)
    win.number.setText(" # ")
    win.add_crossing()
    assert win.statusBar().currentMessage() == "Type the rider's number first"

    def full(path: Path, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output_list, "_write_in_one_step", full)
    win.number.setText("15")
    win.add_crossing()
    assert "cannot be written: disk full" in win.statusBar().currentMessage()
    assert win.number.text() == "15"


def test_an_output_that_cannot_be_opened_is_said(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    (base / "a folder").mkdir()
    session.save({**session.DEFAULTS, "output": "a folder"})
    win = make_window()
    assert win.output is None
    assert "cannot be opened" in win.statusBar().currentMessage()


def line(number: int, place: int, action: str = "nextLap") -> str:
    """A chronometer's line for frame ``place`` of the recording."""
    moment = scale_time(to_line_scale(START + place * 33, False))
    return f"{number}#{moment}#{action}#"


@pytest.fixture
def files(recording: Path) -> tuple[Path, Path]:
    results, out = recording / "results.txt", recording / "out.txt"
    results.write_text(
        "".join(f"{line(n, p)}\n" for n, p in ((7, 10), (8, 30), (9, 50)))
    )
    session.save(
        {
            **session.DEFAULTS,
            "cameras": [CAMERA],
            "input": "results.txt",
            "output": "out.txt",
        }
    )
    return results, out


def test_input_lines_reach_the_output_and_both_lists_follow_the_video(
    files: tuple[Path, Path], make_window: Callable[[], mw.MainWindow]
) -> None:
    results, out = files
    win = make_window()
    assert out.read_text().splitlines() == results.read_text().splitlines()
    assert win.input_button.text() == "Input: results.txt"
    rows = win.output_view.lines.rows
    assert [(r.number, r.action, r.note) for r in rows] == [
        ("7", "nextLap", ""),
        ("8", "nextLap", ""),
        ("9", "nextLap", ""),
    ]
    assert rows[0].time == line(7, 10).split("#")[1].split(" ")[1]
    wait_until(showing(win, START + 69 * 33))
    assert win.input_view.lines.near == 2
    win.step(-40)  # frame 29: the second line is nearest
    assert win.output_view.lines.near == 1
    assert win.input_view.lines.near == 1
    with results.open("a") as f:
        f.write(line(10, 60) + "\n")
    win.poll()
    assert [r.number for r in win.output_view.lines.rows] == ["7", "8", "9", "10"]
    assert out.read_text().splitlines()[-1] == line(10, 60)


def test_picking_a_line_moves_the_video_to_its_time(
    files: tuple[Path, Path], make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    win.resize(1200, 800)
    wait_until(showing(win, START + 69 * 33))
    view = win.input_view
    QTest.mouseClick(
        view.viewport(),
        Qt.MouseButton.LeftButton,
        pos=view.visualRect(view.lines.index(1, 0)).center(),
    )
    wait_until(showing(win, START + 30 * 33))
    assert not win.live
    assert view.chosen() == 1


def test_a_changed_input_line_waits_for_copy_to_output(
    files: tuple[Path, Path], make_window: Callable[[], mw.MainWindow]
) -> None:
    results, out = files
    win = make_window()
    win.copy_input()
    assert (
        win.statusBar().currentMessage() == "Choose a changed line of the input first"
    )
    changed = line(8, 31)
    results.write_text("".join(f"{t}\n" for t in (line(7, 10), changed, line(9, 50))))
    win.poll()
    assert out.read_text().splitlines()[1] == line(8, 30)
    row = win.input_view.lines.rows[1]
    assert row.warn
    assert row.note == f"changed; taken as {line(8, 30)}"
    win.input_view.selectRow(0)
    win.copy_input()
    assert win.statusBar().currentMessage() == "That line is as it was taken"
    win.input_view.selectRow(1)
    win.copy_input()
    assert out.read_text().splitlines()[1] == changed
    assert not win.input_view.lines.rows[1].warn
    assert win.input_view.chosen() == 1
    assert journal(out)[-1]["op"] == "copy"


def test_a_copy_the_disk_refuses_is_said(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results, _ = files
    win = make_window()
    results.write_text(
        "".join(f"{t}\n" for t in (line(7, 11), line(8, 30), line(9, 50)))
    )
    win.poll()
    win.input_view.selectRow(0)

    def full(path: Path, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output_list, "_write_in_one_step", full)
    win.copy_input()
    assert "cannot be written: disk full" in win.statusBar().currentMessage()


def test_an_output_whose_journal_refuses_is_opened_and_said(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, out = files
    out.write_text(line(5, 5) + "\n")

    def full(path: Path, data: bytes) -> None:
        raise OSError("read only")

    monkeypatch.setattr(output_list, "_append", full)
    said: list[str] = []
    monkeypatch.setattr(mw.MainWindow, "_say", lambda self, text: said.append(text))
    win = make_window()
    assert win.output is not None
    assert win.follow is not None  # the input is followed into it
    assert said[0] == "Opened; the journal cannot take it: read only"


def test_an_output_held_when_the_window_starts_is_opened_at_a_later_poll(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = mw.OutputList
    held = [PermissionError("held by the protocol generator")]

    def opening(path: Path) -> output_list.OutputList:
        if held:
            raise held.pop()
        return real(path)

    monkeypatch.setattr(mw, "OutputList", opening)
    said: list[str] = []
    monkeypatch.setattr(mw.MainWindow, "_say", lambda self, text: said.append(text))
    win = make_window()
    assert "cannot be opened" in said[0]
    win.poll()
    assert win.output is not None
    assert win.follow is not None
    assert len(win.output.texts()) == 3  # the input followed into it


def test_an_outside_change_found_by_a_new_input_line_is_said_too(
    files: tuple[Path, Path], make_window: Callable[[], mw.MainWindow]
) -> None:
    results, out = files
    win = make_window()
    out.write_text("edited by hand\n")
    with results.open("a") as f:
        f.write(line(10, 60) + "\n")  # taken in the same poll, before the check
    win.poll()
    assert "changed outside PhotoFinish" in win.statusBar().currentMessage()
    assert len(list(out.parent.glob("out.txt.outside-*"))) == 1


def test_files_that_cannot_be_followed_are_said(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results, out = files
    win = make_window()
    out.write_text("edited by hand\n")
    win.poll()
    assert "changed outside PhotoFinish" in win.statusBar().currentMessage()
    assert out.read_text().splitlines() == results.read_text().splitlines()
    with results.open("a") as f:
        f.write(line(10, 60) + "\n")

    def full(path: Path, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output_list, "_write_in_one_step", full)
    win.poll()
    assert "cannot be followed: disk full" in win.statusBar().currentMessage()
    monkeypatch.undo()
    monkeypatch.setattr(output_list, "_append", full)
    out.write_text("edited again\n")
    win.poll()
    said = win.statusBar().currentMessage()
    assert said == "Written; the journal cannot take it: disk full"
    assert win.output is not None  # written back all the same
    assert out.read_text().splitlines() == win.output.texts()


def test_the_input_is_chosen_and_never_the_output(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results, out = files
    win = make_window()
    for answer in ("", str(out)):
        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *args, a=answer: (a, "")
        )
        win.choose_input()
        assert session.load()["input"] == "results.txt"
    assert win.statusBar().currentMessage() == "The input cannot be the output file"
    other = results.with_name("other.txt")
    other.write_text(line(20, 5) + "\n")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(other), ""))
    win.choose_input()
    assert session.load()["input"] == "other.txt"
    assert [r.number for r in win.input_view.lines.rows] == ["20"]


def answer(monkeypatch: pytest.MonkeyPatch, text: str, ok: bool = True) -> None:
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kw: (text, ok))


def test_the_four_corrections_and_nothing_else(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """US4's independent test: a time from a frame, a number, one added, one removed."""
    results, out = files
    written = results.read_bytes()
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.output_view.selectRow(1)  # 8, taken at frame 30
    win.step(-36)  # frame 33
    win.time_from_frame()
    assert out.read_text().splitlines()[1] == line(8, 33)
    assert win.output_view.chosen() == 1
    win.output_view.selectRow(0)
    answer(monkeypatch, "17")
    win.change_number()
    assert out.read_text().splitlines()[0] == line(17, 10)
    win.number.setText("21")
    win.add_crossing()
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes
    )
    win.output_view.selectRow(3)  # 9, frame 50
    win.remove_line()
    assert win.output_view.chosen() is None
    assert out.read_text().splitlines() == [line(17, 10), line(8, 33), line(21, 33)]
    entries = journal(out)[3:]  # after the three lines taken
    assert [e["op"] for e in entries] == ["time", "number", "add", "remove"]
    assert entries[0]["before"] == line(8, 30)
    assert entries[0]["camera"] == "cam1"
    assert results.read_bytes() == written
    win.poll()  # the input does not bring the removed line back
    assert len(out.read_text().splitlines()) == 3


def test_a_typed_time_must_be_a_time(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, out = files
    win = make_window()
    win.output_view.selectRow(2)
    answer(monkeypatch, "11:35:29")
    win.type_time()
    assert "is not a time like" in win.statusBar().currentMessage()
    answer(monkeypatch, "", ok=False)
    win.type_time()
    typed = line(9, 50).split("#")[1][:-3] + "999"
    answer(monkeypatch, f" {typed} ")
    win.type_time()
    assert out.read_text().splitlines()[2] == f"9#{typed}#nextLap#"
    assert journal(out)[-1]["method"] == "typed"


def test_corrections_need_a_line_a_frame_a_number_and_a_disk(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, out = files
    win = make_window()
    before = out.read_text()
    for correct in (
        win.time_from_frame,
        win.type_time,
        win.change_number,
        win.remove_line,
    ):
        correct()
        assert win.statusBar().currentMessage() == "Choose a line of the output first"
    win.output_view.selectRow(0)
    answer(monkeypatch, " # ")
    win.change_number()
    assert win.statusBar().currentMessage() == "A crossing needs a number"
    answer(monkeypatch, "18", ok=False)
    win.change_number()
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No
    )
    win.remove_line()

    def full(path: Path, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output_list, "_write_in_one_step", full)
    answer(monkeypatch, "18")
    win.change_number()
    assert "cannot be written: disk full" in win.statusBar().currentMessage()
    assert out.read_text() == before
    win.camera_list.setCurrentRow(-1)
    win.output_view.selectRow(0)
    win.time_from_frame()
    assert win.statusBar().currentMessage() == "There is no frame to take the time from"


BAR = 1_761_716_129_455  # at 60 fps, the bar crosses the centre between frames 2 and 3


@pytest.fixture
def bar(base: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The test camera's bar at 60 fps, 1280 wide, and an output to time on."""
    camera = {**CAMERA, "settings": {"fps": 60, "scene": "bar"}}
    session.save({**session.DEFAULTS, "cameras": [camera], "output": "out.txt"})
    writer = SegmentWriter(base / "video" / "cam1", fps=60)
    for k in range(6):
        ms = BAR + round(k * 1000 / 60)
        writer.write(render(ms, 1280, 720, "bar"), ms)
    writer.close()
    beating(base)
    return base / "out.txt"


def edge(place: int) -> tuple[float, float]:
    """Where the bar's leading edge is on frame ``place``, as the camera drew it."""
    ms = BAR + round(place * 1000 / 60)
    return (ms * 1280 // 1000 % 1280 / 1280, 0.5)


def test_the_caliper_reads_the_bar_crossing_within_a_millisecond(
    bar: Path, make_window: Callable[[], mw.MainWindow], monkeypatch: pytest.MonkeyPatch
) -> None:
    """US5's independent test and SC-004: the bar crosses at .500 of each second."""
    win = make_window()
    wait_until(lambda: win.place == 5)
    offered: list[str] = []

    def accept(*args: Any, text: str = "", **kw: Any) -> tuple[str, bool]:
        offered.append(text)
        return text, True

    monkeypatch.setattr(QInputDialog, "getText", accept)
    win.number.setText("15")
    win.step(-3)  # frame 2: the edge before the centre line
    win.picture_clicked(edge(2))
    assert "other side of the line" in win.statusBar().currentMessage()
    assert win.view.marks == [edge(2)]
    win.step(1)
    assert win.view.marks == []
    win.picture_clicked(edge(3))
    true = to_line_scale(BAR - 455 + 500, False)
    (time_text,) = offered
    read = parse_time(time_text)
    assert read is not None
    assert abs(read - true) <= 1
    assert bar.read_text() == f"15#{time_text}#nextLap#\n"
    entry = journal(bar)[-1]
    assert entry["method"] == "interpolated"
    assert entry["frames"][0][2] == BAR + round(2 * 1000 / 60)
    assert entry["frames"][1][2] == BAR + round(3 * 1000 / 60)
    assert 0 < entry["fraction"] < 1
    assert win.number.text() == ""
    assert win.output_view.lines.rows[0].note == "between two frames"


def test_the_caliper_does_not_extrapolate_and_needs_somewhere_to_put_the_time(
    bar: Path, make_window: Callable[[], mw.MainWindow], monkeypatch: pytest.MonkeyPatch
) -> None:
    win = make_window()
    wait_until(lambda: win.place == 5)
    win.picture_clicked(edge(5))
    win.step(-1)
    win.picture_clicked(edge(4))
    assert "does not extrapolate" in win.statusBar().currentMessage()
    win.step(-2)
    win.picture_clicked(edge(2))  # with frame 4's point: the line lies between
    assert "type a number" in win.statusBar().currentMessage()
    win.number.setText("16")
    answer(monkeypatch, "", ok=False)
    win.picture_clicked(edge(2))
    assert win.caliper == []
    assert bar.read_text() == ""


def test_an_adjusted_caliper_time_is_typed_and_sets_the_chosen_line(
    bar: Path, make_window: Callable[[], mw.MainWindow], monkeypatch: pytest.MonkeyPatch
) -> None:
    win = make_window()
    wait_until(lambda: win.place == 5)
    win.number.setText("15")
    win.add_crossing()
    win.output_view.selectRow(0)
    win.step(-3)
    win.picture_clicked(edge(2))
    win.step(1)
    answer(monkeypatch, "11:35")
    win.picture_clicked(edge(3))
    assert "is not a time like" in win.statusBar().currentMessage()
    win.picture_clicked(edge(3))
    win.step(-1)
    answer(monkeypatch, "20389 11:35:29.500")
    win.picture_clicked(edge(2))
    assert bar.read_text() == "15#20389 11:35:29.500#nextLap#\n"
    assert journal(bar)[-1]["method"] == "typed"
    assert journal(bar)[-1]["frames"] is not None


def test_the_finish_line_is_drawn_with_two_clicks(
    bar: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    wait_until(lambda: win.place == 5)
    assert not win.this_camera_only.isEnabled()  # out of the edit mode
    win.edit_line.setChecked(True)
    assert win.edit_line.isChecked() and win.this_camera_only.isEnabled()
    win.picture_clicked((0.4, 0.1))
    assert win.view.marks == [(0.4, 0.1)]
    win.picture_clicked((0.6, 0.9))
    saved = session.load()
    assert saved["finish_line"] == [[0.4, 0.1], [0.6, 0.9]]  # the common line
    assert saved["cameras"][0]["own_line"] is False
    assert win.view.line == ((0.4, 0.1), (0.6, 0.9))
    said = "The finish line is drawn for every camera that follows it"
    assert win.statusBar().currentMessage() == said
    assert win.drawing == []  # the edit mode stays on for the next
    win.edit_line.setChecked(False)
    assert win.drawing is None and not win.this_camera_only.isEnabled()


def test_a_line_or_zone_without_extent_is_not_kept(
    bar: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    wait_until(lambda: win.place == 5)
    win.edit_line.setChecked(True)
    win.picture_clicked((0.4, 0.1))
    win.picture_clicked((0.4, 0.1))  # a double click
    assert "apart from the first" in win.statusBar().currentMessage()
    assert "finish_line" not in session.load()
    win.picture_clicked((0.6, 0.9))
    assert session.load()["finish_line"] == [[0.4, 0.1], [0.6, 0.9]]
    win.draw_zone()
    win.picture_clicked((0.3, 0.2))
    win.picture_clicked((0.3, 0.8))  # no width
    assert "zone" not in session.load()["cameras"][0]
    win.picture_clicked((0.7, 0.8))
    assert session.load()["cameras"][0]["zone"] == [[0.3, 0.2], [0.7, 0.8]]


def test_a_finish_line_needs_a_camera(win: mw.MainWindow) -> None:
    win.edit_line.setChecked(True)
    assert win.statusBar().currentMessage() == "Add a camera first"
    assert not win.edit_line.isChecked()
    win.picture_clicked((0.5, 0.5))
    assert win.caliper == []
    win._show_marks()
    assert win.view.line is None


def test_a_moment_picked_between_two_frames_is_a_hand_time(
    bar: Path, make_window: Callable[[], mw.MainWindow], monkeypatch: pytest.MonkeyPatch
) -> None:
    """US5's second scenario: the timeline zoomed until a frame interval is wide."""
    win = make_window()
    win.resize(1200, 700)
    wait_until(lambda: win.place == 5)
    third = BAR + round(2 * 1000 / 60)
    win.timeline.zoom(0.0001, win.timeline.x_at(third))
    x = round(win.timeline.x_at(third + 8))
    QTest.mouseClick(win.timeline, Qt.MouseButton.LeftButton, pos=QPoint(x, 20))
    assert "type a number" in win.statusBar().currentMessage()
    win.number.setText("15")
    accepted: list[str] = []

    def accept(*args: Any, text: str = "", **kw: Any) -> tuple[str, bool]:
        accepted.append(text)
        return text, True

    monkeypatch.setattr(QInputDialog, "getText", accept)
    QTest.mouseClick(win.timeline, Qt.MouseButton.LeftButton, pos=QPoint(x, 20))
    picked = win.timeline.ms_at(x)
    assert accepted == [scale_time(to_line_scale(picked, False))]
    assert bar.read_text() == f"15#{accepted[0]}#nextLap#\n"
    entry = journal(bar)[-1]
    assert entry["method"] == "hand"
    assert [f[2] for f in entry["frames"]] == [third, BAR + round(3 * 1000 / 60)]
    assert win.output_view.lines.rows[0].note == "picked by hand"
    exact = BAR + round(3 * 1000 / 60)
    win.number.setText("16")
    win.pick_between(exact)  # on a frame: between it and the one before
    assert [f[2] for f in journal(bar)[-1]["frames"]] == [third, exact]


FLASH = 1_761_716_130_000  # the test camera flashes for 100 ms every 5 s
SKEW = 1234  # the second camera's clock runs this much ahead


def bright(view: Any) -> bool:
    """The picture is the flash: white in the middle."""
    image = view.image.convertToFormat(QImage.Format.Format_RGB888)
    return QImage.pixelColor(image, image.width() // 2, image.height() // 2).red() > 200


@pytest.fixture
def two(base: Path) -> None:
    """Side at 30 fps and Front at 25 fps, its clock ahead: both film one flash."""
    cameras = [
        {"id": "cam1", "name": "Side", "connection": "test", "settings": {"fps": 30}},
        {"id": "cam2", "name": "Front", "connection": "test", "settings": {"fps": 25}},
    ]
    session.save({**session.DEFAULTS, "cameras": cameras, "output": "out.txt"})
    for camera_id, step, skew in (("cam1", 33, 0), ("cam2", 40, SKEW)):
        writer = SegmentWriter(base / "video" / camera_id, fps=1000 / step)
        for k in range(26):
            true = FLASH - 500 + k * step
            writer.write(render(true, 640, 360, "flash"), true + skew)
        writer.close()
        beating(base, camera_id)


def test_two_cameras_show_one_moment_once_aligned_on_a_flash(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    """US6's independent test: the flash shows on both within one frame interval."""
    win = make_window()
    side, front = win.cameras["cam1"], win.cameras["cam2"]
    wait_until(lambda: side.shown == 25 and front.shown is not None)
    win.seek_ms(FLASH + 28)  # Side's flash frame: its frames are at -5 and +28
    wait_until(lambda: bright(side.view))
    assert not bright(front.view)  # not aligned yet: its flash is 1234 ms later
    win.mark_event()
    assert "now show it on the other cameras" in win.statusBar().currentMessage()
    win.picture_clicked((0.5, 0.5), "cam2")  # choosing Front by its picture
    assert win.current == "cam2"
    win.seek_ms(FLASH + SKEW + 20)  # Front's flash frame, on its own clock
    wait_until(lambda: bright(front.view))
    win.mark_event()
    offset = session.load()["cameras"][1]["offset_ms"]
    assert offset == FLASH + 28 - (FLASH + 20 + SKEW)  # -SKEW within a frame
    said = win.statusBar().currentMessage()
    assert said == f"Front is aligned on the event: {offset:+d} ms"
    assert win.shared_event is None  # both aligned: the next mark is a new event
    win.camera_list.setCurrentRow(0)
    win.step(-3)
    wait_until(lambda: not bright(side.view) and not bright(front.view))
    win.seek_ms(FLASH + 28)
    wait_until(lambda: bright(side.view) and bright(front.view))
    assert front.shown is not None
    assert abs(front.index.frame(front.shown).ms + offset - (FLASH + 28)) < 40


def test_a_camera_aligned_on_an_event_has_its_riders_marked_on_its_new_offset(
    two: None,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Its recording moved on the timeline at once; its rider marks stayed on the
    # offset before till the next poll.
    win = make_window()
    side, front = win.cameras["cam1"], win.cameras["cam2"]
    wait_until(lambda: side.shown == 25 and front.shown is not None)
    win.seek_ms(FLASH + 28)
    wait_until(lambda: bright(side.view))
    win.mark_event()
    win.picture_clicked((0.5, 0.5), "cam2")
    win.seek_ms(FLASH + SKEW + 20)
    wait_until(lambda: bright(front.view))
    monkeypatch.setattr(win.analysis_box, "isChecked", lambda: True)
    front.activity.stretches = [(FLASH + SKEW, FLASH + SKEW + 100)]  # its clock
    win.mark_event()
    offset = session.load()["cameras"][1]["offset_ms"]
    assert win.timeline.stretches == [
        (FLASH + SKEW + offset, FLASH + SKEW + 100 + offset)
    ]


def test_a_crossing_timed_on_the_second_camera_names_it(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    win = make_window()
    wait_until(lambda: win.place is not None)
    win.mark_event()  # marking again on the same camera moves the event
    win.mark_event()
    win.camera_list.setCurrentRow(1)
    settled(win)
    assert win.cameras["cam2"].view.chosen
    assert not win.cameras["cam1"].view.chosen
    win.number.setText("15")
    win.add_crossing()
    assert journal(base / "out.txt")[-1]["camera"] == "cam2"


def test_an_event_left_unaligned_is_forgotten_after_a_while(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    win = make_window()
    wait_until(lambda: win.place is not None)
    win.mark_event()
    assert win.shared_event is not None
    win.shared_event.since -= mw.shared_event.EVENT_S + 1  # an hour later
    win.camera_list.setCurrentRow(1)
    settled(win)
    win.mark_event()
    assert win.statusBar().currentMessage().startswith("Event marked on")
    assert "offset_ms" not in session.load()["cameras"][1]


def test_nothing_is_aligned_on_a_frame_still_on_its_way(
    files: tuple[Path, Path], make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    win.poll()
    win.input_view.selectRow(0)
    win.view.show_waiting()  # stepped: the picture is the frame before
    win.align_source()
    assert "still on its way" in win.statusBar().currentMessage()
    assert session.load()["source_offset_ms"] == 0  # nothing aligned
    win.mark_event()
    assert win.shared_event is None


def test_a_file_camera_without_its_path_does_not_stop_the_window(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    camera = {"id": "cam9", "name": "Card", "connection": "file", "record": False}
    session.save({**session.DEFAULTS, "cameras": [camera]})  # edited by hand
    win = make_window()
    assert list(win.cameras) == ["cam9"]


def test_a_recorder_that_cannot_be_started_is_said_in_the_camera_list(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.recorder import launcher

    def refused(camera_id: str) -> None:
        raise OSError("the program was moved")

    session.save({**session.DEFAULTS, "cameras": [CAMERA]})
    monkeypatch.setattr(launcher, "spawn", refused)
    win = make_window()
    win.poll()  # goes on: the input would still be taken
    text = win.camera_list.item(0).text()
    assert text.endswith("the recorder cannot be started: the program was moved")


def test_an_event_needs_a_frame(win: mw.MainWindow) -> None:
    win.mark_event()
    assert win.statusBar().currentMessage() == "Show the event on a camera first"


def test_a_cameras_own_file_is_shown_beside_the_live_ones_once_aligned(
    base: Path, make_window: Callable[[], mw.MainWindow], spawned: list[str]
) -> None:
    """US8's fourth scenario: a recording from a camera's card, after the race."""
    card = base / "DCIM0001.mkv"
    with av.open(str(card), "w") as container:
        container.metadata["creation_time"] = "2020-01-01T00:00:00Z"
        stream = container.add_stream("mpeg4", rate=25)
        stream.width, stream.height, stream.pix_fmt = 640, 360, "yuv420p"
        for k in range(26):
            picture = render(FLASH - 500 + k * 40, 640, 360, "flash")
            frame = av.VideoFrame.from_ndarray(picture)
            frame.pts = k
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    written = card.read_bytes()
    cameras = [
        {"id": "cam1", "name": "Side", "connection": "test", "settings": {"fps": 30}},
        {
            "id": "cam2",
            "name": "Card",
            "connection": "file",
            "settings": {"path": "DCIM0001.mkv"},
            "record": False,
        },
    ]
    session.save({**session.DEFAULTS, "cameras": cameras})
    writer = SegmentWriter(base / "video" / "cam1", fps=30)
    for k in range(26):
        true = FLASH - 500 + k * 33
        writer.write(render(true, 640, 360, "flash"), true)
    writer.close()
    beating(base, "cam1")
    win = make_window()
    side, own = win.cameras["cam1"], win.cameras["cam2"]
    assert spawned == []  # the file is not recorded
    assert own.item.text() == "Card: not recording"
    wait_until(lambda: side.shown is not None)
    win.seek_ms(FLASH + 28)
    wait_until(lambda: bright(side.view))
    win.mark_event()
    win.camera_list.setCurrentRow(1)
    created = 1_577_836_800_000  # its creation time: frames start there
    win.seek_ms(created + 520)  # its flash frame: k = 13
    wait_until(lambda: bright(own.view))
    win.mark_event()
    win.camera_list.setCurrentRow(0)
    win.seek_ms(FLASH - 400)
    wait_until(lambda: not bright(side.view) and not bright(own.view))
    win.seek_ms(FLASH + 28)
    wait_until(lambda: bright(side.view) and bright(own.view))
    assert card.read_bytes() == written


AHEAD = 2500  # the chronometer's clock runs this much ahead of the video's


def test_the_video_is_aligned_with_the_timing_source_on_one_passing(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    """US7's independent test: one input line and its frame align the rest."""
    results, out = recording / "results.txt", recording / "out.txt"
    passings = [(7, 10), (8, 30), (9, 50)]
    results.write_text(
        "".join(
            f"{n}#{scale_time(to_line_scale(START + p * 33 + AHEAD, False))}#nextLap#\n"
            for n, p in passings
        )
    )
    session.save(
        {
            **session.DEFAULTS,
            "cameras": [CAMERA],
            "input": "results.txt",
            "output": "out.txt",
        }
    )
    win = make_window()
    win.align_source()
    assert (
        win.statusBar().currentMessage() == "Choose the input line of the passing first"
    )
    win.input_view.selectRow(0)
    win.seek_line(win.input_view.lines.rows[0].ms or 0)
    wait_until(showing(win, START + 69 * 33))  # 2.5 s off: the newest frame is nearest
    win.seek_ms(START + 10 * 33)  # the referee finds the passing by eye
    win.align_source()
    assert session.load()["source_offset_ms"] == AHEAD
    assert win.source_label.text() == f"source {AHEAD:+d} ms"
    win.seek_line(
        win.input_view.lines.rows[2].ms or 0
    )  # the third line opens on its rider
    wait_until(showing(win, START + 50 * 33))
    win.number.setText("21")
    win.add_crossing()
    added = out.read_text().splitlines()[-1]
    assert (
        added
        == f"21#{scale_time(to_line_scale(START + 50 * 33 + AHEAD, False))}#nextLap#"
    )
    assert journal(out)[-1]["offsets"] == {"camera_ms": 0, "source_ms": AHEAD}


def test_aligning_needs_a_frame_and_a_line_with_a_time(
    files: tuple[Path, Path], make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    results, _ = files
    win = make_window()
    win.camera_list.setCurrentRow(-1)
    win.align_source()
    assert win.statusBar().currentMessage() == "Show the frame of the passing first"
    win.camera_list.setCurrentRow(0)
    with results.open("a") as f:
        f.write("11##\n")
    win.poll()
    win.input_view.selectRow(3)
    win.align_source()
    assert win.statusBar().currentMessage() == "That line has no time to align on"


def test_finding_riders_is_set_up_beside_the_video(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """002's settings: off by default, a model or motion only, a zone drawn."""
    win = make_window()
    view = win.cameras["cam1"].view
    wait_until(lambda: win.place is not None)
    assert not win.analysis_box.isChecked()
    assert view.zone is None
    assert not win.crossings_box.isEnabled()  # with finding riders only
    win.analysis_box.setChecked(True)
    assert win.crossings_box.isEnabled()
    assert session.load()["analysis"] == {"on": True, "model": "", "crossings": False}
    assert view.zone == ((0.35, 0.0), (0.65, 1.0))
    assert win.model_box.currentText() == "Motion only"
    own_file = win.model_box.findData(mw._OWN_FILE)
    model = "my_yolox.onnx"
    preset = str(recording / models.MODELS[0].file)  # its name, a file of one's own
    for chosen in ("", preset, str(recording / model)):
        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *a, c=chosen: (c, "")
        )
        win._model_chosen(own_file)
        own_file = win.model_box.findData(mw._OWN_FILE)
        assert win._job is None  # nothing is downloaded over it
        assert session.load()["analysis"]["model"] in ("", chosen, model)
    # From the program's folder, as every file chosen: a copied folder has its own.
    assert session.load()["analysis"]["model"] == model
    assert win.model_box.currentText() == "Model: my_yolox.onnx"
    win._model_chosen(win.model_box.findData(""))
    assert win.model_box.currentText() == "Motion only"
    assert win.model_box.findData(model) == -1  # a file no longer chosen: gone
    win.draw_zone()
    assert "corner of the zone" in win.statusBar().currentMessage()
    win.picture_clicked((0.6, 0.9))
    win.picture_clicked((0.4, 0.1))
    assert session.load()["cameras"][0]["zone"] == [[0.6, 0.9], [0.4, 0.1]]
    assert view.zone == ((0.4, 0.1), (0.6, 0.9))
    assert win.statusBar().currentMessage() == "The zone is drawn"
    view.grab()


def test_a_preset_missing_on_disk_is_downloaded_before_the_analysers_start(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An event folder copied without models/: the preset it uses comes back by
    itself, and the analysers wait for it instead of failing on it."""
    saved = session.load()
    saved["analysis"] = {"on": True, "model": models.MODELS[2].file}
    session.save(saved)
    fetched: list[str] = []
    gate = threading.Event()

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        gate.wait(5)
        fetched.append(model.key)
        return Path(model.file)

    monkeypatch.setattr(mw.models, "NUMBER_MODELS", ())  # the detector alone
    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: model.key in fetched)
    win = make_window()
    win.poll()
    assert downloading(win) is models.MODELS[2]
    assert analyzers == []  # no analyser fails on a model not there yet
    gate.set()
    wait_until(lambda: downloading(win) is None)
    assert fetched == ["yolox_s"]
    assert [a.camera_id for a in analyzers] == ["cam1"]


def conftest_offline(model: models.Model, *args: Any, **kwargs: Any) -> Path:
    raise models.FetchError(f"{model.title} cannot be downloaded: no network")


def gated_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[threading.Event, list[str]]:
    """Downloads that wait for the gate; the detector alone, no number reader."""
    fetched: list[str] = []
    gate = threading.Event()

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        gate.wait(5)
        fetched.append(model.key)
        return Path(model.file)

    monkeypatch.setattr(mw.models, "NUMBER_MODELS", ())
    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: model.key in fetched)
    return gate, fetched


def test_numbers_and_crossings_turned_off_while_the_model_comes_stay_off(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nano = models.MODELS[0]
    saved = session.load()
    saved["analysis"] = {"on": True, "model": nano.file, "crossings": True}
    session.save(saved)
    gate, _ = gated_fetch(monkeypatch)
    win = make_window()
    assert downloading(win) is nano  # the model in use, missing on this disk
    win.crossings_box.setChecked(False)  # then turned off on purpose
    gate.set()
    wait_until(lambda: downloading(win) is None)
    assert not win.crossings_box.isChecked()
    assert analysis.settings(session.load()) == {
        **saved["analysis"],
        "crossings": False,
    }


def test_a_detector_chosen_to_download_turns_numbers_and_crossings_on_as_it_comes(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nano = models.MODELS[0]
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "", "crossings": False}
    session.save(saved)
    gate, _ = gated_fetch(monkeypatch)
    win = make_window()
    win.poll()
    started = len(analyzers)
    win._model_chosen(win.model_box.findData(nano.file))
    assert not win.crossings_box.isChecked()  # motion alone still, until it comes
    assert len(analyzers) == started  # none started again for nothing
    gate.set()
    wait_until(lambda: analysis.settings(session.load())["model"] == nano.file)
    assert win.crossings_box.isChecked()
    assert len(analyzers) == started + 1  # once, on the detector come


def test_numbers_and_crossings_turned_while_a_chosen_detector_comes_stay_so(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nano = models.MODELS[0]
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "", "crossings": False}
    session.save(saved)
    gate, _ = gated_fetch(monkeypatch)
    win = make_window()
    win._model_chosen(win.model_box.findData(nano.file))
    win.crossings_box.setChecked(True)
    win.crossings_box.setChecked(False)  # off on purpose, as it comes
    gate.set()
    wait_until(lambda: analysis.settings(session.load())["model"] == nano.file)
    assert not win.crossings_box.isChecked()
    assert analysis.settings(session.load())["crossings"] is False


def test_the_detector_in_use_chosen_again_turns_numbers_and_crossings_on(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nano = models.MODELS[0]
    saved = session.load()
    saved["analysis"] = {"on": True, "model": nano.file, "crossings": False}
    session.save(saved)
    monkeypatch.setattr(mw.models, "ready", lambda model: True)
    win = make_window()
    assert not win.crossings_box.isChecked()
    win._model_chosen(win.model_box.findData(nano.file))  # as a detector chosen does
    assert win.crossings_box.isChecked()
    assert analysis.settings(session.load())["crossings"] is True


def test_a_detector_chosen_again_while_it_comes_turns_numbers_and_crossings_on(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nano = models.MODELS[0]
    saved = session.load()
    saved["analysis"] = {"on": True, "model": nano.file, "crossings": True}
    session.save(saved)
    gate, _ = gated_fetch(monkeypatch)
    win = make_window()
    assert downloading(win) is nano  # the model in use, missing: fetched at start
    win.crossings_box.setChecked(False)
    win._model_chosen(win.model_box.findData(nano.file))  # chosen again, as it comes
    gate.set()
    wait_until(lambda: downloading(win) is None)
    assert win.crossings_box.isChecked()


def test_choosing_the_model_in_use_again_restarts_nothing(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nano = models.MODELS[0]
    saved = session.load()
    saved["analysis"] = {"on": True, "model": nano.file}
    session.save(saved)
    monkeypatch.setattr(mw.models, "ready", lambda model: True)
    win = make_window()
    assert [a.camera_id for a in analyzers] == ["cam1"]
    win._model_chosen(win.model_box.findData(nano.file))
    assert len(analyzers) == 1
    assert analyzers[0].running


def test_choosing_another_model_stops_a_download_and_nothing_waits_for_it(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A download trickling in on a venue's mobile link: the referee goes back to
    motion only, and the download stops without a word."""
    stopped = threading.Event()

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        while not cancelled():
            time.sleep(0.01)
        stopped.set()
        raise models.FetchError(f"{model.title}: download stopped")

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: False)
    win._model_chosen(win.model_box.findData(models.MODELS[2].file))
    assert win.model_box.isEnabled()  # another choice stays open
    win._model_chosen(win.model_box.findData(""))
    assert stopped.wait(5)
    QApplication.processEvents()
    assert downloading(win) is None
    assert "stopped" not in win.statusBar().currentMessage()
    assert analysis.settings(session.load())["model"] == ""
    assert win.model_box.currentText() == "Motion only"


def test_a_download_of_another_model_holds_no_analyser_back(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
    clock: list[float],
) -> None:
    saved = session.load()
    saved["analysis"] = {"on": True, "model": ""}
    session.save(saved)
    gate = threading.Event()

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        gate.wait(5)
        raise models.FetchError(f"{model.title} cannot be downloaded: offline")

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: False)
    win = make_window()
    assert len(analyzers) == 1
    win._model_chosen(win.model_box.findData(models.MODELS[2].file))
    analyzers[0].running = False  # the analyser of the model in use ends
    clock[0] += 60
    win.poll()
    assert len(analyzers) == 2  # started again: not the model downloading
    gate.set()
    wait_until(lambda: downloading(win) is None)


def test_a_model_chosen_again_is_not_taken_for_the_download_stopped_before(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tiny chosen, stopped, chosen again: the first download, ending late, is not
    taken for the second, and the second's model is the one kept."""
    tiny = models.MODELS[1]
    calls: list[str] = []
    second_started, second_may_end = threading.Event(), threading.Event()

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        calls.append(model.key)
        if len(calls) == 1:
            while not cancelled():
                time.sleep(0.01)
            second_started.wait(5)  # it ends once the same model is asked again
            raise models.FetchError(f"{model.title}: download stopped")
        second_started.set()
        second_may_end.wait(5)
        return Path(model.file)

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: False)
    win._model_chosen(win.model_box.findData(tiny.file))
    win._model_chosen(win.model_box.findData(""))
    win._model_chosen(win.model_box.findData(tiny.file))
    assert second_started.wait(5)
    for _ in range(30):  # the first's "stopped" arrives meanwhile
        QApplication.processEvents()
        time.sleep(0.01)
    assert downloading(win) is tiny
    assert "stopped" not in win.statusBar().currentMessage()
    second_may_end.set()
    wait_until(lambda: analysis.settings(session.load())["model"] == tiny.file)


def test_a_file_dialog_closed_without_a_file_leaves_the_download_going(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    yolox_s = models.MODELS[2]
    saved = session.load()
    saved["analysis"] = {"on": True, "model": yolox_s.file}
    session.save(saved)
    may_end = threading.Event()
    stopped: list[bool] = []

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        may_end.wait(5)
        stopped.append(cancelled())
        return Path(model.file)

    monkeypatch.setattr(mw.models, "NUMBER_MODELS", ())  # the detector alone
    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: bool(stopped))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: ("", ""))
    win = make_window()
    win._model_chosen(win.model_box.findData(mw._OWN_FILE))
    assert downloading(win) is yolox_s
    assert win.model_box.currentText() == yolox_s.label
    may_end.set()
    wait_until(lambda: downloading(win) is None)
    assert stopped == [False]
    assert [a.camera_id for a in analyzers] == ["cam1"]


def test_going_back_to_the_model_in_use_redoes_the_list(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    tiny = models.MODELS[1]

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        progress(5_000_000)
        while not cancelled():
            time.sleep(0.01)
        raise models.FetchError(f"{model.title}: download stopped")

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: False)
    win._model_chosen(win.model_box.findData(tiny.file))
    line = win.model_box.findData(tiny.file)
    wait_until(lambda: win.model_box.itemText(line) == "YOLOX-Tiny: 5 of 21 MB")
    win._model_chosen(win.model_box.findData(models.MODELS[2].file))  # another
    assert win.model_box.itemText(win.model_box.findData(tiny.file)) == tiny.label
    assert win.model_box.currentText() == models.MODELS[2].label  # the one coming
    win._model_chosen(win.model_box.findData(""))
    assert win.model_box.itemText(win.model_box.findData(tiny.file)) == tiny.label
    assert win.model_box.currentText() == "Motion only"


def test_no_analyser_starts_while_the_model_in_use_is_missing(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The start's download of YOLOX-S stopped by choosing YOLOX-Tiny, missing too:
    YOLOX-S stays in use until Tiny is there, and no analyser starts on it."""
    saved = session.load()
    saved["analysis"] = {"on": True, "model": models.MODELS[2].file}
    session.save(saved)
    monkeypatch.setattr(mw.models, "NUMBER_MODELS", ())  # the detector alone
    may_end = threading.Event()

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        while not cancelled() and not may_end.is_set():
            time.sleep(0.01)
        if cancelled():
            raise models.FetchError(f"{model.title}: download stopped")
        raise models.FetchError(f"{model.title} cannot be downloaded: offline")

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: False)
    win = make_window()
    win.poll()
    assert win.camera_list.item(0).text().endswith("; riders: the model is downloading")
    win._model_chosen(win.model_box.findData(models.MODELS[1].file))
    win.poll()
    assert analyzers == []
    assert (
        win.camera_list.item(0)
        .text()
        .endswith(  # Tiny comes, not S in use
            "; riders: the model is not here, choose it to download it"
        )
    )
    may_end.set()
    wait_until(lambda: downloading(win) is None)
    win.poll()
    assert analyzers == []
    assert (
        win.camera_list.item(0)
        .text()
        .endswith("; riders: the model is not here, choose it to download it")
    )


def test_a_missing_model_is_fetched_only_once_finding_riders_is_on(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = session.load()
    saved["analysis"] = {"on": False, "model": models.MODELS[2].file}
    session.save(saved)
    fetched: list[str] = []

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        fetched.append(model.key)
        return Path(model.file)

    monkeypatch.setattr(mw.models, "NUMBER_MODELS", ())  # the detector alone
    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: model.key in fetched)
    win = make_window()
    assert fetched == []  # off: no network at an offline race's start
    win.analysis_box.setChecked(True)
    wait_until(lambda: fetched == ["yolox_s"])


def test_the_number_reader_is_fetched_once_numbers_and_crossings_are_on(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """006 FR-002: its two models one after the other, then read with."""
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "m.onnx", "crossings": False}
    session.save(saved)
    fetched: list[str] = []
    failing = [True]

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        if failing[0]:
            failing[0] = False
            raise models.FetchError(f"{model.title} cannot be downloaded: offline")
        fetched.append(model.key)
        return Path(model.file)

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: model.key in fetched)
    win = make_window()
    win.poll()
    assert fetched == []  # numbers off: nothing fetched
    win.crossings_box.setChecked(True)
    said = "crossings are suggested without numbers"
    wait_until(lambda: said in win.statusBar().currentMessage())
    win.crossings_box.setChecked(False)
    started = len(analyzers)
    win.crossings_box.setChecked(True)  # tried again
    wait_until(lambda: fetched == ["ppocr_det_en_v3", "ppocr_rec_en_v3"])
    wait_until(lambda: win.statusBar().currentMessage() == "The number reader is ready")
    win.poll()
    assert len(analyzers) > started  # started again, to read numbers


def test_the_camera_line_says_while_numbers_go_unread_for_want_of_the_reader(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "m.onnx", "crossings": True}
    session.save(saved)
    reader = models.NUMBER_MODELS[0]
    gate, fetched = gated_fetch(monkeypatch)
    monkeypatch.setattr(mw.models, "NUMBER_MODELS", (reader,))
    win = make_window()
    win.poll()
    assert (
        win.camera_list.item(0).text().endswith("; numbers: the reader is downloading")
    )
    gate.set()
    wait_until(lambda: win._numbers_job is None)
    win.poll()
    assert "numbers" not in win.camera_list.item(0).text()  # read from here on
    fetched.clear()  # gone again, and it cannot come
    monkeypatch.setattr(mw.models, "fetch", conftest_offline)
    win._ensure_numbers()
    wait_until(lambda: win._numbers_job is None)
    win.poll()
    said = "; numbers: the reader is not here, choose the model again to download it"
    assert win.camera_list.item(0).text().endswith(said)
    tried: list[str] = []
    monkeypatch.setattr(
        mw.models, "fetch", lambda model, *a, **k: tried.append(model.key)
    )
    started = len(analyzers)
    win._model_chosen(win.model_box.findData("m.onnx"))  # as the line says
    wait_until(lambda: tried == [reader.key])
    assert len(analyzers) == started  # nothing started again for it


def test_the_number_reader_s_download_is_said_once_for_both_its_models(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "m.onnx", "crossings": True}
    session.save(saved)
    fetched: list[str] = []

    def fetch(model: models.Model, *args: Any, **kwargs: Any) -> Path:
        fetched.append(model.key)
        return Path(model.file)

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: model.key in fetched)
    said: list[str] = []
    monkeypatch.setattr(mw.MainWindow, "_say", lambda self, text: said.append(text))
    win = make_window()
    wait_until(lambda: len(fetched) == 2 and win._numbers_job is None)
    started = [text for text in said if text.startswith("Downloading the number")]
    assert len(started) == 1
    assert said[-1] == "The number reader is ready"


def test_the_camera_line_says_why_the_reader_there_reads_no_numbers(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "m.onnx", "crossings": True}
    session.save(saved)
    monkeypatch.setattr(mw.models, "ready", lambda model: True)
    said = "the number reader cannot be loaded: bad"
    progress = {"state": "waiting", "numbers": said}
    (recording / "video" / "cam1" / "analyzer.json").write_text(json.dumps(progress))
    win = make_window()
    win.poll()
    assert win.camera_list.item(0).text().endswith(f"; numbers: {said}")


def test_no_number_reader_is_fetched_without_a_detector_to_read_for(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "", "crossings": True}
    session.save(saved)
    fetched: list[str] = []
    monkeypatch.setattr(
        mw.models, "fetch", lambda model, *a, **k: fetched.append(model.key)
    )
    monkeypatch.setattr(mw.models, "ready", lambda model: False)
    win = make_window()
    win.crossings_box.setChecked(False)
    win.crossings_box.setChecked(True)
    QApplication.processEvents()
    assert fetched == []  # motion only: no crossing to read a number at


def test_a_detector_chosen_brings_the_number_reader_too(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "", "crossings": False}
    session.save(saved)
    fetched: list[str] = []

    def fetch(model: models.Model, *args: Any, **kwargs: Any) -> Path:
        fetched.append(model.key)
        return Path(model.file)

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: model.key in fetched)
    win = make_window()
    win._set_model("m.onnx")  # Numbers and crossings turned on with it
    wait_until(lambda: fetched == ["ppocr_det_en_v3", "ppocr_rec_en_v3"])


def test_a_closed_window_hears_nothing_from_a_download_still_running(
    win: mw.MainWindow,
) -> None:
    job = models.Download(models.MODELS[0], lambda *a: None, lambda *a: None)
    win._job = job
    win.close()
    win._fetched(job, "")  # an answer queued before the close, delivered after it
    win._fetch_progress(job, 1_000_000)
    QApplication.processEvents()
    assert analysis.settings(session.load())["model"] == ""


def test_closing_the_window_stops_a_download(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped = threading.Event()

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        while not cancelled():
            time.sleep(0.01)
        stopped.set()
        raise models.FetchError(f"{model.title}: download stopped")

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: False)
    win._model_chosen(win.model_box.findData(models.MODELS[2].file))
    win.close()
    assert stopped.wait(5)


def test_the_model_list_turns_neither_with_the_wheel_nor_with_the_keys(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mw.models, "fetch", lambda *a, **k: pytest.fail("fetched"))
    box = win.model_box
    assert box.focusPolicy() == Qt.FocusPolicy.NoFocus
    wheel = QWheelEvent(
        QPointF(5, 5),
        QPointF(5, 5),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(box, wheel)
    assert box.currentText() == "Motion only"
    assert analysis.settings(session.load())["model"] == ""


def test_a_model_preset_is_downloaded_once_then_used(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """002 FR-003: a preset missing is fetched in the background, then chosen; one
    already there is chosen at once."""
    fetched: list[str] = []
    nano = models.MODELS[0]
    gate = threading.Event()

    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        progress(model.size // 2)
        gate.wait(5)
        fetched.append(model.key)
        return Path(model.file)

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: model.key in fetched)
    labels = [win.model_box.itemText(i) for i in range(win.model_box.count())]
    assert labels == [
        "Motion only",
        "YOLOX-Nano, the fastest (4 MB)",
        "YOLOX-Tiny (21 MB)",
        "YOLOX-S, finds the most (36 MB)",
        "Model file...",
    ]
    win._model_chosen(win.model_box.findData(nano.file))
    assert downloading(win) is nano
    line = win.model_box.findData(nano.file)
    wait_until(lambda: win.model_box.itemText(line).endswith(": 2 of 4 MB"))
    assert win._job is not None
    win._fetch_progress(win._job, nano.size)
    assert win.model_box.itemText(line).endswith(": 4 of 4 MB")  # all of it
    said = "Downloading YOLOX-Nano, the fastest (4 MB)..."
    assert win.statusBar().currentMessage() == said  # not covered by progress
    gate.set()
    wait_until(lambda: analysis.settings(session.load())["model"] == nano.file)
    assert fetched == ["yolox_nano"]
    assert win.model_box.isEnabled()
    assert win.model_box.currentText() == nano.label
    assert win.statusBar().currentMessage() == "YOLOX-Nano, the fastest downloaded"
    win._set_model("")
    win._model_chosen(win.model_box.findData(nano.file))  # there now: no download
    assert fetched == ["yolox_nano"]
    assert analysis.settings(session.load())["model"] == nano.file


@pytest.mark.parametrize(
    "failure",
    [
        models.FetchError("YOLOX-S, finds the most cannot be downloaded: offline"),
        ValueError("what nothing expected"),
    ],
)
def test_a_model_that_cannot_be_downloaded_is_said_and_the_choice_stays(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def fetch(
        model: models.Model,
        progress: Callable[[int], None],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Path:
        raise failure

    monkeypatch.setattr(mw.models, "fetch", fetch)
    monkeypatch.setattr(mw.models, "ready", lambda model: False)
    win._model_chosen(win.model_box.findData(models.MODELS[2].file))
    wait_until(lambda: downloading(win) is None)
    assert "YOLOX-S, finds the most cannot be downloaded" in (
        win.statusBar().currentMessage()
    )
    assert analysis.settings(session.load())["model"] == ""
    assert win.model_box.currentText() == "Motion only"


def stretch_files(base: Path, stretches: list[list[int]]) -> None:
    folder = base / "video" / "cam1"
    line = {"segment": "x", "stretches": stretches}
    (folder / "activity.jsonl").write_text(json.dumps(line) + "\n")
    done = {"done_ms": START + 2277, "state": "waiting"}
    (folder / "analyzer.json").write_text(json.dumps(done))


def test_the_analysis_marks_riders_and_the_keys_jump_between_them(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
) -> None:
    """002 US1: stretches on the timeline, Next and Previous rider, progress."""
    first, second = (START + 600, START + 800), (START + 1900, START + 2100)
    stretch_files(recording, [list(first), list(second)])
    win = make_window()
    win.show()
    win.activateWindow()
    wait_until(win.isActiveWindow)
    wait_until(showing(win, START + 69 * 33))
    win.next_rider()
    assert win.statusBar().currentMessage() == "Turn on finding riders first"
    assert analyzers == []
    win.analysis_box.setChecked(True)
    assert [a.camera_id for a in analyzers] == ["cam1"]
    assert win.timeline.stretches == [first, second]
    assert win.camera_list.item(0).text().endswith("; riders up to date")
    win.seek_ms(START)
    win.next_rider()
    wait_until(showing(win, START + 18 * 33))  # the frame nearest the first start
    QTest.keyClick(win, Qt.Key.Key_PageDown)
    wait_until(showing(win, START + 58 * 33))  # nearest the second
    win.next_rider()
    assert win.statusBar().currentMessage() == "No rider after this moment"
    QTest.keyClick(win, Qt.Key.Key_PageUp)
    wait_until(showing(win, START + 18 * 33))
    win.previous_rider()
    assert win.statusBar().currentMessage() == "No rider before this"
    win.analysis_box.setChecked(False)
    assert not analyzers[0].running
    assert win.timeline.stretches == []


def test_an_analyser_that_dies_is_started_again_and_a_new_zone_restarts_it(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
) -> None:
    session.save({**session.load(), "analysis": {"on": True, "model": ""}})
    win = make_window()
    camera = win.cameras["cam1"]
    assert len(analyzers) == 1
    assert win.camera_list.item(0).text().endswith("; riders not found yet")
    analyzers[0].running = False  # it died
    win.poll()
    assert len(analyzers) == 1  # not again within 30 s
    camera.analyzer_started -= 31
    win.poll()
    assert len(analyzers) == 2
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not shiboken6.isValid(analyzers[0])  # the one that died is let go
    wait_until(lambda: win.place is not None)
    win.draw_zone()
    win.picture_clicked((0.3, 0.2))
    win.picture_clicked((0.7, 0.9))
    assert not analyzers[1].running
    assert len(analyzers) == 3
    win.edit_line.setChecked(True)  # the line too: the analyser times crossings of it
    win.picture_clicked((0.4, 0.0))
    win.picture_clicked((0.6, 1.0))
    assert not analyzers[2].running
    assert len(analyzers) == 4
    stretch_files(recording, [])
    (recording / "video" / "cam1" / "analyzer.json").write_text(
        json.dumps({"done_ms": START - 10_000})
    )
    win.poll()
    assert win.camera_list.item(0).text().endswith("; riders 12 s behind")


def test_the_real_analyser_finds_three_passes_from_the_window(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """002 SC-002 in small: the analyser runs beside the window and the recording."""
    monkeypatch.setattr(mw, "start_analyzer", start_analyzer)
    passes = 1_761_716_120_000
    zone = [[0.35, 0.25], [0.65, 0.9]]
    camera = {**CAMERA, "settings": {"fps": 10, "scene": "passes"}, "zone": zone}
    session.save(
        {**session.DEFAULTS, "cameras": [camera], "analysis": {"on": True, "model": ""}}
    )
    writer = SegmentWriter(base / "video" / "cam1", fps=10)
    for k in range(300):
        writer.write(render(passes + k * 100, 640, 360, "passes"), passes + k * 100)
    writer.close()
    beating(base)
    win = make_window()
    activity = win.cameras["cam1"].activity
    wait_until(lambda: len(activity.stretches) == 3, seconds=60)
    win.seek_ms(passes)
    win.next_rider()
    assert win.place is not None
    shown = win.cameras["cam1"].index.frame(win.place).ms
    assert passes + 2_000 <= shown <= passes + 3_500


def test_a_model_that_failed_is_said_and_left_until_another_is_chosen(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mw.models, "NUMBER_MODELS", ())  # the detector alone
    session.save({**session.load(), "analysis": {"on": True, "model": "x.onnx"}})
    win = make_window()
    failed = {"state": "failed", "detail": "the model cannot be loaded: bad file"}
    (recording / "video" / "cam1" / "analyzer.json").write_text(json.dumps(failed))
    analyzers[0].running = False
    win.cameras["cam1"].analyzer_started -= 31
    win.poll()
    assert len(analyzers) == 1  # failed: not started again by itself
    assert (
        win.camera_list.item(0)
        .text()
        .endswith("; riders the model cannot be loaded: bad file")
    )
    win._set_model("")  # motion only: started again at once
    assert len(analyzers) == 2


def test_segments_that_cannot_be_read_are_said(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    win.cameras["cam1"].index.unreadable.append("20000101-000000-0001")
    win.poll()
    assert "; segments that cannot be read: 1" in win.camera_list.item(0).text()


def suggest(base: Path, *moments: int) -> None:
    folder = base / "video" / "cam1"
    lines = "".join(
        json.dumps(
            {
                "id": f"cam1-{ms}",
                "camera": "cam1",
                "ms": ms,
                "frames": [["a.mkv", 1, ms - 20], ["a.mkv", 2, ms + 13]],
                "fraction": 0.6,
                "model": "yolox_s.onnx",
            }
        )
        + "\n"
        for ms in moments
    )
    (folder / "suggestions.jsonl").write_text(lines)


def test_suggested_crossings_are_accepted_with_a_number_or_dismissed(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    """002 US2: a list apart from the output, accepted through its usual path."""
    out = recording / "out.txt"
    analysis = {"on": True, "model": "yolox_s.onnx"}
    session.save({**session.load(), "output": "out.txt", "analysis": analysis})
    suggest(recording, START + 1000, START + 2000)
    win = make_window()
    rows = [
        win.suggestion_list.item(i).text() for i in range(win.suggestion_list.count())
    ]
    clock = scale_time(to_line_scale(START + 1000, False)).split(" ")[1]
    assert rows[0] == f"{clock}  Side"
    win.accept_suggestion()
    assert win.statusBar().currentMessage() == "Choose a suggested crossing first"
    first = win.suggestion_list.item(0)
    win.suggestion_list.setCurrentItem(first)
    win._suggestion_picked(first)
    wait_until(showing(win, START + 30 * 33))  # the frame nearest it
    win.accept_suggestion()
    assert "number first" in win.statusBar().currentMessage()
    win.number.setText("15")
    win.accept_suggestion()
    assert (
        out.read_text()
        == f"15#{scale_time(to_line_scale(START + 1000, False))}#nextLap#\n"
    )
    entry = journal(out)[-1]
    assert (entry["method"], entry["model"], entry["fraction"]) == (
        "interpolated",
        "yolox_s.onnx",
        0.6,
    )
    assert entry["frames"] == [["a.mkv", 1, START + 980], ["a.mkv", 2, START + 1013]]
    assert win.suggestion_list.count() == 1
    win.suggestion_list.setCurrentRow(0)
    win.dismiss_suggestion()
    assert win.suggestion_list.count() == 0
    assert len(out.read_text().splitlines()) == 1
    again = make_window()
    assert again.suggestion_list.count() == 0  # decided: not offered again


def test_numbers_and_crossings_start_every_analyser_again_on_what_it_runs(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mw.models, "ready", lambda model: True)  # nothing to download
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "", "crossings": False}
    session.save(saved)
    win = make_window()
    win.poll()
    started = len(analyzers)
    win.crossings_box.setChecked(True)
    win.poll()
    assert analysis.settings(session.load())["crossings"] is True
    assert len(analyzers) == started  # no model: motion alone either way, left running
    win._set_model("m.onnx")
    win.poll()
    started = len(analyzers)
    win.crossings_box.setChecked(False)
    win.poll()
    assert analysis.model_in_use(session.load()) == ""  # motion alone
    assert len(analyzers) == started + 1  # started again on it
    win.crossings_box.setChecked(True)
    win.poll()
    assert len(analyzers) == started + 2  # and on the model chosen


def test_a_number_reader_come_after_crossings_were_turned_off_restarts_nothing(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = session.load()
    saved["analysis"] = {"on": True, "model": "m.onnx", "crossings": True}
    session.save(saved)
    monkeypatch.setattr(mw.models, "ready", lambda model: True)
    win = make_window()
    win.poll()
    win.session["analysis"]["crossings"] = False  # turned off while it came
    started = len(analyzers)
    job = win._numbers_job = cast(models.Download, object())
    win._numbers_fetched(job, "")
    assert win.statusBar().currentMessage() == "The number reader is ready"
    assert len(analyzers) == started


def suggestions_at(
    base: Path, camera_id: str, moments: list[int], number: str = ""
) -> None:
    """The camera's analyser suggested crossings at these moments."""
    lines = []
    for ms in moments:
        entry: dict[str, Any] = {
            "id": f"{camera_id}-{ms}",
            "camera": camera_id,
            "ms": ms,
        }
        if number:
            entry |= {"number": number, "number_sure": 0.9}
        entry |= {
            "model": "m",
            "frames": [["a.mkv", 1, ms - 10], ["a.mkv", 2, ms + 23]],
        }
        lines.append(json.dumps(entry | {"fraction": 0.3}) + "\n")
    (base / "video" / camera_id / "suggestions.jsonl").write_text("".join(lines))


def test_the_suggestions_are_listed_in_the_order_of_their_moments_shown(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    """A crossing begun first may show a later moment: its median camera's."""
    top = {"id": "cam3", "name": "Top", "connection": "test", "settings": {"fps": 25}}
    saved = session.load()
    saved["cameras"] = [*saved["cameras"], top]
    saved["analysis"] = {"on": True, "model": "m.onnx", "crossings": True}
    session.save(saved)
    (base / "video" / "cam3").mkdir(parents=True, exist_ok=True)
    suggestions_at(base, "cam1", [FLASH], number="12")
    suggestions_at(base, "cam2", [FLASH + 200])
    suggestions_at(base, "cam3", [FLASH + 50], number="34")  # another rider
    with (base / "video" / "cam3" / "suggestions.jsonl").open("a") as more:
        more.write(json.dumps({"id": "cam3-late", "camera": "cam3", "ms": FLASH + 210}))
        more.write("\n")
    win = make_window()
    shown = [win.suggestion_list.item(n).text() for n in range(2)]
    clock = scale_time(to_line_scale(FLASH + 50, False)).split(" ")[1]
    assert shown[0] == f"{clock}  Top  no. 34"
    later = scale_time(to_line_scale(FLASH + 200, False)).split(" ")[1]
    assert shown[1] == f"{later}  Side, Front, Top  no. 12"  # begun first, at Front's


def test_a_decision_the_disk_refuses_is_said_once_for_its_cameras(
    two: None,
    make_window: Callable[[], mw.MainWindow],
    base: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis = {"on": True, "model": "m.onnx", "crossings": True}
    session.save({**session.load(), "analysis": analysis})
    suggestions_at(base, "cam1", [FLASH])
    suggestions_at(base, "cam2", [FLASH + 20])
    win = make_window()
    said: list[str] = []
    monkeypatch.setattr(mw.MainWindow, "_say", lambda self, text: said.append(text))

    def refuse(self: Any, name: str, how: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(mw.Suggestions, "decide", refuse)
    win.suggestion_list.setCurrentRow(0)
    win.dismiss_suggestion()
    kept = [text for text in said if "cannot be kept" in text]
    assert kept == [
        "Done; the decision cannot be kept for a restart (Side, Front): disk full"
    ]


def test_a_removed_camera_s_suggestions_leave_the_list_with_it(
    two: None,
    make_window: Callable[[], mw.MainWindow],
    base: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis = {"on": True, "model": "m.onnx", "crossings": True}
    session.save({**session.load(), "analysis": analysis})
    suggestions_at(base, "cam1", [FLASH])
    suggestions_at(base, "cam2", [FLASH + 20])
    win = make_window()
    assert win.suggestion_list.item(0).text().endswith("Side, Front")
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
    )
    win.camera_list.setCurrentRow(1)
    win.remove_camera()  # Front
    assert win.suggestion_list.count() == 1
    assert win.suggestion_list.item(0).text().endswith("Side")


def test_a_crossing_two_cameras_saw_is_one_suggestion_with_the_number_read(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    """006 FR-003: once, at the median camera's moment, decided together; the
    journal names that camera's frames, which give the time written."""
    analysis = {"on": True, "model": "m.onnx", "crossings": True}
    session.save({**session.load(), "analysis": analysis})
    for camera_id, ms in (("cam1", FLASH), ("cam2", FLASH + 20)):
        frames = [["a.mkv", 1, ms - 10], ["a.mkv", 2, ms + 23]]
        entry = {"id": f"{camera_id}-{ms}", "camera": camera_id, "ms": ms}
        entry |= {"model": "m", "frames": frames, "fraction": 0.3}
        entry |= {"number": "27", "number_sure": 0.95}
        folder = base / "video" / camera_id
        (folder / "suggestions.jsonl").write_text(json.dumps(entry) + "\n")
    win = make_window()
    assert win.suggestion_list.count() == 1
    clock = scale_time(to_line_scale(FLASH, False)).split(" ")[1]  # Side's, the earlier
    assert win.suggestion_list.item(0).text() == f"{clock}  Side, Front  no. 27"
    win.suggestion_list.setCurrentRow(0)
    win.accept_suggestion()  # nothing typed: the number read
    out = base / "out.txt"
    expected = f"27#{scale_time(to_line_scale(FLASH, False))}#nextLap#\n"
    assert out.read_text() == expected
    assert win.suggestion_list.count() == 0
    for camera_id in ("cam1", "cam2"):
        done = base / "video" / camera_id / "suggestions.done.jsonl"
        assert "accepted" in done.read_text()
    written = journal(out)[-1]
    assert (written["camera"], written["frames"][0][2]) == ("cam1", FLASH - 10)


def test_a_suggestion_accepted_after_its_camera_was_aligned_is_written_so(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    """The time written follows the camera's offset as it is when accepted."""
    analysis = {"on": True, "model": "m.onnx", "crossings": True}
    session.save({**session.load(), "analysis": analysis})
    frames = [["a.mkv", 1, FLASH - 10], ["a.mkv", 2, FLASH + 23]]
    entry = {"id": f"cam1-{FLASH}", "camera": "cam1", "ms": FLASH}
    entry |= {"model": "m", "frames": frames, "fraction": 0.3}
    (base / "video" / "cam1" / "suggestions.jsonl").write_text(json.dumps(entry) + "\n")
    win = make_window()
    win.suggestion_list.setCurrentRow(0)
    win.cameras["cam1"].settings["offset_ms"] = 400  # aligned since the list was made
    win.number.setText("27")
    win.accept_suggestion()
    written = (base / "out.txt").read_text()
    assert written == f"27#{scale_time(to_line_scale(FLASH + 400, False))}#nextLap#\n"


def test_a_late_camera_s_suggestion_of_a_crossing_decided_is_offered_with_a_word(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    """006 FR-003: another camera's analyser running behind: its suggestion may be
    the same rider or another, so it is offered, with the decision said."""
    analysis = {"on": True, "model": "m.onnx", "crossings": True}
    session.save({**session.load(), "analysis": analysis})

    def suggests(camera_id: str, ms: int) -> None:
        frames = [["a.mkv", 1, ms - 10], ["a.mkv", 2, ms + 23]]
        entry = {"id": f"{camera_id}-{ms}", "camera": camera_id, "ms": ms}
        entry |= {"model": "m", "frames": frames, "fraction": 0.3}
        with (base / "video" / camera_id / "suggestions.jsonl").open("a") as f:
            f.write(json.dumps(entry) + "\n")

    suggests("cam1", FLASH)
    win = make_window()
    win.suggestion_list.setCurrentRow(0)
    win.number.setText("27")
    win.accept_suggestion()
    assert win.suggestion_list.count() == 0
    suggests("cam2", FLASH + 30)  # Front's analyser, minutes behind
    win.poll()
    assert win.suggestion_list.count() == 1
    assert win.suggestion_list.item(0).text().endswith("Front  (one accepted with it)")
    assert not (base / "video" / "cam2" / "suggestions.done.jsonl").exists()
    win.suggestion_list.setCurrentRow(0)
    win.dismiss_suggestion()  # the same rider: the referee says so
    assert win.suggestion_list.count() == 0
    assert len((base / "out.txt").read_text().splitlines()) == 1


def test_a_detector_chosen_turns_numbers_and_crossings_on(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    session.save({**session.load(), "analysis": {"on": True, "model": ""}})
    win = make_window()
    assert not win.crossings_box.isChecked()
    win._set_model("m.onnx")  # chosen for its crossings
    assert win.crossings_box.isChecked()
    assert analysis.settings(session.load())["crossings"] is True
    win.crossings_box.setChecked(False)  # turned off on purpose: said
    said = "Numbers and crossings are off: riders are found by motion alone"
    assert win.suggestion_list.item(0).text() == said
    win._set_model("")  # motion only: the switch left as it is
    assert not win.crossings_box.isChecked()


def test_suggestions_need_a_model(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    session.save({**session.load(), "analysis": {"on": True, "model": ""}})
    suggest(recording, START + 1000)
    win = make_window()
    said = "Suggestions need a detection model: choose one in the model list"
    assert win.suggestion_list.item(0).text() == said  # Numbers and crossings off too
    win.crossings_box.setChecked(True)
    assert win.suggestion_list.item(0).text() == said
    win.suggestion_list.setCurrentRow(0)
    win.dismiss_suggestion()
    win._suggestion_picked(win.suggestion_list.item(0))
    win.analysis_box.setChecked(False)
    assert win.suggestion_list.count() == 0


def arriving(results: Path, win: mw.MainWindow, answer: Any) -> Callable[..., Any]:
    """A dialog during which the chronometer writes an earlier crossing and the
    window's poll takes it in, as the timer does under a modal dialog."""

    def dialog(*args: Any, **kwargs: Any) -> Any:
        with results.open("a") as f:
            f.write(line(5, 1) + "\n")
        win.poll()
        return answer

    return dialog


def test_a_correction_hits_the_line_chosen_though_lines_moved_meanwhile(
    files: tuple[Path, Path],
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results, out = files
    win = make_window()
    win.output_view.selectRow(1)  # 8
    monkeypatch.setattr(
        QMessageBox,
        "question",
        arriving(results, win, QMessageBox.StandardButton.Yes),
    )
    win.remove_line()
    assert [t.split("#")[0] for t in out.read_text().splitlines()] == ["5", "7", "9"]
    win.output_view.selectRow(2)  # 9
    monkeypatch.setattr(QInputDialog, "getText", arriving(results, win, ("21", True)))
    win.change_number()
    assert [t.split("#")[0] for t in out.read_text().splitlines()] == [
        "5",
        "5",
        "7",
        "21",
    ]
    win.output_view.selectRow(0)
    typed = line(5, 1).split("#")[1]

    def gone(*args: Any, **kwargs: Any) -> tuple[str, bool]:
        assert win.output is not None
        win.output.remove(0)  # removed meanwhile
        return typed, True

    monkeypatch.setattr(QInputDialog, "getText", gone)
    win.type_time()
    assert (
        win.statusBar().currentMessage() == "That crossing is no longer in the output"
    )
    win.output_view.selectRow(0)  # a caliper time offered to the chosen line
    win.statusBar().clearMessage()
    assert win.output is not None
    left = win.output.texts()[1:]
    offered = parse_time(typed)
    assert offered is not None
    win._offer(offered + 1234, output_list.Change("caliper"))
    assert (
        win.statusBar().currentMessage() == "That crossing is no longer in the output"
    )
    assert win.output.texts() == left  # no other crossing took the time


def test_a_suggestion_that_could_not_be_written_stays_offered(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.save(
        {
            **session.load(),
            "output": "out.txt",
            "analysis": {"on": True, "model": "m.onnx"},
        }
    )
    suggest(recording, START + 1000)
    win = make_window()
    win.suggestion_list.setCurrentRow(0)
    win.number.setText("15")

    def locked(path: Path, data: bytes) -> None:
        raise PermissionError("held by the protocol generator")

    monkeypatch.setattr(output_list, "_write_in_one_step", locked)
    win.accept_suggestion()
    assert "cannot be written" in win.statusBar().currentMessage()
    assert win.suggestion_list.count() == 1
    assert win.number.text() == "15"
    assert not (recording / "video" / "cam1" / "suggestions.done.jsonl").exists()


def test_a_session_the_disk_refuses_is_said(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(session: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(mw.session, "save", full)
    win.finish.setChecked(True)
    assert win.statusBar().currentMessage() == "The session cannot be saved: disk full"


def test_a_stopped_analyser_is_not_waited_for_nor_run_beside_the_next(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mw, "STOP_MS", 50)
    session.save({**session.load(), "analysis": {"on": True, "model": ""}})
    win = make_window()
    analyzers[0].slow = True  # on a long segment: it ends after it
    win._set_model("")  # the analysers started again for the model chosen
    assert analyzers[0].running
    assert len(analyzers) == 1  # never two at once
    wait_until(lambda: analyzers[0].killed)  # it did not end in time
    win.poll()
    assert len(analyzers) == 2


def test_a_removed_camera_s_analyser_stops_too(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    analyzers: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.save({**session.load(), "analysis": {"on": True, "model": ""}})
    win = make_window()
    assert analyzers[0].running
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
    )
    win.remove_camera()
    assert not analyzers[0].running


def test_a_camera_s_view_is_shown_inside_the_window_never_as_its_own(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    windows: list[bool] = []

    class Watched(mw.CameraView):
        def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt's name
            windows.append(self.isWindow())
            super().showEvent(event)

    monkeypatch.setattr(mw, "CameraView", Watched)
    win = make_window()
    win.show()
    QApplication.processEvents()
    assert windows
    assert not any(windows)


def test_a_decoded_frame_is_shown_in_the_window_s_own_thread(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.widgets.camera_view import CameraView

    in_main: list[bool] = []
    real = CameraView.show_image

    def show_image(self: CameraView, image: QImage) -> None:
        in_main.append(threading.current_thread() is threading.main_thread())
        real(self, image)

    monkeypatch.setattr(CameraView, "show_image", show_image)
    make_window()
    wait_until(lambda: bool(in_main))
    assert all(in_main)


def test_a_frame_that_cannot_be_shown_is_said_not_left_as_another(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.decoder import Decoder

    win = make_window()
    view = win.cameras["cam1"].view
    wait_until(showing(win, START + 69 * 33))
    monkeypatch.setattr(Decoder, "decode", lambda self, path, pts: None)
    win.step(-3)
    wait_until(lambda: view.image.isNull())
    assert view.text == "This frame cannot be shown"
    assert not view.waiting
    view.show_image(QImage(16, 9, QImage.Format.Format_RGB888))
    view.show_waiting()
    view.grab()  # dimmed while the next frame is on its way
    assert view.waiting


def test_a_camera_that_did_not_film_the_moment_says_so(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    win = make_window()
    side, front = win.cameras["cam1"], win.cameras["cam2"]
    wait_until(lambda: side.shown is not None)
    win.seek_ms(FLASH - 500)  # Front's clock is ahead: it starts later on this one
    assert front.shown is None
    assert front.view.text == "No frame at this moment"


def test_the_suggestion_chosen_stays_chosen_as_others_arrive(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    session.save({**session.load(), "analysis": {"on": True, "model": "m.onnx"}})
    suggest(recording, START + 1000, START + 2000)
    win = make_window()
    win.suggestion_list.setCurrentRow(1)
    folder = recording / "video" / "cam1"
    with (folder / "suggestions.jsonl").open("a") as f:
        early = {"id": "cam1-500", "camera": "cam1", "ms": START + 500, "model": "m"}
        f.write(json.dumps(early) + "\n")
    win.poll()
    assert win.suggestion_list.count() == 3
    item = win.suggestion_list.currentItem()
    assert item is not None
    assert item.data(Qt.ItemDataRole.UserRole).kept[2]["id"] == f"cam1-{START + 2000}"


def test_a_crossing_written_whose_journal_failed_is_not_written_twice(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.save({**session.load(), "output": "out.txt"})
    win = make_window()
    wait_until(lambda: win.place is not None)

    def held(path: Path, data: bytes) -> None:
        raise OSError("journal held")

    monkeypatch.setattr(output_list, "_append", held)
    win.number.setText("15")
    win.add_crossing()
    assert "the journal cannot take it" in win.statusBar().currentMessage()
    assert win.number.text() == ""  # done: Enter again would add it twice
    assert len((recording / "out.txt").read_text().splitlines()) == 1
    win.output_view.selectRow(0)
    assert win._correct(lambda output: output.set_number(0, "16"))
    assert "Written; the journal" in win.statusBar().currentMessage()


def test_a_line_half_drawn_starts_over_when_another_camera_is_chosen(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    win = make_window()
    wait_until(lambda: win.place is not None)
    win.edit_line.setChecked(True)
    win.picture_clicked((0.4, 0.1))  # one end on Side
    win.picture_clicked((0.6, 0.9), "cam2")  # then Front's picture: its first end
    assert win.drawing == [(0.6, 0.9)]  # both ends from Front's picture now
    assert win.current == "cam2"
    assert "starts over" in win.statusBar().currentMessage()
    assert win.caliper == []
    assert "finish_line" not in session.load()
    win.picture_clicked((0.6, 0.1))
    assert session.load()["finish_line"] == [[0.6, 0.9], [0.6, 0.1]]
    win.statusBar().clearMessage()
    win.picture_clicked((0.2, 0.9), "cam1")  # nothing drawn yet: Side's first end
    assert win.drawing == [(0.2, 0.9)]
    assert win.statusBar().currentMessage() == ""  # nothing was given up
    win.draw_zone()  # a zone given up: that click chose the camera, no more
    win.picture_clicked((0.3, 0.2), "cam2")
    assert win.drawing is None
    assert not win.edit_line.isChecked()


def test_a_line_s_end_clicked_on_a_camera_with_no_frame_here_is_said(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    empty = {"id": "cam3", "name": "Top", "connection": "test", "settings": {"fps": 25}}
    saved = session.load()
    session.save({**saved, "cameras": [*saved["cameras"], empty]})
    win = make_window()
    wait_until(lambda: win.place is not None)
    win.edit_line.setChecked(True)
    win.picture_clicked((0.4, 0.1), "cam3")  # Top, which filmed nothing
    assert win.current == "cam3"
    assert win.statusBar().currentMessage() == "Top has no frame here to draw on"
    assert win.drawing == []


def test_this_camera_only_is_given_up_with_the_edit_mode(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    win = make_window()
    wait_until(lambda: win.place is not None)
    win.edit_line.setChecked(True)
    win.this_camera_only.setChecked(True)
    win.edit_line.setChecked(False)
    assert not win.this_camera_only.isChecked()
    win.edit_line.setChecked(True)  # later, to move the common line
    win.picture_clicked((0.3, 0.0))
    win.picture_clicked((0.3, 1.0))
    assert session.load()["finish_line"] == [[0.3, 0.0], [0.3, 1.0]]


def test_one_finish_line_for_all_cameras_and_a_camera_s_own_kept(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    win = make_window()
    wait_until(lambda: win.place is not None)
    side, front = win.cameras["cam1"], win.cameras["cam2"]
    win.edit_line.setChecked(True)
    win.picture_clicked((0.4, 0.0))
    win.picture_clicked((0.4, 1.0))  # the common line, on Side's picture
    assert win._line(side) == win._line(front) == ((0.4, 0.0), (0.4, 1.0))
    win.camera_list.setCurrentRow(1)
    win.this_camera_only.setChecked(True)
    win.picture_clicked((0.7, 0.0))
    win.picture_clicked((0.7, 1.0))  # Front's own
    assert session.load()["cameras"][1]["own_line"] is True
    win.camera_list.setCurrentRow(0)
    win.this_camera_only.setChecked(False)
    win.picture_clicked((0.3, 0.0))
    win.picture_clicked((0.3, 1.0))  # the common line moved: Front keeps its own
    assert win._line(side) == ((0.3, 0.0), (0.3, 1.0))
    assert win._line(front) == ((0.7, 0.0), (0.7, 1.0))
    win.camera_list.setCurrentRow(1)
    win.picture_clicked((0.5, 0.0))
    win.picture_clicked((0.5, 1.0))  # drawn on Front for all: it follows again
    assert win._line(front) == win._line(side) == ((0.5, 0.0), (0.5, 1.0))
    win.edit_line.setChecked(False)
    wait_until(win._frame_on_screen)
    win.picture_clicked((0.2, 0.5))  # out of the mode: the caliper's point
    assert win.caliper and session.load()["finish_line"] == [[0.5, 0.0], [0.5, 1.0]]


def test_choosing_a_camera_that_did_not_film_the_moment_keeps_the_moment(
    two: None, make_window: Callable[[], mw.MainWindow], base: Path
) -> None:
    win = make_window()
    side, front = win.cameras["cam1"], win.cameras["cam2"]
    wait_until(lambda: side.shown is not None)
    win.seek_ms(FLASH - 400)  # Front has no frame then
    assert front.shown is None
    win.camera_list.setCurrentRow(1)
    assert win.moment == side.index.frame(side.index.nearest(FLASH - 400) or 0).ms
    assert side.shown is not None  # nobody jumped to Front's newest frame
    assert side.index.frame(side.shown).ms < FLASH
    win.step(1)  # from Front's frame nearest the moment
    assert win.place == 1


def test_the_frame_shown_and_its_caliper_point_stay_when_frames_are_sorted_anew(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    win = make_window()
    view = win.cameras["cam1"].view
    wait_until(showing(win, START + 69 * 33))
    win.step(-9)  # frame 60
    wait_until(showing(win, START + 60 * 33))
    win.picture_clicked((0.25, 0.5))
    assert view.marks == [(0.25, 0.5)]
    record(recording, START - 5000, 10)  # an earlier segment, listed late
    win.poll()
    assert win.place == 70
    wait_until(showing(win, START + 60 * 33))
    assert view.marks == [(0.25, 0.5)]


def test_a_frame_asked_for_before_frames_were_sorted_anew_is_not_shown_for_another(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = make_window()
    camera = win.cameras["cam1"]
    asked: list[Any] = []
    monkeypatch.setattr(
        camera.worker, "request", lambda path, pts, tag: asked.append(tag)
    )
    win._set_live(False)
    win._go(68)
    win._go(69)  # frame 69 asked for, still decoding
    on_its_way = asked[-1]
    win._go(59)  # the referee steps on
    record(recording, START - 5000, 10)  # an earlier segment, listed late
    win._refresh()  # frame 59 is at place 69 now
    assert camera.shown == 69
    win._decoded(on_its_way, QImage(8, 8, QImage.Format.Format_RGB888))
    assert camera.view.waiting  # frame 69's picture is not taken for frame 59


def test_a_decision_the_disk_refuses_is_said_and_the_suggestion_still_leaves(
    recording: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.save({**session.load(), "analysis": {"on": True, "model": "m.onnx"}})
    suggest(recording, START + 1000)
    win = make_window()
    win.suggestion_list.setCurrentRow(0)
    (recording / "video" / "cam1" / "suggestions.done.jsonl").mkdir()  # cannot append
    win.dismiss_suggestion()
    assert "cannot be kept for a restart" in win.statusBar().currentMessage()
    assert win.suggestion_list.count() == 0


def test_two_riders_timed_in_a_row_with_the_caliper_are_two_crossings(
    bar: Path, make_window: Callable[[], mw.MainWindow], monkeypatch: pytest.MonkeyPatch
) -> None:
    win = make_window()
    wait_until(lambda: win.place == 5)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, text="", **kw: (text, True))
    for number in ("12", "34"):
        win.number.setText(number)
        win.seek_ms(BAR + round(2 * 1000 / 60))  # frame 2
        win.picture_clicked(edge(2))
        win.step(1)
        win.picture_clicked(edge(3))
    numbers = [t.split("#")[0] for t in bar.read_text().splitlines()]
    assert sorted(numbers) == ["12", "34"]  # 34 added, 12's time kept


def test_nothing_is_timed_on_a_frame_still_on_its_way(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    session.save({**session.load(), "output": "out.txt"})
    win = make_window()
    wait_until(showing(win, START + 69 * 33))
    win.view.show_waiting()  # the next frame asked for, the last one dimmed
    win.number.setText("15")
    for timing in (win.add_crossing, win.time_from_frame):
        timing()
        assert win.statusBar().currentMessage().startswith("The frame is still on")
    win.picture_clicked((0.5, 0.5))
    assert win.caliper == []
    assert win.number.text() == "15"
    assert (recording / "out.txt").read_text() == ""


def test_every_button_shows_its_whole_label_at_the_opening_size(
    win: mw.MainWindow,
) -> None:
    win.resize(1000, 700)  # the size app.main opens the window at
    win.show()
    QApplication.processEvents()
    cut = [
        button.text()
        for button in win.findChildren(QPushButton)
        if button.isVisible() and button.width() < button.sizeHint().width()
    ]
    assert cut == []


def test_the_start_protocol_chosen_is_kept_and_its_numbers_counted(
    win: mw.MainWindow, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert win.protocol_button.text() == "Start protocol..."
    assert win.no_protocol_button.isHidden()  # none to go back from
    protocol = base / "start.txt"
    protocol.write_text("1#A\n2#B\n", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(protocol), ""))
    win.protocol_button.click()
    assert session.load()["start_protocol"] == "start.txt"
    assert win.protocol_button.text() == "Start protocol: start.txt, 2 numbers"
    protocol.write_text("1#A\n2#B\n3#C\n", encoding="utf-8")  # a late entry
    stat = protocol.stat()
    os.utime(protocol, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    win.poll()
    assert win.protocol_button.text() == "Start protocol: start.txt, 3 numbers"
    protocol.unlink()
    win.poll()
    assert win.protocol_button.text() == "Start protocol: start.txt cannot be read"
    assert "cannot be read" in win.protocol_button.toolTip()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: ("", ""))
    win.protocol_button.click()  # cancelled: the one chosen stays
    assert session.load()["start_protocol"] == "start.txt"
    assert not win.no_protocol_button.isHidden()
    win.no_protocol_button.click()  # another race, without one: numbers as before
    assert session.load()["start_protocol"] == ""
    assert win.protocol_button.text() == "Start protocol..."
    assert win.no_protocol_button.isHidden()


class Heard:
    """Stands for the sound player: what it was asked to play, and to stop."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def play(self, index: Any, from_ms: int, rate: float, follows: bool = True) -> None:
        self.calls.append(("play", index, from_ms, rate, follows))

    def stop(self) -> None:
        self.calls.append(("stop",))

    def follow(self, grows: bool = True) -> None:
        self.calls.append(("follow", grows))


@pytest.fixture
def phone_with_sound(base: Path) -> Path:
    """A phone's main lens recorded with its sound, its telephoto without (013)."""
    main = {**CAMERA, "phone": "p1", "lens": "main"}  # as the camera dialog notes
    tele = {**CAMERA, "id": "cam2", "name": "Tele", "phone": "p1", "lens": "telephoto"}
    session.save({**session.DEFAULTS, "cameras": [main, tele]})
    recorded(base, folder=base / "video" / "cam1")
    record(base, START, 90, "cam2")
    beating(base)
    beating(base, "cam2")
    return base


def sounding(win: mw.MainWindow) -> Heard:
    heard = Heard()
    win.sound = heard  # type: ignore[assignment]
    return heard


def test_the_sound_plays_forwards_at_the_speed_and_stops_when_held_or_backwards(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    heard = sounding(win)
    win.step(-60)
    win.play()
    kind, index, from_ms, rate, follows = heard.calls[-1]
    assert (kind, index, rate) == ("play", win.cameras["cam1"].index, 1.0)
    assert follows  # its recorder records: the segments it closes heard on
    assert from_ms == win.moment
    win.faster_button.click()  # at the new rate, from the frame shown
    assert heard.calls[-1][0::3] == ("play", 2.0)
    win.pause()
    assert heard.calls[-1] == ("stop",)
    win.back_button.click()
    assert heard.calls[-1] == ("stop",)  # backwards: silent
    win.pause()
    win.sound_box.setChecked(False)
    assert session.load()["sound"] is False
    win.play()
    assert heard.calls[-1] == ("stop",)  # switched off


def test_a_lens_without_sound_plays_its_phones_main_lens_sound(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    win.camera_list.setCurrentRow(1)  # the telephoto
    wait_until(lambda: win.current == "cam2")
    heard = sounding(win)
    win.step(-40)
    win.play()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam1"].index)
    win.go_live()
    assert heard.calls[-1] == ("stop",)  # Live: silent


def test_a_lens_without_sound_is_exported_with_its_phones_main_lens_sound(
    phone_with_sound: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    win = make_window()
    out = tmp_path / "out"
    out.mkdir()
    told: list[str] = []
    monkeypatch.setattr(mw.export_dialog, "choose_cameras", lambda _p, n: list(n))
    monkeypatch.setattr(mw.QFileDialog, "getExistingDirectory", lambda *_: str(out))
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a: told.append(a[2]))
    win.export_video()
    wait_until(lambda: bool(told))
    for name in ("Side", "Tele"):
        with av.open(str(out / f"{name}.mp4")) as container:
            assert container.streams.audio, name  # its phone's sound with it


def test_another_camera_chosen_while_playing_plays_its_own_sound(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # The sound of the camera shown (013): chosen anew, its sound or none.
    saved = session.load()
    other = {**CAMERA, "id": "cam3", "name": "Other phone", "phone": "p2"}
    saved["cameras"] = [*saved["cameras"], other]
    session.save(saved)
    record(phone_with_sound, START, 90, "cam3")
    beating(phone_with_sound, "cam3")
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    heard = sounding(win)
    win.step(-40)
    win.play()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam1"].index)
    win.camera_list.setCurrentRow(2)  # another phone's, without sound
    assert heard.calls[-1] == ("stop",)
    win.camera_list.setCurrentRow(1)  # the main lens's phone again: its sound
    assert heard.calls[-1][:2] == ("play", win.cameras["cam1"].index)


def test_the_sound_follows_the_recording_as_the_window_polls(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # Playing behind live: the segments closed since the sound began are heard on,
    # the player told at each poll, never started again.
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    heard = sounding(win)
    win.step(-40)
    win.play()
    plays = sum(call[0] == "play" for call in heard.calls)
    win.poll()
    assert heard.calls[-1] == ("follow", True)
    assert sum(call[0] == "play" for call in heard.calls) == plays


def test_a_sound_that_cannot_be_played_is_said(win: mw.MainWindow) -> None:
    win.sound.failed.emit("The sound cannot be played: a layout refused")
    QApplication.processEvents()
    assert win.statusBar().currentMessage() == (
        "The sound cannot be played: a layout refused"
    )


def test_the_sound_follows_while_the_window_keeps_its_recorder(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # Kept, it records on whatever its beat says a moment -- one stopped as it is
    # replaced is started again --; let go and ended, it grows no more: its last
    # pieces heard, none waited for (013).
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    heard = sounding(win)
    win.step(-40)
    beating(phone_with_sound, state="stopped")
    win.poll()
    win.play()
    assert heard.calls[-1][0::4] == ("play", True)
    win.poll()
    assert heard.calls[-1] == ("follow", True)  # kept: never ended at a poll
    win.cameras["cam1"].watchdog.stop()  # its recording switched off, and ended
    win.poll()
    assert heard.calls[-1] == ("follow", False)  # heard to its end
    win.pause()
    win.play()
    assert heard.calls[-1][0::4] == ("play", False)
    beat = phone_with_sound / "video" / "cam1" / "recorder.json"
    killed = json.loads(beat.read_text()) | {"state": "recording", "heartbeat_ms": 0}
    beat.write_text(json.dumps(killed))  # let go, then killed: its beat stale
    win.poll()
    assert heard.calls[-1] == ("follow", False)
    beating(phone_with_sound)  # it beats again: the sound begun anew where playing is
    win.poll()
    assert heard.calls[-1][0::4] == ("play", True)


def test_a_lens_exported_with_its_phones_sound_takes_it_on_their_offsets(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # The main lens aligned 30 ms later than the telephoto: its sound so in the file.
    win = make_window()
    win.cameras["cam1"].settings["offset_ms"] = 50
    win.cameras["cam2"].settings["offset_ms"] = 20
    assert win._sound_folder("cam2") == [(mw.folder_of("cam1"), 30)]
    assert win._sound_folder("cam1") == [(mw.folder_of("cam1"), 0)]  # its own


def test_a_lens_takes_its_phones_sound_whose_microphone_was_lost_on_the_way(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # The main lens's newest piece without sound, its first with: its sound still.
    record(phone_with_sound, START + 10_000, 30)  # cam1's pieces after: frames alone
    win = make_window()
    assert win._sound_folder("cam2") == [(mw.folder_of("cam1"), 0)]


def test_whose_sound_plays_is_chosen_where_playing_goes_on_from(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # A gap jumped over: the sound's camera chosen on its far side, not on the frame
    # still shown before it. The telephoto's own sound comes 10 s on; before it, its
    # main lens's plays.
    late_sound(phone_with_sound, "cam2", START + 10_000)
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    win.camera_list.setCurrentRow(1)
    wait_until(lambda: win.current == "cam2")
    heard = sounding(win)
    win.seek_ms(START + 1500)
    win.play()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam1"].index)
    win._play_start = (clock[0], START + 10_500)  # on past the gap: its own sound
    win._play_sound()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam2"].index)


def test_the_sound_moves_with_the_microphone_while_playing_on(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # The main lens left out mid-race, the telephoto takes the microphone: its own
    # sound heard from there, the poll choosing again, though no gap is jumped.
    late_sound(phone_with_sound, "cam2", START + 10_000)
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    win.camera_list.setCurrentRow(1)
    wait_until(lambda: win.current == "cam2")
    heard = sounding(win)
    win.seek_ms(START + 1500)
    win.play()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam1"].index)
    win._play_start = (clock[0], START + 10_500)  # played on to where its own begins
    win.poll()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam2"].index)
    win.poll()
    assert heard.calls[-1][0] == "follow"  # chosen once: followed, never begun again


def test_the_sound_begins_at_the_moment_due_as_it_starts_not_before_its_lists_are_read(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # Whose sound plays found by reading lists, a day of them a while: the moment it
    # begins from is the one due once found, the picture on meanwhile.
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    heard = sounding(win)
    win.step(-40)
    real = win._sound_camera

    def slow(moment: int) -> Any:
        clock[0] += 0.04  # 40 ms reading the lists
        return real(moment)

    win._sound_camera = slow  # type: ignore[method-assign]
    win.play()
    started = win._play_start
    assert heard.calls[-1][2] == playback.moment_due(started, clock[0], win.rate)
    win.sound.calls.clear()  # type: ignore[attr-defined]
    # Begun finished -- a recording that grows no more --, then growing again before
    # the poll that would have seen it end: begun anew all the same.
    win.cameras["cam1"].watchdog.stop()
    beating(phone_with_sound, state="stopped")
    win.poll()
    win._sound_camera = real  # type: ignore[method-assign]
    win._play_sound()
    assert heard.calls[-1][0::4] == ("play", False)
    win.cameras["cam1"].watchdog.wanted = True  # recording switched on again
    win.poll()
    assert heard.calls[-1][0::4] == ("play", True)


def test_a_sound_line_late_a_close_never_stops_the_sound_playing(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # A segment's line written with the next close (a scanner held the list): no
    # camera told sounding there a poll, the sound playing goes on, never stopped.
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    heard = sounding(win)
    win.step(-40)
    win.play()
    listed = phone_with_sound / "video" / "cam1" / "sound.txt"
    listed.write_text("")  # none listed as sounding a moment
    win.poll()
    assert heard.calls[-1][0] == "follow"


def late_sound(base: Path, camera_id: str, start: int) -> None:
    """A second of the beeping stream recorded for ``camera_id`` from ``start``."""
    beeping(base / f"{camera_id}-late.mkv", 1)
    writer = SegmentWriter(base / "video" / camera_id, fps=30)
    with av.open(str(base / f"{camera_id}-late.mkv")) as container:
        for packet in container.demux():
            if packet.pts is None:
                continue
            ms = start + round((packet.pts or 0) * 1000 * packet.time_base)
            if packet.stream.type == "video":
                writer.write_packet(packet, ms)
            else:
                writer.write_audio(packet, ms)
    writer.close()


def test_play_from_before_the_sound_began_plays_it_as_it_comes(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # The microphone allowed later: played from before, its sound comes in its turn.
    record(phone_with_sound, START - 5000, 60)  # cam1's frames alone before it
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    heard = sounding(win)
    win.seek_ms(START - 4000)
    win.play()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam1"].index)


def test_a_phones_lens_with_sound_at_the_moment_comes_before_one_with_it_later(
    phone_with_sound: Path, make_window: Callable[[], mw.MainWindow], clock: list[float]
) -> None:
    # The telephoto's microphone came later: at a moment before it, the main lens's.
    beeping(phone_with_sound / "late.mkv", 1)
    writer = SegmentWriter(phone_with_sound / "video" / "cam2", fps=30)
    with av.open(str(phone_with_sound / "late.mkv")) as container:
        for packet in container.demux():
            if packet.pts is None:
                continue
            ms = START + 10_000 + round((packet.pts or 0) * 1000 * packet.time_base)
            if packet.stream.type == "video":
                writer.write_packet(packet, ms)
            else:
                writer.write_audio(packet, ms)
    writer.close()
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    win.camera_list.setCurrentRow(1)  # the telephoto
    wait_until(lambda: win.current == "cam2")
    heard = sounding(win)
    win.seek_ms(START + 1500)
    win.play()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam1"].index)


def test_removing_the_camera_whose_sound_plays_stops_that_sound(
    phone_with_sound: Path,
    make_window: Callable[[], mw.MainWindow],
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The telephoto playing its main lens's sound: the main lens removed, none.
    monkeypatch.setattr(
        mw.QMessageBox, "question", lambda *a, **k: mw.QMessageBox.StandardButton.Yes
    )
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    win.camera_list.setCurrentRow(1)
    wait_until(lambda: win.current == "cam2")
    heard = sounding(win)
    win.step(-40)
    win.play()
    assert heard.calls[-1][:2] == ("play", win.cameras["cam1"].index)
    win.camera_list.setCurrentRow(0)
    win.remove_camera()  # the main lens
    assert "cam1" not in win.cameras
    assert heard.calls[-1] == ("stop",)


def test_the_sound_hears_of_a_segment_in_the_poll_that_lists_it(
    phone_with_sound: Path,
    make_window: Callable[[], mw.MainWindow],
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Told after the index is refreshed, not a poll later.
    win = make_window()
    wait_until(lambda: win.moment is not None and win.place is not None)
    index = win.cameras["cam1"].index
    seen: list[int] = []
    heard = sounding(win)
    monkeypatch.setattr(
        heard, "follow", lambda grows: seen.append(len(index.paths)), raising=False
    )
    real = index.refresh

    def grown() -> bool:
        real()
        index.paths.append(index.paths[-1])  # a segment closed as it was polled
        return True

    monkeypatch.setattr(index, "refresh", grown)
    listed = len(index.paths)
    win.poll()
    assert seen == [listed + 1]


def test_a_phone_status_heard_at_no_time_is_said_as_last_heard(
    recording: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # Its time infinite (1e400 read from JSON) or not a number: no poll stopped by it.
    win = make_window()
    camera = win.cameras["cam1"]
    for at in (float("inf"), "soon", None):
        assert win._heard(camera, {"at_ms": at}) == "last heard"
    # Nor one past what the platform's clock holds, as summer time asks it the date.
    win.session["summer_time"] = True
    for at in (1e20, "1e20", -1e20):
        assert win._heard(camera, {"at_ms": at}) == "last heard"


def about(win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What About shows, from Help as the referee opens it: the box's text."""
    shown: list[str] = []

    def box(parent: object, title: str, text: str) -> None:
        assert title == "About PhotoFinish"
        shown.append(text)

    monkeypatch.setattr(mw.QMessageBox, "about", box)
    menus = win.menuBar().findChildren(QMenu)
    (help_menu,) = [menu for menu in menus if menu.title().replace("&", "") == "Help"]
    (action,) = help_menu.actions()
    assert action.text() == "About PhotoFinish"
    assert action.menuRole() == QAction.MenuRole.AboutRole  # macOS: the program's menu
    action.trigger()
    assert len(shown) == 1
    return shown


def test_about_says_the_program_s_version(
    win: mw.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    (text,) = about(win, monkeypatch)
    assert f"PhotoFinish {version()}<" in text
    assert "PhotoFinish Camera" not in text  # no phone in the session
    monkeypatch.setattr(mw, "version", lambda: "")  # a build that cannot tell its own
    (text,) = about(win, monkeypatch)
    assert "PhotoFinish, its version unknown<" in text


def test_about_says_each_phone_s_app_as_the_phone_said_it_at_its_start(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A phone of two lenses, one of a free streaming app, and a camera that is no
    # phone: the app's start read from a lens's log -- the first that holds it --, a
    # phone with none said so, nothing of a camera that is no phone. What came over
    # the network, and a name typed, are shown as text.
    lens: dict[str, Any] = {"connection": "rtmp", "phone": "cam1"}
    main = {**lens, "id": "cam1", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam1"}
    tele = {**lens, "id": "cam2", "name": "Mi tele", "lens": "telephoto"}
    tele["settings"] = {"port": 2000, "path": "live/cam2"}
    larix: dict[str, Any] = {"id": "cam3", "name": "Larix <i>", "connection": "rtmp"}
    larix["settings"] = {"port": 2001, "path": "live/cam3"}
    side = {**CAMERA, "id": "cam4", "name": "Side"}
    session.save({**session.DEFAULTS, "cameras": [main, tele, larix, side]})
    said = "PhotoFinish Camera 0.13.1 on <b>Xiaomi</b> 25113PN0EC, Android 16 (API 36)"
    folder = base / "video" / "cam2"
    folder.mkdir(parents=True)
    mark = "--- run 0123456789abcdef from line 1"
    log = f"{mark}\n2026-11-22 10:15:03.123 I - #1 {said}\n"
    (folder / "phone.log").write_text(log, encoding="utf-8")
    (text,) = about(make_window(), monkeypatch)
    lines = [line.split(", started ")[0] for line in text.split("<br>")]
    assert f"Mi main, Mi tele: {html.escape(said)}" in lines
    assert ", started 2026-11-22 10:15:03" in text  # when it said it, to the second
    assert "Larix &lt;i&gt;: no word from PhotoFinish Camera yet" in lines
    assert not any("Side" in line for line in lines)


def test_the_corner_s_word_and_each_phone_s_line_are_shown_whole(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # A phone's four lenses, each with its status, one of them not recording: the
    # banner names it and each lens's line wraps. Each is as high as its text at its
    # width -- not cut to what it had before its text grew, as a splitter's part
    # leaves a wrapped label.
    made = []
    for n, lens in enumerate(("main", "telephoto", "ultrawide", "front"), start=1):
        camera: dict[str, Any] = {"id": f"cam{n}", "name": f"Mi 17 {lens}"}
        camera |= {"lens": lens, "connection": "rtmp", "phone": "cam1"}
        made.append(camera | {"settings": {"port": 1999 + n, "path": f"live/cam{n}"}})
    session.save({**session.DEFAULTS, "cameras": made})
    now = time.time_ns() // 1_000_000
    status: dict[str, Any] = {"battery": "47", "charging": "0", "temp": "41.5"}
    status |= {"thermal": "3"}
    status |= {"wifi": "-72", "saver": "1", "dropped": "1234", "free": "25000"}
    status |= {"at_ms": now, "heard_ms": now}
    for n in range(1, 4):
        beating(base, f"cam{n}", phone=status)
    beating(base, "cam4", state="connecting", phone=status)
    win = make_window()
    win.resize(100, 100)  # as small as it goes: none of it pressed under the rest
    win.show()
    win.poll()
    QApplication.processEvents()
    assert win.recording_banner.text().startswith("NOT RECORDING")
    for label in (win.recording_banner, win.phones):
        assert label.isVisible()
        assert label.height() >= label.heightForWidth(label.width())
    for button in win.findChildren(QPushButton):
        if button.isVisible():
            assert button.height() >= button.minimumSizeHint().height(), button.text()


def test_the_camera_list_wraps_its_lines_with_no_bar_to_scroll_them_sideways(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # Lines that wrap: at some widths Qt lays a wrapped line out a pixel or two wider
    # than the list, and a bar to scroll it sideways takes a line's height from a
    # list that shows few. None, whatever width the column is dragged to.
    long = "a camera named at length, as a referee may name one at a race"
    made = [{**CAMERA, "id": f"cam{n}", "name": f"{long} {long} {n}"} for n in range(6)]
    session.save({**session.DEFAULTS, "cameras": made})
    win = make_window()
    win.resize(2400, 100)  # as low as it goes: the list shows a line or two
    win.show()
    columns = cast(QSplitter, win.centralWidget())
    listed = win.camera_list
    sideways = []
    for right in range(500, 700, 2):
        columns.setSizes([2400 - right, right])
        QApplication.processEvents()
        assert listed.verticalScrollBar().isVisible()
        sideways.append(listed.horizontalScrollBar().isVisible())
    assert not any(sideways)


def test_the_files_are_named_on_their_buttons_the_number_left_room_beside_them(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # A race's files deep in folders: each button names its file, the path in its
    # tip -- written out, the output's would leave the number typed beside it no
    # room, and the input's push the window past the screen.
    deep = base / "races" / "2026-11-22 the race of the day, its long name" / "files"
    deep.mkdir(parents=True)
    results, out = deep / "results.txt", deep / "output_video.txt"
    results.write_text("7#20389 11:35:29.500#nextLap#\n")
    session.save({**session.DEFAULTS, "input": str(results), "output": str(out)})
    win = make_window()
    assert win.input_button.text() == "Input: results.txt"
    assert win.input_button.toolTip() == str(results)
    assert win.output_button.text() == "Output: output_video.txt"
    assert win.output_button.toolTip() == str(out)
    win.resize(100, 100)  # as narrow as it goes
    win.show()
    QApplication.processEvents()
    hint = win.number.placeholderText()
    assert win.number.width() > win.number.fontMetrics().horizontalAdvance(hint)


def test_about_says_the_phone_s_newest_start_whichever_lens_s_log_holds_it(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The main lens no longer recorded when the app was updated: its log holds the
    # old start, the telephoto's the new one. The newest is the app at work -- the
    # log written last, whatever its lines' times say: this computer's local ones,
    # the hour the clocks go back said twice.
    lens: dict[str, Any] = {"connection": "rtmp", "phone": "cam1"}
    main = {**lens, "id": "cam1", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam1"}
    tele = {**lens, "id": "cam2", "name": "Mi tele", "lens": "telephoto"}
    tele["settings"] = {"port": 2000, "path": "live/cam2"}
    session.save({**session.DEFAULTS, "cameras": [main, tele]})
    app = "PhotoFinish Camera {} on Xiaomi 25113PN0EC, Android 16 (API 36)"
    for camera_id, run, when, version_said, written in (
        ("cam1", "0123456789abcdef", "2026-10-25 02:40:00.000", "0.12.0", 1_000_000),
        ("cam2", "fedcba9876543210", "2026-10-25 02:10:00.000", "0.13.1", 2_000_000),
    ):
        folder = base / "video" / camera_id
        folder.mkdir(parents=True)
        line = f"--- run {run} from line 1\n{when} I - #1 {app.format(version_said)}\n"
        (folder / "phone.log").write_text(line, encoding="utf-8")
        os.utime(folder / "phone.log", (written, written))
    (text,) = about(make_window(), monkeypatch)
    lines = [line.split(", started ")[0] for line in text.split("<br>")]
    assert f"Mi main, Mi tele: {app.format('0.13.1')}" in lines


def test_help_opens_from_the_keyboard_with_alt_h(win: mw.MainWindow) -> None:
    # Alt alone hands the menu bar no keys: Alt+H, its mnemonic, still opens Help --
    # but on macOS, whose menu bar is the system's and has no mnemonics.
    menus = win.menuBar().findChildren(QMenu)
    (help_menu,) = [menu for menu in menus if menu.title().replace("&", "") == "Help"]
    assert help_menu.title() == "&Help"
    if sys.platform != "darwin":
        assert QKeySequence.mnemonic(help_menu.title()) == QKeySequence("Alt+H")


def test_alt_pressed_alone_leaves_the_arrows_to_the_video(
    make_window: Callable[[], mw.MainWindow],
) -> None:
    # Windows' style lets Alt pressed alone hand the keys to the menu bar: the arrows
    # would walk its menus then, not step the video. Not this window's menu bar.
    hint = QStyle.StyleHint.SH_MenuBar_AltKeyNavigation
    app = cast(QApplication, QApplication.instance())
    kept = app.style().name()
    app.setStyle("Windows")
    try:
        assert app.style().styleHint(hint)  # as Windows has it
        bar = make_window().menuBar()
        assert not bar.style().styleHint(hint, None, bar)
    finally:
        app.setStyle(kept)


def test_about_says_a_phone_whose_log_no_longer_holds_its_app_s_start(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Days of a phone's log since the app started: its start in no file kept now.
    # The phone has been heard: not "no word".
    phone = {**CAMERA, "connection": "rtmp", "settings": {"port": 1999, "path": "x"}}
    session.save({**session.DEFAULTS, "cameras": [phone]})
    folder = base / "video" / "cam1"
    folder.mkdir(parents=True)
    kept = "--- run 0123456789abcdef from line 90000\n"
    (folder / "phone.log").write_text(kept, encoding="utf-8")
    (text,) = about(make_window(), monkeypatch)
    assert f"Side: {html.escape(mw.NO_START)}" in text.split("<br>")


def test_a_camera_s_line_is_whole_in_its_tip_a_word_too_long_cut_in_the_list(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # A line wraps at spaces only, and the list scrolls no way but down: an address
    # wider than a narrow list is cut there, and read whole in the line's tip.
    path = "live/" + "a-path-typed-at-length-for-a-phone" * 2
    camera = {**CAMERA, "connection": "rtmp", "settings": {"port": 1999, "path": path}}
    session.save({**session.DEFAULTS, "cameras": [camera]})
    beating(base, state="connecting", detail=f"waiting for rtmp://10.0.0.5:1999/{path}")
    win = make_window()
    item = win.cameras["cam1"].item
    assert path in item.text()
    assert item.toolTip() == item.text()


def test_the_lists_stay_put_while_a_phone_s_line_wraps_to_fewer_lines(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # Its readings shorter a poll later -- no frames dropped in the last minute --,
    # the phone's line wraps to fewer lines: the lists below stay where the referee
    # is about to click.
    phone = {**CAMERA, "connection": "rtmp", "settings": {"port": 1999, "path": "x"}}
    session.save({**session.DEFAULTS, "cameras": [phone]})
    now = time.time_ns() // 1_000_000
    full: dict[str, Any] = {"battery": "47", "temp": "41.5", "thermal": "3"}
    full |= {"wifi": "-72", "saver": "1", "dropped": "1234", "free": "25000"}
    beating(base, phone=full | {"at_ms": now, "heard_ms": now})
    win = make_window()
    win.resize(100, 100)
    win.show()
    win.poll()
    QApplication.processEvents()
    lists = win.camera_list.mapTo(win, win.camera_list.rect().topLeft()).y()
    beating(base, phone={"battery": "47", "at_ms": now, "heard_ms": now})
    win.poll()
    QApplication.processEvents()
    assert win.camera_list.mapTo(win, win.camera_list.rect().topLeft()).y() == lists


def test_about_says_a_phone_whose_log_cannot_be_read(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phone = {**CAMERA, "connection": "rtmp", "settings": {"port": 1999, "path": "x"}}
    session.save({**session.DEFAULTS, "cameras": [phone]})
    (base / "video" / "cam1" / "phone.log").mkdir(parents=True)  # not to be read
    (text,) = about(make_window(), monkeypatch)
    (line,) = [line for line in text.split("<br>") if line.startswith("Side: ")]
    assert line.startswith("Side: its log cannot be read: ")


def test_the_lists_stay_put_when_the_corner_turns_green_again(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # Two cameras lost, the corner names them in red; back, it says RECORDING in
    # green: its colour given after its text, the lists below stay where they were.
    made = [{**CAMERA, "id": f"cam{n}", "name": f"Side {n}"} for n in (1, 2)]
    session.save({**session.DEFAULTS, "cameras": made})
    for n in (1, 2):
        beating(base, f"cam{n}", state="connecting", detail="waiting")
    win = make_window()
    win.resize(100, 100)
    win.show()
    win.poll()
    QApplication.processEvents()
    assert win.recording_banner.text().startswith("NOT RECORDING")
    lists = win.camera_list.mapTo(win, win.camera_list.rect().topLeft()).y()
    for n in (1, 2):
        beating(base, f"cam{n}")
    win.poll()
    QApplication.processEvents()
    assert win.recording_banner.text() == "RECORDING"
    assert win.camera_list.mapTo(win, win.camera_list.rect().topLeft()).y() == lists


def test_about_takes_the_run_at_work_from_a_lens_recorded_now(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The clock set back after the tele was last recorded: its log's time is later
    # than the main's, whose recorder runs now and whose log holds the app at work.
    lens: dict[str, Any] = {"connection": "rtmp", "phone": "cam1"}
    main = {**lens, "id": "cam1", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam1"}
    tele = {**lens, "id": "cam2", "name": "Mi tele", "lens": "telephoto"}
    tele["settings"] = {"port": 2000, "path": "live/cam2"}
    tele["record"] = False  # no longer recorded
    session.save({**session.DEFAULTS, "cameras": [main, tele]})
    app = "PhotoFinish Camera {} on Xiaomi 25113PN0EC, Android 16 (API 36)"
    for camera_id, run, version_said, written in (
        ("cam1", "fedcba9876543210", "0.13.1", 1_000_000),
        ("cam2", "0123456789abcdef", "0.12.0", 2_000_000),
    ):
        folder = base / "video" / camera_id
        folder.mkdir(parents=True, exist_ok=True)
        start = f"2026-11-22 09:00:00.000 I - #1 {app.format(version_said)}"
        log = folder / "phone.log"
        log.write_text(f"--- run {run} from line 1\n{start}\n", encoding="utf-8")
        os.utime(log, (written, written))
    beating(base, "cam1")  # the main's recorder runs
    win = make_window()
    win.poll()
    (text,) = about(win, monkeypatch)
    lines = [line.split(", started ")[0] for line in text.split("<br>")]
    assert f"Mi main, Mi tele: {app.format('0.13.1')}" in lines


def test_about_takes_the_run_at_work_from_a_lens_streaming_not_one_waiting(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Both lenses' recorders run; the tele's waits for the phone, its log's last run
    # an older one, its time later with the clock set back. The main streams now.
    lens: dict[str, Any] = {"connection": "rtmp", "phone": "cam1"}
    main = {**lens, "id": "cam1", "name": "Mi main", "lens": "main"}
    main["settings"] = {"port": 1999, "path": "live/cam1"}
    tele = {**lens, "id": "cam2", "name": "Mi tele", "lens": "telephoto"}
    tele["settings"] = {"port": 2000, "path": "live/cam2"}
    session.save({**session.DEFAULTS, "cameras": [main, tele]})
    app = "PhotoFinish Camera {} on Xiaomi 25113PN0EC, Android 16 (API 36)"
    for camera_id, run, version_said, written in (
        ("cam1", "fedcba9876543210", "0.13.1", 1_000_000),
        ("cam2", "0123456789abcdef", "0.12.0", 2_000_000),
    ):
        folder = base / "video" / camera_id
        folder.mkdir(parents=True, exist_ok=True)
        start = f"2026-11-22 09:00:00.000 I - #1 {app.format(version_said)}"
        log = folder / "phone.log"
        log.write_text(f"--- run {run} from line 1\n{start}\n", encoding="utf-8")
        os.utime(log, (written, written))
    beating(base, "cam1")
    beating(base, "cam2", state="connecting", detail="waiting for the phone")
    win = make_window()
    win.poll()
    (text,) = about(win, monkeypatch)
    lines = [line.split(", started ")[0] for line in text.split("<br>")]
    assert f"Mi main, Mi tele: {app.format('0.13.1')}" in lines


def test_the_window_fits_a_full_hd_screen_a_phone_of_four_lenses_none_recording(
    base: Path, make_window: Callable[[], mw.MainWindow]
) -> None:
    # The least the window may be, with the corner naming four lenses lost and each
    # lens's line of its phone's readings wrapped: within 1920x1080, room left for
    # the system's bars and the window's frame -- the lists lowest, two lines each,
    # and scrolled.
    made = []
    for n, lens in enumerate(("main", "telephoto", "ultrawide", "front"), start=1):
        camera: dict[str, Any] = {"id": f"cam{n}", "name": f"Mi 17 {lens}"}
        camera |= {"lens": lens, "connection": "rtmp", "phone": "cam1"}
        made.append(camera | {"settings": {"port": 1999 + n, "path": f"live/cam{n}"}})
    session.save({**session.DEFAULTS, "cameras": made})
    now = time.time_ns() // 1_000_000
    status: dict[str, Any] = {"battery": "47", "charging": "0", "temp": "41.5"}
    status |= {"thermal": "3", "wifi": "-72", "saver": "1", "dropped": "1234"}
    status |= {"free": "25000", "unsent_ms": "93000", "at_ms": now, "heard_ms": now}
    for n in range(1, 5):
        beating(base, f"cam{n}", state="connecting", detail="waiting", phone=status)
    win = make_window()
    win.resize(100, 100)
    win.show()
    win.poll()
    QApplication.processEvents()
    assert win.recording_banner.text().count("<br>") == 4  # each lens named
    assert win.minimumWidth() <= 1920 - 16  # a window's frame
    # A menu bar with a notch, a Dock, a title bar: macOS's, the most of them.
    assert win.minimumHeight() <= 1080 - 37 - 80 - 28


def test_the_window_opens_as_large_as_it_did_within_the_screen_s_room(
    make_window: Callable[[], mw.MainWindow], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Its lists may be lower than they were: opened at its least, it would open
    # smaller than before. A smaller screen -- 1920x1200 at 125 %, its taskbar --
    # bounds it, its title bar left room for.
    room = {"screen": QRect(0, 0, 1920, 1040)}
    monkeypatch.setattr(QScreen, "availableGeometry", lambda self: room["screen"])
    win = make_window()
    assert (win.width(), win.height()) == (1660, 900)
    room["screen"] = QRect(0, 0, 1536, 912)
    win = make_window()
    assert win.height() <= 912 - 40
