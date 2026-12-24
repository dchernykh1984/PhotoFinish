"""The window's widgets on their own."""

from __future__ import annotations

import threading
from pathlib import Path

import av
import numpy as np
import pytest
import segno
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from app import cameras
from app.recorder.segments import SegmentWriter
from app.recorder.testcam import render
from app.widgets import camera_dialog
from app.widgets.camera_dialog import CameraDialog, qr_pixmap
from app.widgets.camera_view import CameraView
from app.widgets.decode_worker import DecodeWorker, to_qimage
from app.widgets.timeline import LEAST_VIEW_MS, Timeline
from tests.conftest import wait_until

START = 1_761_716_129_587


def test_the_dialog_gives_each_connection_its_settings() -> None:
    dialog = CameraDialog(None, "cam3", ["FaceTime HD Camera", "USB Camera"])
    dialog.connection.setCurrentIndex(dialog.connection.findData("usb"))
    dialog.device.setCurrentText("USB Camera")
    camera = dialog.camera()
    assert camera["connection"] == "usb"
    assert camera["settings"] == {
        "device": "USB Camera",
        "width": 1280,
        "height": 720,
        "fps": 30,
    }
    assert "preset" not in camera
    dialog.connection.setCurrentIndex(dialog.connection.findData("rtsp"))
    dialog.url.setText("rtsp://10.0.0.2/live")
    assert dialog.camera()["settings"] == {
        "url": "rtsp://10.0.0.2/live",
        "transport": "tcp",
    }
    dialog.connection.setCurrentIndex(dialog.connection.findData("rtmp"))
    dialog.path.setText("live/phone")
    assert dialog.camera()["settings"] == {"port": 1935, "path": "live/phone"}
    assert dialog.address.text().endswith(":1935/live/phone")


def test_the_dialog_looks_this_computer_up_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looked: list[str] = []

    def here() -> str:
        looked.append("10.0.0.5")
        return looked[-1]

    monkeypatch.setattr(cameras, "this_computer", here)
    dialog = CameraDialog(None, "cam1", [])
    for typed in ("live/a", "live/ab", "live/abc"):
        dialog.path.setText(typed)
    assert dialog.address.text() == "rtmp://10.0.0.5:1935/live/abc"
    assert len(looked) == 1


def test_the_dialog_shows_the_address_as_a_qr_code_for_the_phone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    dialog = CameraDialog(None, "cam1", [])
    shown = dialog.qr.pixmap().toImage()
    assert not shown.isNull()
    assert shown == qr_pixmap("rtmp://10.0.0.5:1935/live/cam1").toImage()
    assert not segno.make_qr(dialog.address.text()).is_micro
    dialog.path.setText("/bad")  # no address: no code to scan
    assert dialog.qr.pixmap().isNull()


