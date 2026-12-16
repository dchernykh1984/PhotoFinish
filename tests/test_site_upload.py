"""The site's upload and the sidecar (specs/015-site-upload), without Qt and without a
network: the transport is a stub that answers as the site does."""

from __future__ import annotations

import json
import socketserver
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from app import site_upload as su

REAL_HTTP = su.Http  # before a test's fixture puts a transport with no network
REAL_COMPUTER_ID = su.computer_id

TOKEN = "3fA9c1B2-0000-4000-8000-00000000abcd"


class Site:
    """A stub of the site's exchange: each request recorded, each answered by
    ``answers`` in turn (the last one again), or by a function of the request."""

    def __init__(self, *answers: tuple[int, Any] | Callable[..., tuple[int, Any]]):
        self.answers = list(answers)
        self.requests: list[tuple[str, str, dict[str, Any] | None]] = []
        self.lock = threading.Lock()

    def request(
        self, method: str, url: str, sent: dict[str, Any] | None = None
    ) -> tuple[int, bytes]:
        with self.lock:
            self.requests.append((method, url, sent))
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if callable(answer):
            answer = answer(method, url, sent)
        status, said = answer
        if isinstance(said, Exception):
            raise said
        raw = said if isinstance(said, bytes) else json.dumps(said).encode()
        return status, raw

    def posts(self) -> list[dict[str, Any]]:
        with self.lock:
            return [
                sent for method, _, sent in self.requests if method == "POST" and sent
            ]


def took(revision: int) -> tuple[int, dict[str, Any]]:
    return 200, {
        "device_id": "photofinish-0123456789ab",
        "count": 1,
        "client_revision": revision,
    }


def target(point: int = 0, output: str = "finish.txt", **changed: Any) -> su.Target:
    fields: dict[str, Any] = {
        "url": "https://www.example.org/",
        "token": TOKEN,
        "point": point,
        "device": "photofinish-0123456789ab",
        "output": output,
    }
    return su.Target(**(fields | changed))


