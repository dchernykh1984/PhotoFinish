"""The window's side of the site's upload (specs/015-site-upload, quickstart): through
the window, its output list and a stub of the site, never the network."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from app import main_window as mw
from app import output_list, session
from app import site_upload as su
from app.lines import format_line
from app.output_list import Change
from app.widgets import site as site_widgets
from tests.conftest import wait_until
from tests.test_site_upload import TOKEN, Site

URL = "https://example.org"
DEVICE = "photofinish-0123456789ab"
OTHER_TOKEN = "11111111-2222-4333-8444-555555555555"
TEN = 36_000_000  # 10:00:00.000 on the line scale
LINE = format_line("15", TEN, "finish")  # what add() writes


def taking(stream: dict[str, Any] | None = None) -> Callable[..., tuple[int, Any]]:
    """The site taking every list it is sent, and answering a read-back with
    ``stream``."""

    def answer(method: str, url: str, sent: dict[str, Any] | None) -> tuple[int, Any]:
        if method == "GET":
            return 200, stream or {"devices": []}
        assert sent is not None
        took = {"device_id": sent["device_id"], "count": len(sent["items"])}
        return 200, {**took, "client_revision": sent["client_revision"]}

    return answer


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
    stub = Site(taking())
    monkeypatch.setattr(su, "Http", lambda: stub)
    return stub


class Referee:
    """The referee's answers to the window's questions, each question kept."""

    def __init__(self) -> None:
        self.questions: list[tuple[str, str | None]] = []
        self.choose = site_widgets.YES
        self.tick = False
        self.moved = site_widgets.SAME
        self.during: Callable[[], None] | None = None  # what goes on while it waits

    def __call__(
        self, title: str, text: str, buttons: list[str], box: str | None
    ) -> tuple[str, bool]:
        self.questions.append((text, box))
        if self.during is not None:
            self.during()
        if site_widgets.SAME in buttons:
            return self.moved, False
        return self.choose, self.tick


REAL_ASK = site_widgets.ask


@pytest.fixture(autouse=True)
def asked(monkeypatch: pytest.MonkeyPatch) -> Referee:
    """Every question answered here: none ever waits on a real box in a test."""
    referee = Referee()
    monkeypatch.setattr(site_widgets, "ask", lambda parent: referee)
    return referee


def prepare(
    base: Path,
    *,
    released: bool = True,
    point: int = 0,
    priority: int = 50,
    output: str = "out.txt",
    **site: Any,
) -> su.Target:
    """The folder as a referee left it: the device id made, the session's site set."""
    (base / "data").mkdir(exist_ok=True)
    (base / "data" / "site_device.txt").write_text(DEVICE + "\n")
    target = su.Target(URL, TOKEN, point, DEVICE, output)
    section = {
        "url": URL,
        "token": TOKEN,
        "point": point,
        "priority": priority,
        "device_host": "test-computer",
        "device_path": str(base.resolve()),
        **site,
    }
    if released:
        section["released"] = target.record()
    session.save({**session.load(), "output": output, "site": section})
    return target


def add(win: mw.MainWindow, number: str = "15", ms: int = TEN) -> None:
    assert win.output is not None
    win.output.add(number, ms, "finish", Change("typed"))


def sent(win: mw.MainWindow) -> bool:
    return win.site.said.startswith("sent")