def test_h265_chosen_goes_into_the_code_and_the_camera(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    dialog = CameraDialog(None, "cam1", [])
    assert dialog.codec.currentData() == "h264"  # the default
    assert "codec" not in dialog.camera()["settings"]
    dialog.codec.setCurrentIndex(dialog.codec.findData("h265"))
    assert dialog.address.text() == "rtmp://10.0.0.5:1935/live/cam1\ncodec h265"
    assert dialog.camera()["settings"]["codec"] == "h265"


def test_the_qr_code_is_drawn_again_only_when_the_address_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    drawn: list[str] = []

    def draw(text: str) -> QPixmap:
        drawn.append(text)
        return qr_pixmap(text)

    monkeypatch.setattr(camera_dialog, "qr_pixmap", draw)
    dialog = CameraDialog(None, "cam1", [])
    QTest.keyClicks(dialog.name, " at the line")
    assert drawn == ["rtmp://10.0.0.5:1935/live/cam1"]
    dialog.port.setValue(1940)
    assert drawn[-1] == "rtmp://10.0.0.5:1940/live/cam1"


def test_a_second_phone_gets_a_port_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    line = {"id": "cam1", "name": "Line", "connection": "rtmp", "settings": {}}
    dialog = CameraDialog(None, "cam2", [], [line])
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert dialog.camera()["settings"] == {"port": 1936, "path": "live/cam2"}
    assert dialog.address.text() == "rtmp://10.0.0.5:1936/live/cam2"
    assert ok.isEnabled()
    dialog.port.setValue(1935)
    assert "port 1935 is also Line's: each phone needs its own" in (
        dialog.problems.text()
    )
    assert not ok.isEnabled()


def test_a_phone_with_several_lenses_is_a_camera_each_on_a_port_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    line = {"id": "cam1", "name": "Line", "connection": "rtmp", "settings": {}}
    dialog = CameraDialog(None, "cam2", [], [line], ["cam3", "cam4", "cam5"])
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    dialog.name.setText("Finish")
    assert dialog._lenses() == ["main"]  # the default: one camera, as before
    dialog.lenses["telephoto"].setChecked(True)
    dialog.lenses["front"].setChecked(True)
    made = [(c["id"], c["name"], c["settings"]) for c in dialog.cameras()]
    assert made == [
        ("cam2", "Finish main", {"port": 1936, "path": "live/cam2"}),
        ("cam3", "Finish telephoto", {"port": 1937, "path": "live/cam3"}),  # 1935: Line
        ("cam4", "Finish front", {"port": 1938, "path": "live/cam4"}),
    ]
    # Each notes its lens and its phone (007, FR-012): the same for the three, and
    # not another phone's that gets cam2 once this one's are gone.
    noted = [(c["lens"], c["phone"]) for c in dialog.cameras()]
    phone = noted[0][1]
    assert noted == [("main", phone), ("telephoto", phone), ("front", phone)]
    assert phone.startswith("cam2-")
    again = CameraDialog(None, "cam2", [], [line], ["cam3", "cam4", "cam5"])
    again.lenses["front"].setChecked(True)
    assert again.cameras()[0]["phone"] != phone
    code = (
        "main rtmp://10.0.0.5:1936/live/cam2\n"
        "telephoto rtmp://10.0.0.5:1937/live/cam3\n"
        "front rtmp://10.0.0.5:1938/live/cam4"
    )
    assert dialog.address.text() == code
    assert dialog.qr.pixmap().toImage() == qr_pixmap(code).toImage()
    assert ok.isEnabled()
    for lens in dialog.lenses.values():
        lens.setChecked(False)
    assert "no lens ticked" in dialog.problems.text()
    assert not ok.isEnabled()
    assert dialog.qr.pixmap().isNull()
    dialog.lenses["telephoto"].setChecked(True)  # a lens alone: one camera, its line
    assert [c["name"] for c in dialog.cameras()] == ["Finish"]
    # Typed into PhotoFinish Camera, an address alone would stream its main lens.
    assert dialog.address.text() == "telephoto rtmp://10.0.0.5:1936/live/cam2"
    dialog.connection.setCurrentIndex(dialog.connection.findData("test"))
    dialog.lenses["main"].setChecked(True)
    assert len(dialog.cameras()) == 1  # lenses are a phone's
    assert ok.isEnabled()
    alone = CameraDialog(None, "cam2", [], [line])  # no spare ids given
    alone.lenses["front"].setChecked(True)
    assert "free camera ids" in alone.problems.text()
    assert not alone.buttons.button(alone.buttons.StandardButton.Ok).isEnabled()


def test_a_phones_lenses_go_main_and_telephoto_first_the_phone_leaving_out_the_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    dialog = CameraDialog(None, "cam1", [], [], ["cam2", "cam3", "cam4"])
    for box in dialog.lenses.values():
        box.setChecked(True)
    # The code's order: a phone that cannot stream four drops the front first, the
    # ultra-wide next, and keeps the two the dialog advises (004, FR-005).
    lenses = [c["lens"] for c in dialog.cameras()]
    assert lenses == ["main", "telephoto", "ultrawide", "front"]


def test_the_front_beside_a_back_lens_is_advised_whatever_the_size_chosen_on_the_phone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Android promises a camera beside another up to 1920x1440 only, at no set rate:
    # the size is chosen on the phone, so the dialog says it whatever the size.
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    dialog = CameraDialog(None, "cam1", [], [], ["cam2", "cam3", "cam4"])
    advice = dialog._rows["advice"]
    dialog.lenses["front"].setChecked(True)  # Main and Front
    assert dialog.form.isRowVisible(advice)
    assert "1920x1440" in dialog.advice.text()
    assert "says it runs them together" in dialog.advice.text()  # concurrent, or not
    assert "Main and Telephoto" not in dialog.advice.text()  # two lenses: promised
    assert dialog.buttons.button(dialog.buttons.StandardButton.Ok).isEnabled()
    dialog.lenses["main"].setChecked(False)  # the front alone: no camera beside it
    assert not dialog.form.isRowVisible(advice)
    dialog.lenses["telephoto"].setChecked(True)  # any back lens beside it
    assert dialog.form.isRowVisible(advice)
    assert "1920x1440" in dialog.advice.text()


def test_the_advice_and_the_qr_code_are_shown_whole_however_small_the_dialog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Four lenses ticked: the advice wraps over lines, the code holds four. A screen
    # that cannot show the dialog at its size gives it its least, which must still
    # hold both: the code cut would not scan.
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    dialog = CameraDialog(None, "cam1", [], [], ["cam2", "cam3", "cam4"])
    for tick in dialog.lenses.values():
        tick.setChecked(True)
    dialog.show()
    dialog.resize(100, 100)  # as small as it goes
    QApplication.processEvents()
    advice = dialog.advice
    assert advice.height() >= advice.heightForWidth(advice.width())
    assert dialog.qr.height() >= dialog.qr.pixmap().height()
    dialog.close()


def test_more_than_two_lenses_are_advised_against_main_and_telephoto_advised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    dialog = CameraDialog(None, "cam1", [], [], ["cam2", "cam3", "cam4"])
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    advice = dialog._rows["advice"]
    dialog.lenses["telephoto"].setChecked(True)  # the two advised: nothing said
    assert not dialog.form.isRowVisible(advice)
    dialog.lenses["ultrawide"].setChecked(True)
    dialog.lenses["front"].setChecked(True)  # the Xiaomi 17 Ultra's four: none streamed
    assert dialog.form.isRowVisible(advice)
    assert "Main and Telephoto are advised" in dialog.advice.text()
    assert "1920x1440" in dialog.advice.text()  # the front among them: both said
    assert ok.isEnabled()  # the referee's choice: said, not refused
    dialog.connection.setCurrentIndex(dialog.connection.findData("test"))
    assert not dialog.form.isRowVisible(advice)  # lenses are a phone's
    dialog.connection.setCurrentIndex(dialog.connection.findData("rtmp"))
    dialog.lenses["front"].setChecked(False)
    dialog.lenses["ultrawide"].setChecked(False)
    assert not dialog.form.isRowVisible(advice)


def test_a_port_another_phone_has_shows_no_address_to_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cameras, "this_computer", lambda: "10.0.0.5")
    line = {"id": "cam1", "name": "Line", "connection": "rtmp", "settings": {}}
    dialog = CameraDialog(None, "cam2", [], [line])
    assert not dialog.qr.pixmap().isNull()
    dialog.port.setValue(1935)  # Line's: a phone scanning it would stream to Line
    assert dialog.address.text() == ""
    assert dialog.qr.pixmap().isNull()