def snapshot(
    items: tuple[str, ...] = ("15#0 10:00:00.000#finish#",), **kw: Any
) -> su.Snapshot:
    return su.Snapshot(
        target(**kw.pop("at", {})),
        items,
        kw.pop("revision", 1),
        kw.pop("priority", 50),
        **kw,
    )


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pauses short enough for a test to see the tries that follow."""
    monkeypatch.setattr(su, "PAUSES_S", (0.01, 0.02))
    monkeypatch.setattr(su, "EVERY_S", 0.03)
    monkeypatch.setattr(su, "NOT_ALLOWED_S", 0.03)


def wait_for(done: Callable[[], bool], within: float = 5.0) -> None:
    deadline = time.monotonic() + within
    while not done():
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.005)


# -- settings -------------------------------------------------------------------


def test_an_empty_section_sends_nothing_and_reads_the_defaults() -> None:
    session: dict[str, Any] = {}
    read = su.read(session)
    assert (read.url, read.token, read.point, read.priority) == ("", "", 0, 50)
    assert not read.sends
    assert session["site"] == {}


def test_a_stored_point_or_priority_out_of_range_is_read_otherwise_and_said() -> None:
    read = su.read(
        {"site": {"point": 20000, "priority": 0, "url": "https://x", "token": "t"}}
    )
    assert read.point is None and read.priority == 50
    assert (
        not read.sends
    )  # a control point's crossings never go up as the finish line's
    assert any("point" in note for note in read.notes)
    assert any("priority" in note for note in read.notes)


def test_numbers_typed_as_text_are_read_and_a_flag_is_no_number() -> None:
    read = su.read({"site": {"point": "3", "priority": "7"}})
    assert (read.point, read.priority) == (3, 7)
    assert su.read({"site": {"priority": True}}).priority == 50


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://universalbicycle.team", True),
        ("http://192.168.1.5:8000/", True),
        ("ftp://example.org", False),
        ("example.org", False),
        ("https://", False),
        ("https://example.org:port", False),
    ],
)
def test_only_a_web_address_is_sent_to(url: str, ok: bool) -> None:
    assert su.url_ok(url) is ok


def test_an_address_in_other_letters_is_not_taken() -> None:
    cyrillic = chr(0x43F) + chr(0x443) + chr(0x442) + chr(0x44C)
    assert not su.url_ok(f"http://example.org/{cyrillic}")
    assert not su.url_ok(f"http://{cyrillic}.example.org")


# -- the device -----------------------------------------------------------------


def test_the_device_id_is_made_once_and_kept(base: Path) -> None:
    made = su.device_id()
    assert made.startswith("photofinish-") and len(made) == len("photofinish-") + 12
    assert su.device_id() == made
    assert (base / "data" / "site_device.txt").read_text().strip() == made


def test_a_device_file_that_holds_no_id_is_made_again(base: Path) -> None:
    (base / "data").mkdir()
    (base / "data" / "site_device.txt").write_text("photofinish-not-hex\n")
    assert su.device_id() != "photofinish-not-hex"


def test_a_new_device_id_replaces_the_kept_one(base: Path) -> None:
    first = su.device_id()
    second = su.new_device_id()
    assert second != first and su.device_id() == second


def test_a_folder_moved_or_run_on_another_computer_is_told(base: Path) -> None:
    now: dict[str, str | None] = {"device_host": "host-1", "device_path": str(base)}
    assert not su.moved(dict(now), now)
    assert su.moved({**now, "device_path": "/elsewhere"}, now)
    assert su.moved({**now, "device_host": "host-2"}, now)
    assert su.here()["device_path"] == str(base.resolve())


# -- targets --------------------------------------------------------------------


def test_a_token_is_read_as_the_uuid_it_is_and_kept_only_as_its_digest() -> None:
    same = "{3FA9C1B2000040008000" + "00000000ABCD}"
    assert su.token_key(TOKEN) == su.token_key(same)
    assert su.token_digest(TOKEN) == su.token_digest(same)
    assert TOKEN not in json.dumps(target().record())


def test_an_address_is_told_apart_by_its_host_port_and_path_only() -> None:
    assert su.address_key("https://www.example.org/") == su.address_key(
        "http://example.org"
    )
    assert su.address_key("https://example.org:8443/x/") == "example.org:8443/x"
    assert su.address_key("https://example.org") != su.address_key(
        "https://example.com"
    )


def test_an_output_of_another_path_writes_the_same_stream() -> None:
    assert target(output="day1.txt").stream() == target(output="day2.txt").stream()
    assert target(point=1).stream() != target().stream()


def test_the_lines_sent_are_read_as_the_program_reads_files() -> None:
    zhe = chr(0x416)  # a Cyrillic letter, as cp1251 writes it
    written = b"15#0 10:00:00.000#finish#\n" + f"{zhe}#t#nextLap#\n".encode("cp1251")
    assert su.items_of(written) == ("15#0 10:00:00.000#finish#", f"{zhe}#t#nextLap#")
    assert su.items_of(b"") == ()


def test_the_finish_line_and_a_control_point_go_to_their_own_streams() -> None:
    finish, point = snapshot(), snapshot(at={"point": 3}, revision=7, priority=10)
    assert su.endpoint(finish.target) == "https://www.example.org/api/v1/finish-times/"
    assert su.endpoint(point.target) == "https://www.example.org/api/v1/remote-points/"
    assert "point_number" not in su.body(finish)
    assert su.body(point) == {
        "competition_token": TOKEN,
        "device_id": "photofinish-0123456789ab",
        "items": ["15#0 10:00:00.000#finish#"],
        "client_revision": 7,
        "priority": 10,
        "point_number": 3,
    }


# -- the sidecar ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "sidecar"),
    [
        ("finish.txt", "finish.source.txt"),
        ("FINISH.TXT", "FINISH.source.txt"),
        ("finish.day1", "finish.day1.source.txt"),
        ("finish", "finish..source.txt"),
    ],
)
def test_the_sidecar_is_named_as_the_chronometers_name_theirs(
    name: str, sidecar: str
) -> None:
    assert su.side_file(Path("/race") / name, "source").name == sidecar


def test_the_sidecar_is_written_when_missing_or_other_and_left_when_the_same(
    tmp_path: Path,
) -> None:
    output = tmp_path / "finish.txt"
    sidecar = tmp_path / "finish.source.txt"
    assert su.write_sidecar(output, "photofinish-0123456789ab", 10, 0)
    assert sidecar.read_text() == (
        "device_id=photofinish-0123456789ab\npriority=10\nstream=crossings\npoint=0\n"
    )
    assert not su.write_sidecar(output, "photofinish-0123456789ab", 10, 0)
    assert su.write_sidecar(output, "photofinish-0123456789ab", 11, 0)
    sidecar.unlink()
    assert su.write_sidecar(output, "photofinish-0123456789ab", 11, 0)


def test_the_generator_reads_the_sidecar_the_way_its_contract_says() -> None:
    values = dict(
        line.split("=", 1)
        for line in su.sidecar_text("photofinish-0123456789ab", 1, 4).splitlines()
    )
    assert values == {
        "device_id": "photofinish-0123456789ab",
        "priority": "1",
        "stream": "crossings",
        "point": "4",
    }


# -- the upload's state ---------------------------------------------------------


def test_the_state_is_kept_and_read_back(base: Path) -> None:
    assert su.load_state() == (su.State(), None)
    state = su.State(revision=4, clear=[{"address": "https://x", "since": 1.0}])
    su.save_state(state)
    assert su.load_state() == (state, None)


def test_a_state_that_cannot_be_read_is_set_aside_and_begun_anew(base: Path) -> None:
    (base / "data").mkdir()
    (base / "data" / "site_state.json").write_text('{"revision": "x"}')
    state, note = su.load_state()
    assert state == su.State() and note is not None
    [aside] = (base / "data").iterdir()
    assert aside.name.startswith("site_state.json.broken-")


# -- the exchange ---------------------------------------------------------------


def test_a_snapshot_the_site_takes_is_sent_with_its_revision() -> None:
    site = Site(took(5))
    answer = su.post(site, snapshot(revision=5))
    assert (answer.outcome, answer.revision) == (su.Outcome.SENT, 5)
    assert site.requests[0][1] == "https://www.example.org/api/v1/finish-times/"


def test_a_2xx_that_is_not_the_sites_answer_is_a_failure() -> None:
    answer = su.post(Site((200, b"<html>Sign in to the Wi-Fi</html>")), snapshot())
    assert answer.outcome is su.Outcome.FAILED
    assert "something else" in answer.reason


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        (400, su.Outcome.REFUSED),
        (422, su.Outcome.REFUSED),
        (401, su.Outcome.NOT_ALLOWED),
        (403, su.Outcome.NOT_ALLOWED),
        (404, su.Outcome.NOT_ALLOWED),
        (500, su.Outcome.FAILED),
        (302, su.Outcome.FAILED),
    ],
)
def test_each_answer_means_what_the_exchange_says(
    status: int, outcome: su.Outcome
) -> None:
    answer = su.post(Site((status, {"detail": "An item is too long"})), snapshot())
    assert answer.outcome is outcome
    if outcome is not su.Outcome.FAILED:
        assert answer.reason == "An item is too long"


def test_a_failure_is_said_without_the_token() -> None:
    answer = su.post(Site((0, OSError(f"refused for {TOKEN}"))), snapshot())
    assert answer.outcome is su.Outcome.FAILED
    assert TOKEN not in answer.reason and "<token>" in answer.reason


def test_a_conflict_reads_back_the_revision_the_site_holds_for_this_device() -> None:
    stream = {
        "devices": [
            {"device_id": "other", "client_revision": 900},
            {"device_id": "photofinish-0123456789ab", "client_revision": 120},
        ]
    }
    site = Site((409, {"detail": "newer"}), (200, stream))
    first = su.post(site, snapshot(revision=40))
    assert first.outcome is su.Outcome.CONFLICT and first.reading
    back = su.read_back(site, snapshot(revision=40))
    assert (back.outcome, back.revision) == (su.Outcome.CONFLICT, 120)
    method, url, _ = site.requests[1]
    assert method == "GET" and url.endswith("?competition_token=" + TOKEN)


def test_a_control_points_revision_is_read_from_its_point() -> None:
    stream = {
        "points": [
            {
                "point_number": 2,
                "devices": [
                    {"device_id": "photofinish-0123456789ab", "client_revision": 3}
                ],
            },
            {
                "point_number": 4,
                "devices": [
                    {"device_id": "photofinish-0123456789ab", "client_revision": 9}
                ],
            },
        ]
    }
    back = su.read_back(Site((200, stream)), snapshot(at={"point": 4}))
    assert back.revision == 9
    nothing = su.read_back(Site((200, {"points": []})), snapshot(at={"point": 4}))
    assert nothing.revision == 0


def test_a_read_back_that_fails_is_a_failure_still_reading() -> None:
    back = su.read_back(Site((500, b"")), snapshot())
    assert back.outcome is su.Outcome.FAILED and back.reading
    odd = su.read_back(Site((200, {"devices": "none"})), snapshot())
    assert odd.outcome is su.Outcome.FAILED


def test_a_clear_refused_with_a_conflict_reads_nothing_back() -> None:
    answer = su.post(Site((409, {})), snapshot((), clear=True))
    assert answer.outcome is su.Outcome.CONFLICT and not answer.reading


# -- the uploader ---------------------------------------------------------------


class Heard:
    def __init__(self) -> None:
        self.answers: list[su.Answer] = []
        self.lock = threading.Lock()

    def __call__(self, answer: su.Answer) -> None:
        with self.lock:
            self.answers.append(answer)

    def outcomes(self) -> list[su.Outcome]:
        with self.lock:
            return [a.outcome for a in self.answers]


def test_the_uploader_sends_and_hands_the_answer_back() -> None:
    heard, site = Heard(), Site(took(1))
    uploader = su.Uploader(heard, site)
    uploader.send(snapshot())
    wait_for(lambda: heard.outcomes() == [su.Outcome.SENT])
    wait_for(lambda: not uploader.waiting())
    assert uploader.close()


def test_a_failure_is_tried_again_after_its_pause_and_a_newer_snapshot_at_once(
    quick: None,
) -> None:
    heard, site = Heard(), Site((500, b""), (500, b""), took(2))
    uploader = su.Uploader(heard, site)
    uploader.send(snapshot(revision=1))
    wait_for(lambda: len(heard.outcomes()) >= 1)
    uploader.send(snapshot(("16#t#finish#",), revision=2))
    wait_for(lambda: su.Outcome.SENT in heard.outcomes())
    assert site.posts()[-1]["client_revision"] == 2
    uploader.close()


def test_the_pauses_grow_and_then_stay() -> None:
    assert [su.pause_after(n) for n in (1, 2, 3, 4, 5, 9)] == [2, 5, 10, 20, 30, 30]


def test_a_conflict_is_read_back_at_once_and_never_sent_at_the_old_revision(
    quick: None,
) -> None:
    stream = {
        "devices": [{"device_id": "photofinish-0123456789ab", "client_revision": 120}]
    }
    heard, site = Heard(), Site((409, {}), (500, b""), (200, stream))
    uploader = su.Uploader(heard, site)
    uploader.send(snapshot(revision=40))
    wait_for(lambda: su.Outcome.CONFLICT in heard.outcomes())
    assert [m for m, _, _ in site.requests] == ["POST", "GET", "GET"]
    assert heard.answers[-1].revision == 120
    wait_for(lambda: not uploader.waiting())  # held until the window sends anew
    uploader.close()


def test_a_token_not_allowed_is_tried_again_every_minute(quick: None) -> None:
    heard, site = Heard(), Site((401, {"detail": "Invalid token"}), took(1))
    uploader = su.Uploader(heard, site)
    uploader.send(snapshot())
    wait_for(lambda: heard.outcomes() == [su.Outcome.NOT_ALLOWED, su.Outcome.SENT])
    uploader.close()


def test_a_dropped_snapshot_is_not_tried_again(quick: None) -> None:
    heard, site = Heard(), Site((500, b""))
    uploader = su.Uploader(heard, site)
    uploader.send(snapshot())
    wait_for(lambda: len(heard.outcomes()) >= 1)
    uploader.drop(lambda kept: False)
    wait_for(lambda: not uploader.waiting())
    tries = len(site.requests)
    time.sleep(0.1)
    assert len(site.requests) == tries
    uploader.close()


def test_again_tries_every_waiting_snapshot_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(su, "PAUSES_S", (60.0,))
    heard, site = Heard(), Site((500, b""), took(1))
    uploader = su.Uploader(heard, site)
    uploader.send(snapshot())
    wait_for(lambda: len(heard.outcomes()) == 1)
    uploader.again()
    wait_for(lambda: heard.outcomes() == [su.Outcome.FAILED, su.Outcome.SENT])
    uploader.close()


def test_closing_waits_for_a_send_in_flight_and_no_longer_than_its_time() -> None:
    gate, started = threading.Event(), threading.Event()

    def slow(*_: object) -> tuple[int, Any]:
        started.set()
        gate.wait(5)
        return took(1)

    uploader = su.Uploader(Heard(), Site(slow))
    uploader.send(snapshot())
    assert started.wait(5)  # in flight now, not only queued
    assert not uploader.close(0.05)
    gate.set()
    assert uploader.close(2)


# -- what each answer changes ---------------------------------------------------


def test_a_list_the_site_took_is_not_due_again_until_it_or_the_priority_changes() -> (
    None
):
    state, sent = su.State(revision=3), snapshot(revision=3)
    su.took(state, su.Answer(sent, su.Outcome.SENT, revision=3))
    assert not su.due(state, sent.target, sent.items, 50)
    assert su.due(state, sent.target, sent.items, 10)
    assert su.due(state, sent.target, ("16#t#finish#",), 50)
    assert su.due(state, target(output="day2.txt"), sent.items, 50)


def test_the_revision_never_falls_below_the_sites() -> None:
    state = su.State(revision=3)
    su.took(state, su.Answer(snapshot(revision=3), su.Outcome.SENT, revision=8))
    assert state.revision == 8


def test_a_refused_list_waits_for_a_change() -> None:
    state, sent = su.State(), snapshot()
    su.refused(state, su.Answer(sent, su.Outcome.REFUSED, "An item is too long"))
    assert not su.due(state, sent.target, sent.items, 50)
    assert su.due(state, sent.target, ("16#t#finish#",), 50)


def test_an_empty_list_goes_only_after_a_change_emptied_it() -> None:
    state, at = su.State(), target()
    assert not su.empties(state, at, ())
    state.emptied = at.record()
    assert su.empties(state, at, ())
    su.took(
        state,
        su.Answer(
            snapshot(
                (),
            ),
            su.Outcome.SENT,
            revision=1,
        ),
    )
    assert state.emptied is None


def test_a_conflict_catches_the_counter_up_and_a_second_soon_means_another_writer() -> (
    None
):
    state = su.State(revision=40)
    back = su.Answer(snapshot(revision=40), su.Outcome.CONFLICT, revision=120)
    su.caught_up(state, back)
    assert state.revision == 120
    watch = su.Conflicts()
    assert not watch.another_writes(back)
    watch.recovering(121)
    assert not watch.another_writes(back)  # an older one, late
    assert watch.another_writes(su.Answer(snapshot(revision=121), su.Outcome.CONFLICT))


def test_a_clear_waits_a_day_at_most_and_never_empties_the_stream_being_sent_to() -> (
    None
):
    old = target(point=2)
    state = su.State(clear=[old.clear_record()])
    assert su.clears_due(state, target()) == state.clear
    assert su.clears_due(state, old) == [] and state.clear == []
    stale = {
        **target(point=3).clear_record(),
        "since": time.time() - su.CLEAR_FOR_S - 1,
    }
    state.clear = [stale]
    assert su.clears_due(state, target()) == []


def test_a_clear_the_site_took_or_refused_leaves_the_list() -> None:
    old = target(point=2)
    state = su.State(clear=[old.clear_record()])
    cleared = su.Snapshot(su.clear_target(state.clear[0]), (), 9, 50, clear=True)
    su.took(state, su.Answer(cleared, su.Outcome.SENT, revision=9))
    assert state.clear == [] and state.sent is None
    state.clear = [old.clear_record()]
    su.refused(state, su.Answer(cleared, su.Outcome.REFUSED))
    assert state.clear == [] and state.refused is None


# -- the transport, against a server of the test's own --------------------------


class _Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, str, Any]]] = []

    def do_POST(self) -> None:
        sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append(("POST", self.path, sent))
        if self.path.startswith("/moved"):
            self.send_response(302)
            self.send_header("Location", "/api/v1/finish-times/")
            self.end_headers()
            return
        self._answer({"device_id": "d", "count": 1, "client_revision": 3})

    def do_GET(self) -> None:
        self.seen.append(("GET", self.path, None))
        self._answer({"devices": []})

    def _answer(self, said: dict[str, Any]) -> None:
        data = json.dumps(said).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


class _Server(ThreadingHTTPServer):
    def server_bind(self) -> None:
        """No name looked up for the address, which can take half a minute."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def test_the_transport_sends_json_and_follows_no_redirect() -> None:
    server = _Server(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        status, raw = REAL_HTTP().request(
            "POST", f"{url}/api/v1/finish-times/", {"a": 1}
        )
        assert (status, json.loads(raw)["client_revision"]) == (200, 3)
        assert _Handler.seen[-1] == ("POST", "/api/v1/finish-times/", {"a": 1})
        assert REAL_HTTP().request("POST", f"{url}/moved/", {})[0] == 302
        assert len(_Handler.seen) == 2  # the redirect was not followed
        REAL_HTTP().request("GET", f"{url}/api/v1/finish-times/?competition_token=x")
        assert _Handler.seen[-1][:2] == (
            "GET",
            "/api/v1/finish-times/?competition_token=x",
        )
    finally:
        server.shutdown()
        server.server_close()


def test_the_computers_id_is_read_or_none_never_an_error() -> None:
    found = REAL_COMPUTER_ID()
    assert found is None or (isinstance(found, str) and found)


def test_an_error_no_one_foresaw_is_a_failure_and_the_uploader_lives_on(
    quick: None,
) -> None:
    def broken(method: str, url: str, sent: Any) -> tuple[int, Any]:
        if sent and sent["client_revision"] == 1:
            raise RuntimeError("an error of the transport's own")
        return took(2)

    heard = Heard()
    uploader = su.Uploader(heard, Site(broken))
    uploader.send(snapshot(revision=1))
    # A failure is tried again 10 ms on: waited for among the answers, not alone.
    wait_for(lambda: su.Outcome.FAILED in heard.outcomes())
    assert "RuntimeError" in heard.answers[0].reason
    uploader.send(snapshot(revision=2))
    wait_for(lambda: su.Outcome.SENT in heard.outcomes())
    uploader.close()


def test_an_address_the_request_cannot_write_is_a_failure() -> None:
    error = UnicodeEncodeError("ascii", "x", 0, 1, "no")
    answer = su.post(Site((0, error)), snapshot())
    assert answer.outcome is su.Outcome.FAILED


def test_with_no_current_target_a_clear_is_kept_for_its_day_alone() -> None:
    old = target(point=2)
    state = su.State(clear=[old.clear_record()])
    assert su.clears_due(state, None) == state.clear
    state.clear[0]["since"] -= su.CLEAR_FOR_S + 1
    assert su.clears_due(state, None) == []


def test_a_test_that_undoes_its_patches_still_reaches_no_site(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.undo()
    assert su.Http.__name__ == "_NoNetwork"
    assert su.computer_id() == "test-computer"