def pump(seconds: float) -> None:
    """Qt's events run for ``seconds``: what was to happen by then has."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        QApplication.processEvents()
        time.sleep(0.01)


def answer_dialog(
    monkeypatch: pytest.MonkeyPatch, **values: Any
) -> list[site_widgets.SiteDialog]:
    """The section's dialog filled and its OK pressed: ``release`` or ``new_device``
    press its Send or New device id instead."""
    shown: list[site_widgets.SiteDialog] = []

    def exec_(dialog: site_widgets.SiteDialog) -> int:
        shown.append(dialog)
        if "url" in values:
            dialog.url.setText(values["url"])
        if "token" in values:
            dialog.token.setText(values["token"])
        if "point" in values:
            dialog.point.setValue(values["point"])
        if "priority" in values:
            dialog.priority.setValue(values["priority"])
        dialog.release = bool(values.get("release"))
        dialog.new_device = bool(values.get("new_device"))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(site_widgets.SiteDialog, "exec", exec_)
    return shown


# -- nothing set ----------------------------------------------------------------


def test_with_no_site_nothing_is_sent_and_the_sidecar_is_written(
    base: Path, make_window: Callable[[], mw.MainWindow], site: Site
) -> None:
    session.save({**session.load(), "output": "out.txt"})
    win = make_window()
    add(win)
    pump(0.6)
    assert site.requests == []
    assert (base / "out.txt").read_text() == LINE + "\n"
    sidecar = (base / "out.source.txt").read_text()
    assert sidecar.startswith("device_id=photofinish-")
    assert sidecar.endswith("priority=50\nstream=crossings\npoint=0\n")
    assert win.site.label.isHidden()


# -- a correction reaches the site ----------------------------------------------


def test_a_correction_goes_up_as_the_whole_list_with_a_revision_saved_first(
    base: Path, make_window: Callable[[], mw.MainWindow], site: Site
) -> None:
    prepare(base, priority=10)
    win = make_window()
    pump(0.6)
    assert site.requests == []  # an output opened empty never empties the stream
    add(win)
    wait_until(lambda: sent(win))
    [body] = site.posts()
    assert body == {
        "competition_token": TOKEN,
        "device_id": DEVICE,
        "items": [LINE],
        "client_revision": 1,
        "priority": 10,
    }
    assert su.load_state()[0].revision == 1
    assert win.site.label.isHidden()  # sent: nothing to say in the status bar


def test_a_burst_of_corrections_is_one_upload(
    base: Path, make_window: Callable[[], mw.MainWindow], site: Site
) -> None:
    prepare(base)
    win = make_window()
    for n in range(10):
        add(win, str(n + 1), TEN + n)
    wait_until(lambda: sent(win))
    pump(0.6)
    [body] = site.posts()
    assert len(body["items"]) == 10


def test_a_journal_that_refuses_holds_no_upload_back(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare(base)
    win = make_window()
    pump(0.6)  # the opening's snapshot made: what follows is the change's own

    def held(path: Path, data: bytes) -> None:
        raise OSError("journal held")

    monkeypatch.setattr(output_list, "_append", held)
    with pytest.raises(output_list.JournalError):
        add(win)
    wait_until(lambda: sent(win))
    assert site.posts()[0]["items"] == [LINE]


def test_a_new_priority_goes_with_the_same_lines_at_a_new_revision(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    answer_dialog(monkeypatch, priority=5)
    win.site.edit()
    wait_until(lambda: len(site.posts()) == 2)
    first, second = site.posts()
    assert second["items"] == first["items"]
    assert (second["priority"], second["client_revision"]) == (5, 2)
    assert "priority=5\n" in (base / "out.source.txt").read_text()
    assert asked.questions == []  # the same target: no question


def test_an_emptied_list_goes_up_empty_and_is_kept_over_a_restart(
    base: Path, make_window: Callable[[], mw.MainWindow], site: Site
) -> None:
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    assert win.output is not None
    win.site.uploader.close()  # the network gone before the empty list goes
    win.output.remove(0)
    assert su.load_state()[0].emptied is not None  # kept at once, not at the debounce
    win.close()
    again = make_window()
    wait_until(lambda: len(site.posts()) == 2)
    assert site.posts()[-1]["items"] == []
    wait_until(lambda: su.load_state()[0].emptied is None)
    assert again.output is not None


# -- the referee's word ---------------------------------------------------------


@pytest.mark.parametrize("folder", [".", "../lists"])
def test_what_an_older_version_let_go_is_sent_after_the_update_at_every_start(
    base: Path, make_window: Callable[[], mw.MainWindow], site: Site, folder: str
) -> None:
    # It kept the output's path whole, in the session and in the referee's word: one
    # of them written anew from the folder, nothing was sent from the next start on.
    out = (base / folder / "out.txt").resolve()
    out.parent.mkdir(exist_ok=True)
    prepare(base, output=str(out))

    def start(number: str, ms: int, posts: int) -> None:
        win = make_window()
        add(win, number, ms)
        wait_until(lambda: len(site.posts()) == posts)
        win.finish.click()  # any setting writes the session
        win.close()

    start("15", TEN, 1)
    start("16", TEN + 60_000, 2)


def test_an_output_not_released_waits_and_send_releases_it(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare(base, released=False)
    win = make_window()
    add(win)
    pump(0.6)
    assert site.requests == []
    assert win.site.said == site_widgets.NOT_RELEASED
    assert not win.site.label.isHidden()
    shown = answer_dialog(monkeypatch, release=True)
    win.site.edit()
    assert shown[0].send_button.isVisibleTo(shown[0])
    wait_until(lambda: sent(win))
    assert session.load()["site"]["released"]["output"] == "out.txt"


def test_a_new_output_asks_before_it_goes_and_not_now_sends_nothing(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    prepare(base)
    win = make_window()
    (base / "day2.txt").write_text("21#0 10:00:01.000#finish#\n")
    asked.choose = site_widgets.NO
    monkeypatch.setattr(
        mw.QFileDialog, "getSaveFileName", lambda *a: (str(base / "day2.txt"), "")
    )
    win.choose_output()
    pump(0.6)
    [(text, box)] = asked.questions
    assert text.startswith("Send ") and "token 3fA9c1B2..." in text and box is None
    assert TOKEN not in text
    assert site.requests == []
    asked.choose = site_widgets.YES
    win.choose_output()
    wait_until(lambda: sent(win))
    assert site.posts()[0]["items"] == ["21#0 10:00:01.000#finish#"]


def test_an_output_chosen_but_opened_at_a_later_poll_still_asks_first(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    prepare(base)
    win = make_window()
    real = mw.OutputList
    tries: list[Path] = []

    def held_once(path: Path) -> output_list.OutputList:
        tries.append(path)
        if len(tries) == 1:
            raise OSError("held by another program")
        return real(path)

    monkeypatch.setattr(mw, "OutputList", held_once)
    monkeypatch.setattr(
        mw.QFileDialog, "getSaveFileName", lambda *a: (str(base / "day2.txt"), "")
    )
    win.choose_output()
    assert win.output is None and asked.questions == []
    win.poll()
    assert win.output is not None
    assert len(asked.questions) == 1


def test_the_output_left_takes_no_line_while_the_new_one_waits_for_the_word(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    (base / "results.txt").write_text("7#0 10:0:0.000#finish#\n")
    prepare(base)
    session.save({**session.load(), "input": "results.txt"})
    win = make_window()
    wait_until(lambda: "7#" in (base / "out.txt").read_text())
    before = (base / "out.txt").read_bytes()

    def a_crossing_comes() -> None:  # the chronometer goes on while the box is open
        with (base / "results.txt").open("a") as chronometer:
            chronometer.write("8#0 10:0:1.000#finish#\n")
        win.poll()

    asked.during = a_crossing_comes
    monkeypatch.setattr(
        mw.QFileDialog, "getSaveFileName", lambda *a: (str(base / "out2.txt"), "")
    )
    win.choose_output()
    assert (base / "out.txt").read_bytes() == before
    assert "8#" in (base / "out2.txt").read_text()


def test_a_new_token_offers_to_empty_the_old_stream_once_the_new_one_took_its_list(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    asked.tick = True
    answer_dialog(monkeypatch, token=OTHER_TOKEN)
    win.site.edit()
    [(_, box)] = asked.questions
    assert box is not None and "remove the 1 lines" in box
    wait_until(lambda: len(site.posts()) == 3)
    new, cleared = site.posts()[1], site.posts()[2]
    assert new["competition_token"] == OTHER_TOKEN and new["items"]
    assert cleared["competition_token"] == TOKEN and cleared["items"] == []
    wait_until(lambda: su.load_state()[0].clear == [])


def test_an_old_stream_the_site_will_not_empty_is_dropped_and_said(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    def answer(method: str, url: str, sent: dict[str, Any] | None) -> tuple[int, Any]:
        if (
            sent is not None
            and sent["competition_token"] == TOKEN
            and not sent["items"]
        ):
            return 403, {"detail": "The event is closed"}
        return taking()(method, url, sent)

    stub = Site(answer)
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    asked.tick = True
    said: list[str] = []
    monkeypatch.setattr(win.site, "_say", said.append)
    answer_dialog(monkeypatch, token=OTHER_TOKEN)
    win.site.edit()
    wait_until(lambda: any("not emptied" in text for text in said))
    assert su.load_state()[0].clear == []
    pump(0.2)
    assert len(stub.posts()) == 3  # tried once: dropped, not again every minute


def test_a_target_the_referee_left_is_sent_nothing_more(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    def answer(method: str, url: str, sent: dict[str, Any] | None) -> tuple[int, Any]:
        if sent is not None and sent["competition_token"] == TOKEN:
            return 401, {"detail": "Invalid competition_token"}
        return taking()(method, url, sent)

    stub = Site(answer)
    monkeypatch.setattr(su, "Http", lambda: stub)
    monkeypatch.setattr(su, "NOT_ALLOWED_S", 0.05)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: "Invalid" in win.site.said)

    def mistyped() -> int:
        return sum(1 for body in stub.posts() if body["competition_token"] == TOKEN)

    answer_dialog(monkeypatch, token=OTHER_TOKEN)  # the token corrected
    win.site.edit()
    tries = mistyped()
    wait_until(lambda: sent(win))
    pump(0.3)
    assert mistyped() == tries
    assert win.site.label.isHidden()


def test_a_clear_goes_only_once_its_revision_is_kept(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current = prepare(base)
    win = make_window()
    old = su.Target(URL, OTHER_TOKEN, 0, DEVICE, "out.txt")
    win.site.state.clear = [old.clear_record()]

    def full(state: su.State) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(su, "save_state", full)
    win.site._send_clears(current)
    assert not win.site.uploader.waiting()  # nothing handed on: the revision not kept


def test_a_clear_past_a_day_leaves_the_uploader_too(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def answer(method: str, url: str, sent: dict[str, Any] | None) -> tuple[int, Any]:
        if sent is not None and sent["competition_token"] == OTHER_TOKEN:
            return 500, b""
        return taking()(method, url, sent)

    stub = Site(answer)
    monkeypatch.setattr(su, "Http", lambda: stub)
    monkeypatch.setattr(su, "PAUSES_S", (30.0,))  # the failed clear waits its pause
    current = prepare(base)
    win = make_window()
    old = su.Target(URL, OTHER_TOKEN, 0, DEVICE, "out.txt")
    win.site.state.clear = [old.clear_record()]
    win.site._send_clears(current)
    wait_until(lambda: stub.posts() != [])
    pump(0.1)
    assert win.site.uploader.waiting()
    win.site.state.clear[0]["since"] -= su.CLEAR_FOR_S + 1
    win.site._send_clears(current)
    assert not win.site.uploader.waiting()


def test_the_target_left_is_not_tried_while_the_question_waits(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    def answer(method: str, url: str, sent: dict[str, Any] | None) -> tuple[int, Any]:
        if sent is not None and sent["competition_token"] == TOKEN:
            return 503, b""
        return taking()(method, url, sent)

    stub = Site(answer)
    monkeypatch.setattr(su, "Http", lambda: stub)
    monkeypatch.setattr(su, "PAUSES_S", (0.02,))
    monkeypatch.setattr(su, "EVERY_S", 0.02)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: "503" in win.site.said)

    def left() -> int:
        return sum(1 for body in stub.posts() if body["competition_token"] == TOKEN)

    counts: list[int] = []

    def the_box_is_open() -> None:
        counts.append(left())
        pump(0.3)
        counts.append(left())

    asked.during, asked.choose = the_box_is_open, site_widgets.NO
    answer_dialog(monkeypatch, token=OTHER_TOKEN)
    win.site.edit()
    assert counts[0] == counts[1]


def test_the_line_says_sent_again_when_the_released_target_comes_back(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    asked.choose = site_widgets.NO
    answer_dialog(monkeypatch, token=OTHER_TOKEN)
    win.site.edit()
    assert win.site.said == site_widgets.NOT_RELEASED
    answer_dialog(monkeypatch, token=TOKEN)  # back to the one the site holds
    win.site.edit()
    assert sent(win) and win.site.label.isHidden()


def test_the_line_is_cleared_when_the_site_is_set_aside(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = Site((401, {"detail": "Invalid competition_token"}))
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: "Invalid" in win.site.said)
    answer_dialog(monkeypatch, url="")
    win.site.edit()
    assert win.site.said == "" and win.site.label.isHidden()


def test_an_old_streams_removal_owed_at_a_restart_goes_at_start(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    network = {"clears": False}

    def answer(method: str, url: str, sent: dict[str, Any] | None) -> tuple[int, Any]:
        if sent is not None and not sent["items"] and not network["clears"]:
            return 503, b""
        return taking()(method, url, sent)

    stub = Site(answer)
    monkeypatch.setattr(su, "Http", lambda: stub)
    monkeypatch.setattr(su, "PAUSES_S", (30.0,))
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    asked.tick = True
    answer_dialog(monkeypatch, token=OTHER_TOKEN)
    win.site.edit()
    wait_until(lambda: any(not body["items"] for body in stub.posts()))  # it failed
    win.close()
    network["clears"] = True  # the network back, the race over: no change comes
    make_window()
    wait_until(lambda: su.load_state()[0].clear == [])
    assert stub.posts()[-1]["competition_token"] == TOKEN
    assert stub.posts()[-1]["items"] == []


def test_the_old_point_set_back_drops_its_removal_before_anything_goes(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    def finish_emptied(body: dict[str, Any]) -> bool:
        return "point_number" not in body and not body["items"]

    def answer(method: str, url: str, sent: dict[str, Any] | None) -> tuple[int, Any]:
        if sent is not None and finish_emptied(sent):
            return 503, b""  # the finish line's removal fails, and waits its pause
        return taking()(method, url, sent)

    stub = Site(answer)
    monkeypatch.setattr(su, "Http", lambda: stub)
    monkeypatch.setattr(su, "PAUSES_S", (30.0,))
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    asked.tick = True
    answer_dialog(monkeypatch, point=3)
    win.site.edit()
    wait_until(lambda: any(finish_emptied(body) for body in stub.posts()))
    said: list[str] = []
    monkeypatch.setattr(win.site, "_say", said.append)
    tries = len(stub.posts())
    answer_dialog(monkeypatch, point=0, release=True)  # the finish line set back
    win.site.edit()
    assert su.load_state()[0].clear == []
    pump(0.3)
    assert not any(finish_emptied(body) for body in stub.posts()[tries:])
    assert any("sent to again" in text for text in said)


def test_a_removal_ticked_with_not_now_waits_for_the_send(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    asked.tick, asked.choose = True, site_widgets.NO
    answer_dialog(monkeypatch, token=OTHER_TOKEN)
    win.site.edit()
    assert len(su.load_state()[0].clear) == 1  # kept, though nothing goes yet
    answer_dialog(monkeypatch, release=True)  # Site..., Send
    win.site.edit()
    wait_until(lambda: su.load_state()[0].clear == [])
    new, cleared = site.posts()[-2:]
    assert new["competition_token"] == OTHER_TOKEN and new["items"]
    assert cleared["competition_token"] == TOKEN and cleared["items"] == []


def test_no_removal_of_the_stream_asked_about_goes_while_the_question_waits(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    network = {"clears": False}

    def finish_emptied(body: dict[str, Any]) -> bool:
        return "point_number" not in body and not body["items"]

    def answer(method: str, url: str, sent: dict[str, Any] | None) -> tuple[int, Any]:
        if sent is not None and finish_emptied(sent) and not network["clears"]:
            return 503, b""
        return taking()(method, url, sent)

    stub = Site(answer)
    monkeypatch.setattr(su, "Http", lambda: stub)
    monkeypatch.setattr(su, "PAUSES_S", (0.05,))
    monkeypatch.setattr(su, "EVERY_S", 0.05)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    asked.tick = True
    answer_dialog(monkeypatch, point=3)
    win.site.edit()
    wait_until(lambda: any(finish_emptied(body) for body in stub.posts()))
    counts: list[int] = []

    def the_box_is_open() -> None:
        network["clears"] = True  # the network back while the box waits
        counts.append(sum(map(finish_emptied, stub.posts())))
        pump(0.3)
        counts.append(sum(map(finish_emptied, stub.posts())))

    asked.during, asked.tick = the_box_is_open, False
    answer_dialog(monkeypatch, point=0)  # the finish line set back: it asks
    win.site.edit()
    assert counts[0] == counts[1]


def test_a_new_output_under_the_same_stream_offers_no_removal(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    monkeypatch.setattr(
        mw.QFileDialog, "getSaveFileName", lambda *a: (str(base / "day2.txt"), "")
    )
    win.choose_output()
    [(_, box)] = asked.questions
    assert box is None


# -- the answers ----------------------------------------------------------------


def test_a_conflict_reads_the_revision_back_and_the_list_goes_past_it(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = {"devices": [{"device_id": DEVICE, "client_revision": 120}]}
    stub = Site((409, {}), taking(stream))
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    revisions = [body["client_revision"] for body in stub.posts()]
    assert revisions == [1, 121]
    assert su.load_state()[0].revision == 121


def test_a_second_conflict_soon_stops_sending_and_a_new_device_id_sends_again(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    stream = {"devices": [{"device_id": DEVICE, "client_revision": 120}]}
    stub = Site((409, {}), (200, stream), (409, {}), taking(stream))
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: win.site.stopped)
    assert win.site.said == site_widgets.STOPPED
    shown = answer_dialog(monkeypatch, new_device=True)
    win.site.edit()
    assert shown[0].device_button.isVisibleTo(shown[0])
    wait_until(lambda: sent(win))
    assert win.site.device != DEVICE and not win.site.stopped
    assert stub.posts()[-1]["device_id"] == win.site.device
    assert (base / "data" / "site_device.txt").read_text().strip() == win.site.device


def test_sending_stopped_stays_stopped_over_a_restart(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = {"devices": [{"device_id": DEVICE, "client_revision": 120}]}
    stub = Site((409, {}), (200, stream), (409, {}), taking(stream))
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: win.site.stopped)
    win.close()
    tries = len(stub.requests)
    again = make_window()
    assert again.site.stopped and again.site.said == site_widgets.STOPPED
    add(again, "16", TEN + 5)
    pump(0.6)
    assert len(stub.requests) == tries


def test_not_now_for_a_new_device_id_is_asked_once(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    prepare(base)
    win = make_window()
    asked.choose = site_widgets.NO
    answer_dialog(monkeypatch, new_device=True)
    win.site.edit()
    assert len(asked.questions) == 1
    assert win.site.said == site_widgets.NOT_RELEASED


def test_a_refused_list_is_said_and_waits_for_a_change(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = Site(
        (400, {"detail": "An item is too long (max 2000 characters)"}), taking()
    )
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: win.site.said.startswith("refused"))
    assert "too long" in win.site.said and not win.site.label.isHidden()
    win.site.send()
    pump(0.3)
    assert len(stub.posts()) == 1  # the same list is not sent again
    add(win, "16", TEN + 5)
    wait_until(lambda: sent(win))


def test_a_refused_list_still_says_why_after_a_restart(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = Site((422, {"detail": "Too many items"}))
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: win.site.said.startswith("refused"))
    win.close()
    again = make_window()
    assert again.site.said == "refused: Too many items"
    assert not again.site.label.isHidden()


def test_the_sections_ok_tries_a_refused_list_once_more(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = Site((422, {"detail": "Too many items"}), taking())
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: win.site.said.startswith("refused"))
    answer_dialog(monkeypatch)  # OK, nothing changed: the site may take it now
    win.site.edit()
    wait_until(lambda: sent(win))
    assert len(stub.posts()) == 2


def test_a_state_that_cannot_be_saved_sends_nothing_and_is_tried_again(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(su, "STATE_AGAIN_MS", 50)
    prepare(base)
    win = make_window()
    real = su.save_state

    def full(state: su.State) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(su, "save_state", full)
    add(win)
    wait_until(lambda: "cannot be saved" in win.site.said)
    pump(0.2)
    assert site.requests == []
    monkeypatch.setattr(su, "save_state", real)
    wait_until(lambda: sent(win))


def test_closing_waits_for_a_send_in_flight(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def slow(*args: object) -> tuple[int, Any]:
        time.sleep(0.3)
        return taking()(*args)

    stub = Site(slow)
    monkeypatch.setattr(su, "Http", lambda: stub)
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: stub.requests != [])
    assert win.site.close()
    assert not win.site.uploader.waiting()


# -- moved or copied -------------------------------------------------------------


def test_a_moved_folder_is_asked_about_once_shown_and_the_same_keeps_its_id(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    asked: Referee,
) -> None:
    prepare(base, device_path="/another/disk")
    win = make_window()
    assert win.site.held  # asked once the window is up: the recorders never wait
    add(win)
    win.site.send()
    assert not win.site.uploader.waiting()  # nothing handed on until it is answered
    wait_until(lambda: sent(win))
    assert asked.questions[0][0] == site_widgets.MOVED
    assert win.site.device == DEVICE
    assert session.load()["site"]["device_path"] == str(base.resolve())


def test_a_copied_folder_makes_a_new_device_id_whose_stream_asks_first(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    asked: Referee,
) -> None:
    asked.moved = site_widgets.SECOND
    prepare(base, device_host="another-computer")
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    assert win.site.device != DEVICE
    assert len(asked.questions) == 2  # moved or copied; then the new stream's word
    assert site.posts()[0]["device_id"] == win.site.device


def test_a_copy_whose_new_id_cannot_be_written_stays_held_and_sends_nothing(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
    asked: Referee,
) -> None:
    asked.moved = site_widgets.SECOND
    prepare(base, device_host="another-computer")
    win = make_window()

    def held(*args: object) -> str:
        raise OSError("read-only")

    monkeypatch.setattr(su, "new_device_id", held)
    add(win)
    pump(0.6)
    assert win.site.held and win.site.device == DEVICE
    assert site.requests == [] and not win.site.uploader.waiting()
    assert session.load()["site"]["device_host"] == "another-computer"


def test_a_copy_never_sends_the_removals_owed_by_the_device_it_came_from(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    asked: Referee,
) -> None:
    asked.moved = site_widgets.SECOND
    prepare(base, device_host="another-computer")
    owed = su.Target(URL, TOKEN, 1, DEVICE, "out.txt").clear_record()
    su.save_state(su.State(revision=7, clear=[owed]))  # copied with the folder
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    pump(0.3)
    assert [body["device_id"] for body in site.posts()] == [win.site.device]
    assert su.load_state()[0].clear == []


def test_a_moved_question_left_unanswered_keeps_the_folder_held(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    site: Site,
    asked: Referee,
) -> None:
    asked.moved = ""  # the box went with no button pressed
    prepare(base, device_path="/another/disk")
    win = make_window()
    add(win)
    pump(0.6)
    assert win.site.held and win.site.device == DEVICE
    assert not win.site.uploader.waiting()
    assert session.load()["site"]["device_path"] == "/another/disk"


def test_the_same_folder_moved_says_what_the_site_holds_already(
    base: Path, make_window: Callable[[], mw.MainWindow], site: Site
) -> None:
    prepare(base)
    win = make_window()
    add(win)
    wait_until(lambda: sent(win))
    win.close()
    saved = session.load()
    saved["site"]["device_path"] = "/another/disk"  # then the folder was moved
    session.save(saved)
    again = make_window()
    wait_until(lambda: not again.site.held)
    assert sent(again)


def test_without_the_site_a_moved_folder_is_not_asked_about(
    base: Path, make_window: Callable[[], mw.MainWindow], asked: Referee
) -> None:
    session.save({**session.load(), "site": {"device_path": "/elsewhere"}})
    win = make_window()
    pump(0.2)
    assert not win.site.held and asked.questions == []


def test_the_first_start_stores_the_place_without_a_question(
    base: Path, make_window: Callable[[], mw.MainWindow], asked: Referee
) -> None:
    make_window()
    assert session.load()["site"]["device_host"] == "test-computer"
    assert asked.questions == []


# -- the sidecar ----------------------------------------------------------------


def test_a_sidecar_that_cannot_be_written_is_said_once_and_tried_again(
    base: Path,
    make_window: Callable[[], mw.MainWindow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(su, "SIDECAR_AGAIN_MS", 50)
    in_the_way = base / "out.source.txt"
    in_the_way.mkdir()
    (in_the_way / "x").write_text("x")
    session.save({**session.load(), "output": "out.txt"})
    said: list[str] = []
    win = make_window()
    assert win.output is not None  # the output opens whatever its sidecar does
    monkeypatch.setattr(win.site, "_say", said.append)
    pump(0.2)
    assert said == []  # said once already, at the open
    (in_the_way / "x").unlink()
    in_the_way.rmdir()
    wait_until(lambda: in_the_way.is_file())


def test_a_stored_point_out_of_range_sends_nothing_and_writes_no_sidecar(
    base: Path, make_window: Callable[[], mw.MainWindow], site: Site
) -> None:
    prepare(base, released=False, point=0)
    saved = session.load()
    saved["site"]["point"] = 20000
    session.save(saved)
    win = make_window()
    add(win)
    pump(0.6)
    assert site.requests == []
    assert not (base / "out.source.txt").exists()
    assert win.site.label.isHidden()


# -- the section ----------------------------------------------------------------


def test_the_section_takes_no_address_the_site_cannot_be_reached_at(
    base: Path,
) -> None:
    dialog = site_widgets.SiteDialog(
        None, su.Settings(notes=("x",)), DEVICE, "", waiting=False, stopped=False
    )
    dialog.url.setText("example.org")
    dialog.accept()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert not dialog.refusal.isHidden()
    assert not dialog.send_button.isVisibleTo(dialog)
    dialog.url.setText("https://example.org ")
    dialog.token.setText(f" {TOKEN} ")
    dialog.point.setValue(3)
    dialog.priority.setValue(7)
    dialog.accept()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.values() == {
        "url": "https://example.org",
        "token": TOKEN,
        "point": 3,
        "priority": 7,
    }
    assert dialog.token.echoMode() == dialog.token.EchoMode.Password


def test_the_section_buttons_answer_for_send_and_a_new_device() -> None:
    dialog = site_widgets.SiteDialog(None, su.Settings(), None, "", True, True)
    dialog.send_button.click()
    assert dialog.release and dialog.result() == QDialog.DialogCode.Accepted
    dialog = site_widgets.SiteDialog(None, su.Settings(), None, "", True, True)
    dialog.device_button.click()
    assert dialog.new_device


def test_a_question_closed_with_no_button_answers_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def close(box: QMessageBox) -> int:
        box.reject()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", close)
    question = REAL_ASK(QWidget())
    assert question("Moved?", "?", [site_widgets.SAME, site_widgets.SECOND], None) == (
        "",
        False,
    )


def test_a_question_says_the_button_pressed_and_its_box(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def press(box: QMessageBox) -> int:
        box.checkBox().setChecked(True)
        next(b for b in box.buttons() if b.text() == site_widgets.YES).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", press)
    question = REAL_ASK(QWidget())
    chosen = question(
        "Send", "Send now?", [site_widgets.YES, site_widgets.NO], "Also remove"
    )
    assert chosen == (site_widgets.YES, True)


def test_the_log_gets_each_change_of_the_state_and_never_the_token(
    base: Path, monkeypatch: pytest.MonkeyPatch, site: Site
) -> None:
    prepare(base, released=False)
    lines: list[str] = []
    link = site_widgets.SiteLink(
        QWidget(), session.load(), lambda: None, lambda text: None, lines.append
    )
    link.opened(output_list.OutputList(base / "out.txt"))
    link.send()
    assert lines == [f"site: {site_widgets.NOT_RELEASED}"]
    assert all(TOKEN not in line for line in lines)
    link.close()


def test_the_line_is_never_a_window_of_its_own(base: Path, site: Site) -> None:
    prepare(base)
    su.save_state(su.State(stopped=True))  # shown from the start
    link = site_widgets.SiteLink(
        QWidget(), session.load(), lambda: None, lambda t: None
    )
    assert link.stopped and not link.label.isHidden()
    assert not link.label.isWindow()
    link.close()