def test_a_computer_with_no_network_address_shows_the_code_once_it_joins_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    here = ["127.0.0.1"]  # no network yet
    looked: list[str] = []

    def this_computer() -> str:
        looked.append(here[0])
        return here[0]

    monkeypatch.setattr(cameras, "this_computer", this_computer)
    dialog = CameraDialog(None, "cam1", [])
    assert dialog.qr.pixmap().isNull()  # a phone scanning it would stream to itself
    assert "network" in dialog.address.text()
    assert dialog._network.isActive()  # looked for again on its own
    QTest.keyClicks(dialog.name, "abc")
    assert len(looked) == 1  # not at every key, which would wait for the lookup
    here[0] = "10.0.0.5"  # the referee joins the race Wi-Fi, the dialog still open
    lookup = threading.current_thread()
    looked_on: list[threading.Thread] = []

    def look_on_a_thread() -> str:
        looked_on.append(threading.current_thread())
        return here[0]

    monkeypatch.setattr(cameras, "this_computer", look_on_a_thread)
    dialog._look_for_network()  # what the timer does
    wait_until(lambda: dialog.address.text() == "rtmp://10.0.0.5:1935/live/cam1")
    assert looked_on and looked_on[0] is not lookup  # off the window's thread
    assert not dialog.qr.pixmap().isNull()
    assert not dialog._network.isActive()


def test_a_closed_dialog_looks_for_a_network_no_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looked: list[str] = []

    def no_network() -> str:
        looked.append("127.0.0.1")
        return "127.0.0.1"

    monkeypatch.setattr(cameras, "this_computer", no_network)
    dialog = CameraDialog(None, "cam1", [])
    assert dialog._network.isActive()
    dialog.reject()  # cancelled: the window keeps the dialog, but not its polling
    assert not dialog._network.isActive()
    dialog._look_for_network()  # a tick already under way
    assert len(looked) == 1


def test_the_dialog_keeps_ok_off_while_the_camera_cannot_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dialog = CameraDialog(None, "cam1", [])
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert dialog.camera()["name"] == "Camera 1"
    # The phone's streaming app first, its address ready to type in.
    assert dialog.connection.currentText().startswith("Phone streaming app")
    assert dialog.camera()["settings"] == {"port": 1935, "path": "live/cam1"}
    assert ok.isEnabled()
    dialog.connection.setCurrentIndex(dialog.connection.findData("usb"))
    assert not ok.isEnabled()  # no camera named
    assert "name is missing" in dialog.problems.text()
    dialog.connection.setCurrentIndex(dialog.connection.findData("rtmp"))
    dialog.path.setText("/bad")
    assert dialog.address.text() == ""
    assert not ok.isEnabled()
    dialog.connection.setCurrentIndex(dialog.connection.findData("test"))
    assert dialog.camera()["settings"]["scene"] == "bar"
    dialog.connection.setCurrentIndex(dialog.connection.findData("file"))
    picked = str(Path.cwd().parent / "videos" / "race.mp4")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (picked, ""))
    dialog._choose_file()
    assert dialog.camera()["settings"] == {"path": "../videos/race.mp4"}
    assert dialog.camera()["record"] is False  # a camera's own file, after the race
    dialog.live.setChecked(True)
    assert dialog.camera()["record"] is True  # played as live, recorded
    assert ok.isEnabled()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: ("", ""))
    dialog._choose_file()
    assert dialog.file.text() == "../videos/race.mp4"
    dialog.name.setText("  ")
    assert dialog.camera()["name"] == "cam1"


def test_the_view_fits_the_frame_and_says_when_there_is_none() -> None:
    view = CameraView()
    view.resize(400, 400)
    assert view.image_rect().isNull()
    view.grab()
    view.show_image(QImage(160, 90, QImage.Format.Format_RGB888))
    rect = view.image_rect()
    assert (rect.width(), rect.height(), rect.top()) == (400, 225, 87.5)
    view.grab()
    view.show_text("Waiting")
    assert view.image.isNull()
    assert view.text == "Waiting"


def recording(timeline: Timeline, frames: int = 300) -> np.ndarray:
    moments = START + np.arange(frames, dtype=np.int64) * 33
    timeline.set_recording(moments, [(START + 1000, START + 2000)])
    return moments


def test_the_timeline_zooms_around_the_pointer_and_ticks_frames() -> None:
    timeline = Timeline()
    timeline.resize(1000, 48)
    moments = recording(timeline)
    assert timeline.view == (START, int(moments[-1]))
    middle = START + 4000
    x = timeline.x_at(middle)
    timeline.zoom(0.1, x)
    assert timeline.zoomed
    assert abs(timeline.ms_at(x) - middle) <= 1
    assert timeline.view[1] - timeline.view[0] == round((moments[-1] - START) * 0.1)
    timeline.set_position(middle)
    timeline.grab()  # frames ticked, the position marked
    timeline.zoom(0.0001, x)
    assert timeline.view[1] - timeline.view[0] == LEAST_VIEW_MS
    timeline.zoom(1e6, x)
    assert not timeline.zoomed
    assert timeline.view == (START, int(moments[-1]))


def test_a_zoomed_timeline_follows_the_newest_frame_when_live() -> None:
    timeline = Timeline()
    timeline.resize(1000, 48)
    recording(timeline, 300)
    timeline.zoom(0.5, 500)
    length = timeline.view[1] - timeline.view[0]
    moments = recording(timeline, 600)
    assert timeline.view == (int(moments[-1]) - length, int(moments[-1]))
    timeline.following = False
    before = timeline.view
    recording(timeline, 900)
    assert timeline.view == before


def test_the_wheel_zooms_and_a_click_seeks() -> None:
    timeline = Timeline()
    timeline.resize(1000, 48)
    recording(timeline)
    asked: list[int] = []
    timeline.seek.connect(asked.append)
    wheel = QWheelEvent(
        QPointF(500, 20),
        QPointF(500, 20),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(timeline, wheel)
    assert timeline.zoomed
    flat = QWheelEvent(
        QPointF(500, 20),
        QPointF(500, 20),
        QPoint(0, 0),
        QPoint(0, 0),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    view = timeline.view
    QApplication.sendEvent(timeline, flat)
    assert timeline.view == view
    QTest.mouseClick(timeline, Qt.MouseButton.RightButton, pos=QPoint(100, 20))
    assert asked == []
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=QPoint(500, 20))
    assert asked == [timeline.ms_at(500)]


def test_the_newest_request_is_decoded_and_a_bad_one_answered(tmp_path: Path) -> None:
    writer = SegmentWriter(tmp_path, fps=30)
    for k in range(10):
        writer.write(render(START + k * 33, 640, 360), START + k * 33)
    writer.close()
    (segment,) = tmp_path.glob("*-*-*.mkv")
    worker = DecodeWorker()
    answers: list[tuple[object, bool]] = []
    worker.decoded.connect(lambda tag, image: answers.append((tag, image.isNull())))
    for k in range(10):
        worker.request(segment, k * 33, k)
    wait_until(lambda: bool(answers) and answers[-1][0] == 9)
    assert answers[-1] == (9, False)
    worker.request(tmp_path / "missing.mkv", 0, "missing")
    wait_until(lambda: answers[-1][0] == "missing")
    assert answers[-1] == ("missing", True)
    no_video = tmp_path / "sound.mkv"  # no video stream: an IndexError, not OSError
    with av.open(str(no_video), "w") as container:
        stream = container.add_stream("pcm_s16le", rate=8000)
        stream.layout = "mono"
        silence = np.zeros((1, 800), np.int16)
        sound = av.AudioFrame.from_ndarray(silence, format="s16", layout="mono")
        sound.sample_rate = 8000
        for packet in [*stream.encode(sound), *stream.encode(None)]:
            container.mux(packet)
    worker.request(no_video, 0, "no video")
    wait_until(lambda: answers[-1][0] == "no video")
    assert answers[-1] == ("no video", True)
    worker.stop()


def test_rows_say_what_the_referee_must_notice() -> None:
    from app.input_follow import InputLine
    from app.output_list import OutputLine
    from app.widgets.lists import input_rows, output_rows

    taken = "15#20389 11:35:29.615#nextLap#"
    rows = input_rows(
        [InputLine(taken), InputLine("15#20389 11:35:29.500#nextLap#", taken)]
    )
    assert (rows[0].time, rows[0].warn, rows[0].note) == ("11:35:29.615", False, "")
    assert rows[1].note == f"changed; taken as {taken}"
    lines = [
        OutputLine(taken, {"input": taken}, "input"),
        OutputLine(taken, {"input": taken}, "interpolated", removed_from_input=True),
        OutputLine("7##", {"outside": True}, "outside"),
        OutputLine("8", {"added": True}, "hand"),
    ]
    notes = [(row.note, row.warn, row.time) for row in output_rows(lines)]
    assert notes == [
        ("", False, "11:35:29.615"),
        ("between two frames; removed from input", True, "11:35:29.615"),
        ("no time; found in the file", True, ""),
        ("no time; picked by hand", True, ""),
    ]


def test_the_list_marks_the_line_nearest_the_video() -> None:
    from app.widgets.lists import LinesView, Row

    view = LinesView()
    view.resize(400, 300)
    rows = [Row(str(n), "", "", "", None if n == 2 else n * 1000) for n in range(5)]
    view.show_rows([Row("x", "", "", "note", None, True), *rows])
    model = view.lines
    assert model.headerData(1, Qt.Orientation.Horizontal) == "Time"
    assert model.headerData(1, Qt.Orientation.Vertical) is None
    view.follow(2900)
    assert model.near == 4
    index = model.index(4, 0)
    assert model.data(index) == "3"
    assert model.data(index, Qt.ItemDataRole.BackgroundRole) is not None
    font = model.data(index, Qt.ItemDataRole.FontRole)
    assert isinstance(font, QFont)
    assert font.bold()
    assert model.data(model.index(0, 3), Qt.ItemDataRole.ToolTipRole) == "note"
    assert model.data(model.index(0, 0), Qt.ItemDataRole.BackgroundRole) is not None
    assert model.data(model.index(1, 0), Qt.ItemDataRole.BackgroundRole) is None
    assert model.data(model.index(1, 0), Qt.ItemDataRole.ToolTipRole) is None
    assert model.data(model.index(1, 0), Qt.ItemDataRole.EditRole) is None
    view.follow(2950)
    assert model.near == 4
    picked: list[int] = []
    view.picked.connect(picked.append)
    view._pick(model.index(0, 0))
    view._pick(model.index(2, 0))
    assert picked == [1000]
    view.show_rows([])
    view.follow(0)
    assert model.near is None
    assert model.rowCount(model.index(0, 0)) == 0


def test_a_click_on_the_picture_is_told_in_picture_coordinates() -> None:
    view = CameraView()
    view.resize(400, 400)
    clicks: list[tuple[float, float]] = []
    view.clicked.connect(clicks.append)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=QPoint(200, 200))
    assert clicks == []  # no frame
    view.show_image(QImage(160, 90, QImage.Format.Format_RGB888))
    view.show_marks(((0.5, 0.0), (0.5, 1.0)), [(0.25, 0.5)])
    view.grab()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=QPoint(100, 200))
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=QPoint(100, 20))  # off it
    QTest.mouseClick(view, Qt.MouseButton.RightButton, pos=QPoint(100, 200))
    assert clicks == [(0.25, (200 - 87.5) / 225)]
    assert view.to_widget((0.25, 0.5)) == QPointF(100, 200)


def test_zoomed_in_a_click_between_frames_picks_that_moment() -> None:
    timeline = Timeline()
    timeline.resize(1000, 48)
    recording(timeline)  # a frame every 33 ms
    sought: list[int] = []
    picked: list[int] = []
    timeline.seek.connect(sought.append)
    timeline.picked.connect(picked.append)
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=QPoint(500, 20))
    assert len(sought) == 1  # not zoomed: a click seeks
    timeline.zoom(0.0001, timeline.x_at(START + 50))
    x = round(timeline.x_at(START + 50))
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=QPoint(x, 20))
    assert picked == [timeline.ms_at(x)]
    assert START + 33 <= picked[0] <= START + 66
    assert not timeline.between_frames(START - 10)
    assert not timeline.between_frames(START + 10**6)


def test_a_click_in_a_gap_of_the_recording_seeks() -> None:
    timeline = Timeline()
    timeline.resize(1000, 48)
    before = START + np.arange(30, dtype=np.int64) * 33
    later = before + 1257  # 300 ms lost, and the recorder noted it
    hour = later + 3_600_000  # then it was down for an hour
    noted = (int(before[-1]) + 33, int(later[0]) - 33)
    timeline.set_recording(np.concatenate([before, later, hour]), [noted])
    assert not timeline.between_frames(int(later[-1]) + 1_800_000)  # wider than 1 s
    timeline.zoom(0.000001, timeline.x_at(noted[0]))
    assert not timeline.between_frames(noted[0] + 50)  # in the gap noted
    assert timeline.between_frames(START + 50)
    sought: list[int] = []
    timeline.seek.connect(sought.append)
    timeline.view = noted
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=QPoint(500, 20))
    assert len(sought) == 1


def test_the_timeline_paints_spans_far_from_its_view() -> None:
    # The last camera removed with riders marked: its recording cleared, its
    # stretches kept till the next poll, millions of pixels off -- past the ints
    # Qt draws with: the paint failed (0.14.0).
    timeline = Timeline()
    timeline.resize(1000, 48)
    recording(timeline)
    timeline.set_stretches([(START + 1000, START + 2000)])
    timeline.set_position(START + 1500)
    timeline.set_recording(np.empty(0, np.int64), [])
    timeline.grab()
    # Zoomed all the way in on four days of recording: its start as far off.
    days = 4 * 86_400_000
    timeline.set_recording(
        np.array([START, START + days], np.int64),
        [(START + 1000, START + days - 1000)],
    )
    timeline.zoom(0.0, 1000)
    assert timeline.view[1] - timeline.view[0] == LEAST_VIEW_MS
    timeline.grab()


def test_a_widget_whose_drawing_fails_leaves_no_painter_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A paint that raised kept its painter open: the window's next paints failed,
    # and Qt crashed in its backing store (0.14.0).
    painters: list[QPainter] = []

    def fails(painter: QPainter, *args: object) -> None:
        painters.append(painter)
        raise RuntimeError("drawing")

    view = CameraView()
    view.resize(200, 120)
    view.show_image(QImage(160, 90, QImage.Format.Format_RGB888))
    monkeypatch.setattr(QPainter, "drawImage", fails)
    with pytest.raises(RuntimeError):
        view.grab()
    timeline = Timeline()
    timeline.resize(200, 48)
    monkeypatch.setattr(Timeline, "_tick_frames", lambda self, painter: fails(painter))
    with pytest.raises(RuntimeError):
        timeline.grab()
    assert len(painters) == 2
    assert not any(painter.isActive() for painter in painters)


def test_the_timeline_draws_a_span_cut_at_its_side_and_none_past_it() -> None:
    timeline = Timeline()
    timeline.resize(1000, 48)
    recording(timeline)
    timeline.zoom(0.1, 500)
    start, end = timeline.view
    blue = QColor(80, 160, 255)
    timeline.set_stretches([(start - 10**7, start - 10**6)])  # wholly before it
    assert timeline.grab().toImage().pixelColor(0, 4) != blue
    timeline.set_stretches([(start - 10**7, (start + end) // 2)])
    image = timeline.grab().toImage()
    assert image.pixelColor(0, 4) == blue
    assert image.pixelColor(480, 4) == blue
    assert image.pixelColor(520, 4) != blue


def test_the_choice_follows_its_line_when_rows_move() -> None:
    from app.widgets.lists import LinesView, Row

    def rows(*keys: str) -> list[Row]:
        return [Row(k, "", "", "", None, key=k) for k in keys]

    view = LinesView()
    view.show_rows(rows("a", "b", "c"))
    view.selectRow(1)
    view.show_rows(rows("x", "a", "b", "c"))  # a line came in above
    assert view.chosen() == 2
    view.show_rows(rows("x", "a", "c"))  # the line chosen is gone
    assert view.chosen() is None


def test_the_choice_never_passes_to_another_output_line() -> None:
    from app.output_list import OutputLine
    from app.widgets.lists import LinesView, output_rows

    def made() -> list[OutputLine]:
        return [OutputLine(f"{n}#0 1:0:{n}.000#finish#", {}, "hand") for n in (1, 1, 2)]

    view = LinesView()
    lines = made()
    view.show_rows(output_rows(lines))
    view.selectRow(1)
    view.show_rows(output_rows([lines[0], lines[1], lines[2]]))
    assert view.chosen() == 1  # the twin chosen, not the one equal to it
    del lines
    view.show_rows(output_rows(made()))  # another output file: other lines
    assert view.chosen() is None


def test_the_timeline_puts_a_camera_on_the_video_time_by_its_offset() -> None:
    timeline = Timeline()
    timeline.resize(1000, 48)
    moments = START + np.arange(300, dtype=np.int64) * 33
    timeline.set_recording(moments, [], offset=-1234)
    assert (timeline.start, timeline.end) == (START - 1234, int(moments[-1]) - 1234)
    timeline.zoom(0.0001, timeline.x_at(START - 1234 + 50))
    assert timeline.between_frames(START - 1234 + 50)
    assert not timeline.between_frames(START - 1234 - 500)  # before its first frame
    timeline.grab()
    timeline.set_recording(np.empty(0, np.int64), [])  # a camera with no frame yet
    assert (timeline.start, timeline.end) == (0, 0)  # not the camera's before


@pytest.mark.parametrize("width", [640, 642, 1366])
def test_a_frame_whose_rows_are_padded_is_shown_as_it_is(width: int) -> None:
    rgb = np.zeros((50, width, 3), np.uint8)
    rgb[:, :, 0] = (np.arange(width) % 256)[None, :]  # red grows across
    rgb[:, :, 1] = (np.arange(50) * 5)[:, None]  # green grows down
    image = to_qimage(av.VideoFrame.from_ndarray(rgb, format="rgb24"))
    for y in (0, 10, 49):
        for x in (0, 100, width - 1):
            colour = image.pixelColor(x, y)
            assert (colour.red(), colour.green()) == (x % 256, y * 5)


def test_a_whole_label_gives_back_its_height_to_a_shorter_text_or_more_width() -> None:
    # Held as high as its text at its width, it is no higher once the text is short
    # again, or the label wider: QLabel gives no height for a width under its least.
    from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

    from app.widgets.whole_label import WholeLabel

    holder = QWidget()
    layout = QVBoxLayout(holder)
    label = WholeLabel()
    layout.addWidget(label)
    plain = QLabel()
    plain.setWordWrap(True)
    long = " ".join(["word"] * 60)
    label.setText(long)
    holder.resize(128, 600)
    holder.show()
    QApplication.processEvents()
    tall = label.minimumHeight()
    plain.setText(long)
    assert tall == plain.heightForWidth(label.width()) > 100
    holder.resize(1000, 600)
    QApplication.processEvents()
    assert label.minimumHeight() == plain.heightForWidth(label.width()) < tall
    label.setText("short")
    plain.setText("short")
    assert label.minimumHeight() == plain.heightForWidth(label.width())
    holder.close()


def test_a_whole_label_given_its_own_text_again_leaves_the_window_be() -> None:
    # The window says the corner's word and the phones' lines again at every poll:
    # the same text asks nothing of the window's layout, nor a height it has.
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from app.widgets.whole_label import WholeLabel

    holder = QWidget()
    label = WholeLabel()
    QVBoxLayout(holder).addWidget(label)
    label.setText(" ".join(["word"] * 60))
    holder.resize(200, 600)
    holder.show()
    QApplication.processEvents()
    held: list[int] = []
    label.setMinimumHeight = held.append  # type: ignore[method-assign]
    label.setText(label.text())
    holder.resize(200, 700)  # higher only: the text wraps as it did
    QApplication.processEvents()
    assert held == []
    holder.close()


def test_a_whole_label_is_as_high_as_its_text_in_the_font_a_style_gives_it() -> None:
    # The corner's word is given its text, then its style: 24 px, bold. Measured
    # in the font it had, it would be cut till its text changed.
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from app.widgets.whole_label import WholeLabel

    holder = QWidget()
    label = WholeLabel()
    QVBoxLayout(holder).addWidget(label)
    label.setText("NOT RECORDING<br>Side: no video since 12:00:00")
    holder.resize(800, 600)  # as wide in either font: only its height asks anew
    holder.show()
    QApplication.processEvents()
    small, wide = label.minimumHeight(), label.width()
    label.setStyleSheet("QLabel { font-size: 40px; font-weight: bold; }")
    QApplication.processEvents()
    assert label.width() == wide
    assert label.minimumHeight() == label.heightForWidth(label.width()) > small
    holder.close()


def test_a_steady_whole_label_keeps_its_height_while_its_lines_come_and_go() -> None:
    # A phone's readings wrap to two lines, then one, then two, a poll apart: the
    # lists below would move under the referee's click at each. Held at the most its
    # text took at this width; given back with another width, or once hidden.
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from app.widgets.whole_label import WholeLabel

    holder = QWidget()
    label = WholeLabel(steady=True)
    QVBoxLayout(holder).addWidget(label)
    label.setText(" ".join(["word"] * 40))
    holder.resize(300, 600)
    holder.show()
    QApplication.processEvents()
    tall = label.minimumHeight()
    label.setText("short")
    QApplication.processEvents()
    assert label.minimumHeight() == tall
    holder.resize(1200, 600)
    QApplication.processEvents()
    assert label.minimumHeight() == label.heightForWidth(label.width()) < tall
    label.hide()
    label.setText("one line")
    label.show()
    QApplication.processEvents()
    assert label.minimumHeight() == label.heightForWidth(label.width())
    holder.close()
