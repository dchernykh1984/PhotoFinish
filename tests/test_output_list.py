"""The referee's crossings: the output file, its state and its journal."""

from __future__ import annotations

import contextlib
import errno
import io
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from app import files, output_list
from app.lines import decoded_lines, parse_time
from app.output_list import Change, OutputList

TAKEN = "15#20389 11:35:29.615#nextLap#"
RIDER = "\u0418\u0432\u0430\u043d"  # Cyrillic, as the older C++ tools wrote it


def ms(text: str) -> int:
    value = parse_time(text)
    assert value is not None
    return value


def take(out: OutputList, *texts: str) -> None:
    out.follow([*out.taken, *texts], list(texts), [])


def journal(out: OutputList) -> list[dict[str, Any]]:
    text = out.journal_path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def without_at(entry: dict[str, Any]) -> dict[str, Any]:
    assert datetime.fromisoformat(entry["at"]).tzinfo is not None
    return {key: value for key, value in entry.items() if key != "at"}


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "out.txt"


def test_a_new_output_starts_empty_and_journals_nothing(path: Path) -> None:
    out = OutputList(path)
    assert path.read_bytes() == b""
    state = json.loads(out.state_path.read_text())
    assert (state["lines"], state["input_taken"]) == ([], [])
    assert not out.journal_path.exists()


def test_lines_keep_time_order_and_lines_without_a_time_come_last(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    take(out, "7##", "3#20389 11:35:20.000#nextLap#")
    assert out.add("9", ms("20389 11:35:29.615"), "finish", Change("frame")) == 2
    take(out, "8#bad#nextLap#")
    assert path.read_bytes().decode().splitlines() == [
        "3#20389 11:35:20.000#nextLap#",
        TAKEN,
        "9#20389 11:35:29.615#finish#",
        "7##",
        "8#bad#nextLap#",
    ]
    assert path.read_bytes().endswith(b"#\n")


def test_a_time_from_a_frame_moves_its_line_and_is_journaled(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    take(out, "16#20389 11:35:29.600#nextLap#")
    frames: list[list[Any]] = [["a.mkv", 54321, 1761716129587], ["a.mkv", 54322, 1]]
    offsets = {"camera_ms": 0, "source_ms": -12}
    change = Change("interpolated", "cam1", frames, 0.41, offsets)
    assert out.set_time(1, ms("20389 11:35:29.594"), change) == 0
    after = "15#20389 11:35:29.594#nextLap#"
    assert out.texts()[0] == after
    assert (out.lines[0].origin, out.lines[0].method) == (
        {"input": TAKEN},
        "interpolated",
    )
    assert without_at(journal(out)[-1]) == {
        "op": "time",
        "before": TAKEN,
        "after": after,
        "input": TAKEN,
        "camera": "cam1",
        "frames": frames,
        "method": "interpolated",
        "fraction": 0.41,
        "offsets": offsets,
    }


def test_a_line_without_a_time_field_gets_one(path: Path) -> None:
    out = OutputList(path)
    take(out, "7##")
    take(out, "8")
    take(out, "9#x#finish")
    out.set_time(0, ms("1 0:0:1"), Change("typed"))
    out.set_time(1, ms("1 0:0:2"), Change("typed"))
    out.set_time(2, ms("1 0:0:3"), Change("typed"))
    assert out.texts() == [  # as a chronometer writes a line
        "7#1 0:0:1.000##",
        "8#1 0:0:2.000##",
        "9#1 0:0:3.000#finish#",
    ]


def test_a_number_changes_in_place_and_cannot_break_the_line(path: Path) -> None:
    assert output_list.clean_number(" 1#2\u20283\r\n") == "1 2 3"
    out = OutputList(path)
    take(out, TAKEN)
    assert out.set_number(0, " 5#1\n") == 0
    assert out.texts() == ["5 1#20389 11:35:29.615#nextLap#"]
    with pytest.raises(ValueError, match="number"):
        out.set_number(0, " # ")
    with pytest.raises(ValueError, match="number"):
        out.add("\n", 0, "finish", Change("typed"))
    assert [entry["op"] for entry in journal(out)] == ["take", "number"]
    assert journal(out)[-1]["method"] == "input"


def test_a_removed_line_leaves_the_file_and_stays_in_the_journal(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    out.add("9", ms("20389 11:35:30.000"), "finish", Change("hand"))
    out.remove(0)
    assert out.texts() == ["9#20389 11:35:30.000#finish#"]
    assert without_at(journal(out)[-1]) == {
        "op": "remove",
        "before": TAKEN,
        "input": TAKEN,
    }
    assert without_at(journal(out)[1]) == {
        "op": "add",
        "after": "9#20389 11:35:30.000#finish#",
        "method": "hand",
    }


def test_copy_to_output_applies_a_changed_input_line(path: Path) -> None:
    out = OutputList(path)
    take(out, "14#20389 11:35:29.550#nextLap#", TAKEN)
    out.follow(out.taken, [], [TAKEN])
    assert out.lines[1].removed_from_input
    current = "15#20389 11:35:29.500#nextLap#"
    assert out.copy_input(1, current) == 0
    assert out.taken[1] == current
    line = out.lines[0]
    assert (line.text, line.origin, line.removed_from_input) == (
        current,
        {"input": current},
        False,
    )
    assert without_at(journal(out)[-1]) == {
        "op": "copy",
        "before": TAKEN,
        "after": current,
        "input": current,
        "method": "input",
        "taken": TAKEN,
    }


def test_copy_to_output_brings_back_a_line_the_referee_removed(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    out.remove(0)
    current = "15#20389 11:35:29.500#nextLap#"
    assert out.copy_input(0, current) == 0
    assert out.lines[0].origin == {"input": current}
    assert without_at(journal(out)[-1]) == {
        "op": "copy",
        "after": current,
        "input": current,
        "method": "input",
        "taken": TAKEN,
    }


def test_of_twin_lines_copy_changes_the_one_the_referee_left(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN, TAKEN)
    out.set_time(0, ms("20389 11:35:29.700"), Change("frame"))
    out.copy_input(1, "15#20389 11:35:29.620#nextLap#")
    assert out.texts() == [
        "15#20389 11:35:29.620#nextLap#",
        "15#20389 11:35:29.700#nextLap#",
    ]


def test_the_list_comes_back_with_its_origins_and_marks(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN, TAKEN)
    out.add("9", ms("20389 11:35:30.000"), "finish", Change("hand"))
    out.follow([], [], [TAKEN, TAKEN, TAKEN, "never taken"])
    again = OutputList(path)
    assert (again.lines, again.taken) == (out.lines, [])
    assert [line.removed_from_input for line in again.lines] == [True, True, False]
    assert len(journal(again)) == 3


def test_every_change_leaves_a_copy_of_the_output_as_it_left_it(
    path: Path, copies: Path
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    out.add("9", ms("20389 11:35:30.000"), "finish", Change("frame"))
    kept = sorted(copies.glob("out-*/*.txt"))
    assert [copy.read_text() for copy in kept] == [
        f"{TAKEN}\n",
        f"{TAKEN}\n9#20389 11:35:30.000#finish#\n",
    ]
    assert out.copy_refused is None


def test_a_copy_the_disk_refuses_leaves_the_change_done(
    path: Path, copies: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    blocked = copies / "blocked"
    blocked.write_text("a file where the folder should be")
    monkeypatch.setattr(output_list, "_copies", lambda: blocked)
    take(out, TAKEN)
    assert path.read_text() == f"{TAKEN}\n"
    assert [entry["op"] for entry in journal(out)] == ["take"]
    assert isinstance(out.copy_refused, OSError)


def test_an_outside_change_is_kept_and_the_list_written_again(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    assert not out.check_outside()
    path.write_text("edited by hand\n")
    assert out.check_outside()
    entry = journal(out)[-1]
    assert entry["op"] == "outside_change"
    assert (path.parent / entry["backup"]).read_text() == "edited by hand\n"
    assert path.read_text() == TAKEN + "\n"


def test_a_change_keeps_an_outside_version_first(path: Path) -> None:
    out = OutputList(path)
    path.write_text("x\n")
    take(out, TAKEN)
    entries = journal(out)
    assert [entry["op"] for entry in entries] == ["outside_change", "take"]
    assert (path.parent / entries[0]["backup"]).read_text() == "x\n"


def test_a_change_reads_a_file_rewritten_as_quick_as_the_clock_ticks(
    path: Path,
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    written = path.stat()
    with path.open("r+b") as f:  # in place, its size kept
        f.write(b"16")
    os.utime(path, ns=(written.st_atime_ns, written.st_mtime_ns))  # in the same tick
    assert not out.check_outside()  # a poll goes by the size and time
    take(out, "17#20389 11:35:30.000#nextLap#")
    entries = journal(out)
    assert [entry["op"] for entry in entries] == ["take", "outside_change", "take"]
    assert (path.parent / entries[1]["backup"]).read_text() == "16" + TAKEN[2:] + "\n"


def test_a_deleted_output_is_written_again(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    path.unlink()
    assert out.check_outside()
    assert "backup" not in journal(out)[-1]
    assert path.read_text() == TAKEN + "\n"


def test_crossings_in_a_chosen_file_start_the_list(path: Path) -> None:
    original = (
        b"\xef\xbb\xbf2#20389 11:35:30.000#finish#\r\n"
        + f"1#20389 11:35:29.000#{RIDER}#\r\n\r\n".encode("cp1251")
        + b"3##"
    )
    path.write_bytes(original)
    out = OutputList(path)
    assert out.texts() == [
        f"1#20389 11:35:29.000#{RIDER}#",
        "2#20389 11:35:30.000#finish#",
        "3##",
    ]
    assert {(line.method, line.origin["outside"]) for line in out.lines} == {
        ("outside", True)
    }
    entries = journal(out)
    assert [entry["op"] for entry in entries] == ["outside_change"]
    assert (path.parent / entries[0]["backup"]).read_bytes() == original
    assert [text for text, _ in decoded_lines(path.read_bytes())] == out.texts()
    rider = f"1#20389 11:35:29.000#{RIDER}#\n".encode("cp1251")
    assert path.read_bytes().startswith(rider)  # its bytes kept, its line end LF
    OutputList(path)
    assert len(journal(out)) == 1


def test_a_state_that_cannot_be_read_is_kept_aside(path: Path) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    out.state_path.write_text("{not json")
    again = OutputList(path)
    assert again.lines[0].origin == {"input": TAKEN}  # as the journal says
    (broken,) = path.parent.glob("out.txt.state.json.broken-*")
    assert broken.read_text() == "{not json"


def test_after_a_crash_between_the_state_and_the_file_the_state_wins(
    path: Path,
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    old = path.read_bytes()
    take(out, "16#20389 11:35:30.000#nextLap#")
    path.write_bytes(old)
    again = OutputList(path)
    assert path.read_text().splitlines() == again.texts() == out.texts()
    assert [entry["op"] for entry in journal(again)] == ["take", "take"]  # its own
    assert not again.outside_kept
    assert not list(path.parent.glob("out.txt.outside-*"))
    path.write_text("edited by hand\n")  # changed outside: kept, as ever
    assert broken_or_not(path).outside_kept


def test_a_change_a_crash_cut_before_its_copy_gets_one_at_the_next_start(
    path: Path, copies: Path
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    old = path.read_bytes()
    take(out, "16#20389 11:35:30.000#nextLap#")
    path.write_bytes(old)  # the crash: the state written, not the file
    max(copies.glob("out-*/*.txt")).unlink()  # nor its copy
    OutputList(path)
    assert max(copies.glob("out-*/*.txt")).read_bytes() == path.read_bytes()


def test_a_change_a_crash_cut_after_its_write_gets_its_copy_at_the_next_start(
    path: Path, copies: Path
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    take(out, "16#20389 11:35:30.000#nextLap#")
    max(copies.glob("out-*/*.txt")).unlink()  # the crash: written, not copied
    OutputList(path)
    assert max(copies.glob("out-*/*.txt")).read_bytes() == path.read_bytes()


def test_a_copy_that_cannot_be_read_keeps_no_output_shut(
    path: Path, copies: Path
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    (out._copy_folder / "29991231-235959-999999.txt").mkdir()  # the newest
    again = OutputList(path)  # opened all the same
    assert again.texts() == [TAKEN]


def test_the_copies_of_an_output_are_its_own(tmp_path: Path, copies: Path) -> None:
    results = OutputList(tmp_path / "results.txt")
    take(results, TAKEN)
    final = OutputList(tmp_path / "results-final.txt")  # a name that starts alike
    take(final, "16#20389 11:35:30.000#nextLap#")
    again = OutputList(tmp_path / "day2" / "results.txt")  # one name, another folder
    take(again, "17#20389 11:35:31.000#nextLap#")
    kept = sorted(copies.rglob("*.txt"))
    OutputList(tmp_path / "results.txt")  # its newest copy is still the file
    assert sorted(copies.rglob("*.txt")) == kept
    assert len({copy.parent for copy in kept}) == 3  # three outputs, three folders


def test_an_output_adopted_from_its_file_is_copied_as_it_is_written(
    path: Path, copies: Path
) -> None:
    path.write_text("16#20389 11:35:30.000#nextLap#\n" + TAKEN + "\n")  # no state
    OutputList(path)  # sorted and written again
    (copy,) = copies.glob("out-*/*.txt")
    assert copy.read_bytes() == path.read_bytes()


def test_an_output_whose_path_is_not_utf8_still_gets_copies(path: Path) -> None:
    out = OutputList(path)
    out.path = path.with_name("out\udcff.txt")  # a byte a Linux name may hold
    assert out._copy_folder.name.startswith("out\udcff-")


def test_a_change_that_leaves_the_file_as_it_was_makes_no_copy(
    path: Path, copies: Path
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    kept = sorted(copies.rglob("*.txt"))
    out.follow([TAKEN, "16#20389 11:35:30.000#nextLap#"], [], [])  # taken, not shown
    assert sorted(copies.rglob("*.txt")) == kept


class Gone:
    """A file listed, then quarantined before it could be looked at."""

    name = "3.txt"

    def stat(self) -> os.stat_result:
        raise FileNotFoundError(self.name)


def test_the_newest_of_files_is_found_though_one_goes_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stamped = re.compile(r"\d+\.txt")
    for name in ("1.txt", "2.txt"):
        (tmp_path / name).write_text(name)
        os.utime(tmp_path / name, (1000, 1000))  # one time to 2 s: FAT
    real = os.scandir
    monkeypatch.setattr(
        os, "scandir", lambda folder: contextlib.nullcontext([*real(folder), Gone()])
    )
    assert output_list._newest(tmp_path, stamped) == tmp_path / "2.txt"


def test_the_newest_of_files_is_found_from_their_listing_not_a_look_at_each(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stamped = re.compile(r"\d+\.txt")
    for name, at in (("1.txt", 1000), ("2.txt", 3000), ("3.txt", 2000)):
        (tmp_path / name).write_text(name)
        os.utime(tmp_path / name, (at, at))

    def opened(self: Path, **kwargs: Any) -> os.stat_result:
        raise AssertionError("looked at: on Windows an open a file, thousands a poll")

    monkeypatch.setattr(Path, "stat", opened)
    assert output_list._newest(tmp_path, stamped) == tmp_path / "2.txt"


def test_an_output_opened_with_a_journal_that_refuses_is_copied_all_the_same(
    path: Path, copies: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    path.write_text("edited by hand\n")  # an outside version to journal at the open
    for copy in copies.glob("out-*/*.txt"):
        copy.unlink()  # the crash came before its copy

    def refused(file: Path, data: bytes) -> None:
        raise OSError("journal held")

    monkeypatch.setattr(output_list, "_append", refused)
    again = OutputList(path)
    assert again.journal_error is not None
    (copy,) = copies.glob("out-*/*.txt")
    assert copy.read_bytes() == path.read_bytes()


def test_a_change_that_cannot_be_written_is_undone(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)

    def full(_path: Path, _data: bytes) -> None:
        raise OSError("disk full")

    line = out.lines[0]
    monkeypatch.setattr(output_list, "_write_in_one_step", full)
    with pytest.raises(OSError, match="disk full"):
        out.remove(0)
    with pytest.raises(OSError, match="disk full"):
        take(out, "16#20389 11:35:30.000#nextLap#")
    with pytest.raises(OSError, match="disk full"):
        out.set_time(0, ms("20389 11:35:40.000"), Change("typed"))
    assert (out.texts(), out.taken) == ([TAKEN], [TAKEN])
    assert out.lines[0] is line  # the same line: the window finds it again


def test_a_journal_line_cut_short_does_not_swallow_the_next(path: Path) -> None:
    out = OutputList(path)
    out.journal_path.write_text('{"op": "ta')
    take(out, TAKEN)
    assert json.loads(out.journal_path.read_text().splitlines()[-1])["op"] == "take"


def test_a_rename_refused_for_a_moment_is_tried_again(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = Path.replace
    refused: list[Path] = []

    def replace(self: Path, target: Path) -> Path:
        if not refused:
            refused.append(self)
            raise PermissionError("in use")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(files.time, "sleep", lambda _seconds: None)
    OutputList(path)
    assert refused
    assert path.read_bytes() == b""


def test_an_output_held_a_moment_by_another_program_is_read_after_all(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    path.write_text("edited by hand\n")
    real = Path.read_bytes
    refused: list[Path] = []

    def read_bytes(self: Path) -> bytes:
        if self == path and not refused:
            refused.append(self)
            raise PermissionError("in use")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(files.time, "sleep", lambda _seconds: None)
    assert out.check_outside()
    assert refused
    assert journal(out)[-1]["op"] == "outside_change"


def test_a_rename_refused_for_good_fails(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: Path, target: Path) -> Path:
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "replace", refuse)
    monkeypatch.setattr(files.time, "sleep", lambda _seconds: None)
    with pytest.raises(PermissionError):
        OutputList(path)


def test_a_change_the_output_refuses_leaves_state_and_journal_as_they_were(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    state, entries = out.state_path.read_bytes(), len(journal(out))
    real = output_list._write_in_one_step

    def locked(target: Path, data: bytes) -> None:
        if target == path:
            raise PermissionError("held by the protocol generator")
        real(target, data)

    monkeypatch.setattr(output_list, "_write_in_one_step", locked)
    for _ in range(3):  # the input followed at every poll while it is held
        with pytest.raises(PermissionError):
            take(out, "16#20389 11:35:30.000#nextLap#")
    assert out.state_path.read_bytes() == state
    assert len(journal(out)) == entries
    assert out.texts() == [TAKEN]
    monkeypatch.setattr(output_list, "_write_in_one_step", real)
    take(out, "16#20389 11:35:30.000#nextLap#")
    assert [e["op"] for e in journal(out)[entries:]] == ["take"]
    assert OutputList(path).texts() == out.texts()


def test_a_journal_that_refuses_a_change_written_is_an_error(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)

    def full(target: Path, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output_list, "_append", full)
    with pytest.raises(output_list.JournalError, match="disk full"):
        take(out, TAKEN)
    assert path.read_text() == TAKEN + "\n"  # the change is written


def test_an_outside_version_the_journal_refuses_is_kept_once_not_at_each_poll(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    path.write_text("edited by hand\n")

    def full(target: Path, data: bytes) -> None:
        raise OSError("held by a spreadsheet")

    monkeypatch.setattr(output_list, "_append", full)
    with pytest.raises(output_list.JournalError):
        out.check_outside()
    assert path.read_text() == TAKEN + "\n"  # the list's version written back
    assert not out.check_outside()
    assert len(list(path.parent.glob("out.txt.outside-*"))) == 1
    path.write_text("edited again\n")
    with pytest.raises(output_list.JournalError):  # the change written all the same
        take(out, "16#20389 11:35:30.000#nextLap#")
    assert len(out.texts()) == 2


def test_an_outside_version_that_cannot_be_written_over_is_kept_once(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    path.write_text("edited, and held open by a spreadsheet\n")
    real = output_list._write_in_one_step

    def held(target: Path, data: bytes) -> None:
        if ".outside-" not in target.name:
            raise PermissionError("in use")
        real(target, data)

    monkeypatch.setattr(output_list, "_write_in_one_step", held)
    for _ in range(3):  # three polls
        with pytest.raises(PermissionError):
            out.check_outside()
    assert len(list(path.parent.glob("out.txt.outside-*"))) == 1
    monkeypatch.setattr(output_list, "_write_in_one_step", real)
    assert out.check_outside()
    ops = [entry["op"] for entry in journal(out)]
    assert ops == ["take", "outside_change"]


def test_an_outside_version_held_while_the_list_is_opened_again_is_kept_once(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    take(OutputList(path), TAKEN)
    path.write_text("edited, and held open by a spreadsheet\n")
    real = output_list._write_in_one_step

    def held(target: Path, data: bytes) -> None:
        if target == path:
            raise PermissionError("in use")
        real(target, data)

    monkeypatch.setattr(output_list, "_write_in_one_step", held)
    for _ in range(3):  # the window opens it again at each poll
        with pytest.raises(PermissionError):
            OutputList(path)
    monkeypatch.setattr(output_list, "_write_in_one_step", real)
    again = OutputList(path)
    (backup,) = path.parent.glob("out.txt.outside-*")
    assert backup.read_text() == "edited, and held open by a spreadsheet\n"
    assert [entry["op"] for entry in journal(again)] == ["take", "outside_change"]
    assert journal(again)[-1]["backup"] == backup.name
    assert again.outside_kept
    assert path.read_text() == TAKEN + "\n"


def test_an_outside_version_a_crash_left_is_journaled_at_the_next_start_once(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    path.write_text("edited by hand\n")
    real = output_list._write_in_one_step

    def crash(target: Path, data: bytes) -> None:
        if target == path:
            raise SystemExit  # the process ends between the state and the output
        real(target, data)

    monkeypatch.setattr(output_list, "_write_in_one_step", crash)
    with pytest.raises(SystemExit):
        out.check_outside()
    monkeypatch.setattr(output_list, "_write_in_one_step", real)
    again = OutputList(path)
    (backup,) = path.parent.glob("out.txt.outside-*")
    assert [entry["op"] for entry in journal(again)] == ["take", "outside_change"]
    assert journal(again)[-1]["backup"] == backup.name
    assert again.outside_kept
    assert path.read_text() == TAKEN + "\n"


class _FullDisk(io.FileIO):
    """A file a full disk lets be created and takes no byte of (APFS, FAT32, exFAT)."""

    def write(self, _data: Any) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")


def _fill_the_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    real = Path.open

    def opened(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.name.endswith(".tmp"):
            return _FullDisk(self, "wb")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", opened)


def test_a_write_the_disk_refuses_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"old\n")  # the file the failed write must keep
    _fill_the_disk(monkeypatch)
    with pytest.raises(OSError) as refused:
        files.write_in_one_step(target, b"x\n")
    assert refused.value.errno == errno.ENOSPC
    assert list(tmp_path.iterdir()) == [target]
    assert target.read_bytes() == b"old\n"


def test_a_rename_the_disk_refuses_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(self: Path, target: Any) -> Path:
        # A full APFS disk refuses the rename itself, the bytes already written.
        raise OSError(errno.ENOSPC, "No space left on device")

    target = tmp_path / "out.txt"
    target.write_bytes(b"old\n")  # the file the failed rename must keep
    monkeypatch.setattr(Path, "replace", full)
    with pytest.raises(OSError) as refused:
        files.write_in_one_step(target, b"x\n")
    assert refused.value.errno == errno.ENOSPC
    assert list(tmp_path.iterdir()) == [target]
    assert target.read_bytes() == b"old\n"


def test_a_temporary_file_that_cannot_be_removed_leaves_the_writes_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def held(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError("held by a virus scanner")

    _fill_the_disk(monkeypatch)
    monkeypatch.setattr(Path, "unlink", held)
    with pytest.raises(OSError) as refused:
        files.write_in_one_step(tmp_path / "out.txt", b"x\n")
    assert refused.value.errno == errno.ENOSPC


def test_polls_on_a_lasting_full_disk_leave_no_temporary_file_beside_the_output(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    path.write_text("edited by hand\n")
    _fill_the_disk(monkeypatch)
    for _ in range(20):  # ten seconds of the window's polls
        with pytest.raises(OSError, match="No space left"):  # the window says it
            out.check_outside()
    assert not list(path.parent.glob("*.tmp"))


def test_an_output_whose_journal_refuses_opens_all_the_same(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path.write_text(TAKEN + "\n")  # lines already there: kept and journaled

    def full(target: Path, data: bytes) -> None:
        raise OSError("read only")

    monkeypatch.setattr(output_list, "_append", full)
    out = OutputList(path)
    assert out.texts() == [TAKEN]
    assert out.journal_error is not None
    assert OutputList(path).journal_error is None  # nothing new to journal


def test_a_line_taken_keeps_its_bytes_until_the_referee_changes_it(
    path: Path,
) -> None:
    taken = f"15#20389 11:35:29.615#{RIDER}#"
    out = OutputList(path)
    out.follow([taken], [taken], [], {taken: "cp1251"})
    assert path.read_bytes() == taken.encode("cp1251") + b"\n"
    assert OutputList(path)._body() == path.read_bytes()  # its state keeps it so
    out.set_time(0, ms("20389 11:35:29.594"), Change("frame"))
    changed = f"15#20389 11:35:29.594#{RIDER}#"
    assert path.read_bytes() == changed.encode("cp1251") + b"\n"
    out.add("16", ms("20389 11:35:30.000"), "finish", Change("hand"))
    assert path.read_bytes().endswith(b"\n16#20389 11:35:30.000#finish#\n")


def test_a_long_race_is_listed_without_a_wait(path: Path) -> None:
    import time

    texts = [
        f"{n}#0 {n // 3600}:{n // 60 % 60}:{n % 60}.000#finish#" for n in range(3000)
    ]
    path.write_text("\n".join([*texts, "7##"]) + "\n")
    started = time.perf_counter()
    out = OutputList(path)
    take(
        out,
        *(
            f"{n}#0 {n // 3600}:{n // 60 % 60}:{n % 60}.500#nextLap#"
            for n in range(500)
        ),
    )
    assert time.perf_counter() - started < 5.0
    assert out.texts()[0] == texts[0]
    assert out.texts()[1].startswith("0#0 0:0:0.500")
    assert out.texts()[-1] == "7##"


def test_after_a_broken_state_the_journal_says_what_was_taken(path: Path) -> None:
    out = OutputList(path)
    second = "16#20389 11:35:30.000#nextLap#"
    take(out, TAKEN, second)
    out.set_time(0, ms("20389 11:35:29.500"), Change("frame"))  # the referee's fix
    changed = "16#20389 11:35:30.100#nextLap#"
    out.copy_input(1, changed)
    with out.journal_path.open("a") as f:
        f.write("not json\n[1]\n")
    out.state_path.write_text("{broken")
    again = OutputList(path)
    assert again.taken == [TAKEN, changed]
    from app.input_follow import align

    found = align(again.taken, [TAKEN, changed])  # the chronometer's file as it is
    assert found.new == []  # nothing taken twice, the corrected line not either


@pytest.mark.parametrize("refused", ["journal", "disk"])
def test_a_broken_state_an_open_fails_on_is_found_broken_by_the_next(
    path: Path, monkeypatch: pytest.MonkeyPatch, refused: str
) -> None:
    out = OutputList(path)
    second = "16#20389 11:35:30.000#nextLap#"
    take(out, TAKEN, second)
    out.set_time(0, ms("20389 11:35:29.500"), Change("frame"))  # the referee's fix
    out.remove(1)  # a false crossing
    out.state_path.write_text("{broken")
    real = Path.read_bytes

    def held(self: Path) -> bytes:
        if self == out.journal_path:
            raise PermissionError("held by another program")
        return real(self)

    def full(_path: Path, _data: bytes) -> None:
        raise OSError("disk full")

    if refused == "journal":  # held past the tries
        monkeypatch.setattr(Path, "read_bytes", held)
        monkeypatch.setattr(files.time, "sleep", lambda _seconds: None)
    else:
        monkeypatch.setattr(output_list, "_write_in_one_step", full)
    for _ in range(3):  # the window opens it again at each poll
        with pytest.raises(OSError):
            OutputList(path)
    assert out.state_path.read_text() == "{broken"  # where the next open finds it
    monkeypatch.undo()
    again = OutputList(path)
    assert (again.taken, again.removed) == ([TAKEN, second], [second])
    (kept,) = path.parent.glob("out.txt.state.json.broken-*")  # kept once, at last
    assert kept.read_text() == "{broken"


def test_a_broken_state_stays_aside_when_the_journal_cannot_be_replayed(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    out.state_path.write_text("{broken")

    def unreadable(_journal: Path) -> None:
        raise TypeError("unhashable type: 'list'")  # a line edited by hand

    monkeypatch.setattr(output_list, "_replay", unreadable)
    with pytest.raises(TypeError):  # no try gets past it
        OutputList(path)
    assert OutputList(path).texts() == [TAKEN]  # the next open goes on
    (kept,) = path.parent.glob("out.txt.state.json.broken-*")
    assert kept.read_text() == "{broken"


def test_a_journal_that_refuses_after_a_broken_state_keeps_the_new_state(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    second = "16#20389 11:35:30.000#nextLap#"
    take(out, TAKEN, second)
    out.set_time(0, ms("20389 11:35:29.500"), Change("frame"))  # the referee's fix
    out.remove(1)  # a false crossing
    out.state_path.write_text("{broken")

    def full(target: Path, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output_list, "_append", full)
    assert OutputList(path).journal_error is not None  # both files written
    state = json.loads(out.state_path.read_text())  # the new state, not put back
    assert (state["input_taken"], state["removed_input"]) == ([TAKEN, second], [second])
    (kept,) = path.parent.glob("out.txt.state.json.broken-*")
    assert kept.read_text() == "{broken"


def test_an_output_as_written_is_not_read_again_at_each_poll(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    reads: list[Path] = []
    real = output_list._read

    def counted(target: Path) -> bytes | None:
        reads.append(target)
        return real(target)

    monkeypatch.setattr(output_list, "_read", counted)
    for _ in range(3):
        assert not out.check_outside()
    assert reads == []
    os.utime(path, ns=(1, 1))  # touched, not changed: read once, then not again
    assert not out.check_outside()
    assert not out.check_outside()
    assert reads == [path]
    path.write_text("edited\n")
    assert out.check_outside()


def test_a_line_whose_time_stays_keeps_its_place_among_its_ties(path: Path) -> None:
    out = OutputList(path)
    first, second = "12#0 1:0:0.000#finish#", "7#0 1:0:0.000#finish#"
    take(out, first, second, "9#0 1:0:5.000#finish#")
    assert out.set_number(0, "21") == 0  # the typo fixed: the placing stays
    assert out.texts()[:2] == ["21#0 1:0:0.000#finish#", second]
    assert out.set_time(0, ms("0 1:0:0.000"), Change("typed")) == 0
    assert out.texts()[0] == "21#0 1:0:0.000#finish#"
    assert out.set_time(0, ms("0 1:0:6.000"), Change("typed")) == 2  # a new time moves


def test_a_journal_held_a_moment_is_written_after_all(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = OutputList(path)
    real = Path.open
    held: list[bool] = [True]

    def opening(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self == out.journal_path and held:
            held.pop()
            raise PermissionError("held")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", opening)
    monkeypatch.setattr(files.time, "sleep", lambda seconds: None)
    take(out, TAKEN)
    assert [e["op"] for e in journal(out)] == ["take"]


def test_twin_lines_are_adopted_marked_and_found_again_one_each(path: Path) -> None:
    other = "16#20389 11:35:30.000#finish#"
    path.write_text(f"{TAKEN}\n{TAKEN}\n{other}\n")
    out = OutputList(path)
    take(out, TAKEN, TAKEN)
    assert out.texts() == [TAKEN, TAKEN, other]
    assert [line.origin for line in out.lines] == [
        {"input": TAKEN},
        {"input": TAKEN},
        {"outside": True},
    ]
    out.follow([TAKEN], [], [TAKEN])
    assert [line.removed_from_input for line in out.lines] == [True, False, False]
    out.follow([TAKEN, TAKEN], [TAKEN], [])
    assert out.texts() == [TAKEN, TAKEN, other]
    assert not any(line.removed_from_input for line in out.lines)
    assert [entry["op"] for entry in journal(out)] == ["outside_change", "take", "take"]


def test_a_crossing_the_referee_removed_stays_out_when_its_line_comes_back(
    path: Path,
) -> None:
    out = OutputList(path)
    take(out, TAKEN)
    out.remove(0)
    out.follow([], [], [TAKEN])  # another input file chosen by mistake
    out.follow([TAKEN], [TAKEN], [])  # and the right one again
    assert out.texts() == []
    for again in (OutputList(path), broken_state(path)):
        again.follow([], [], [TAKEN])
        again.follow([TAKEN], [TAKEN], [])
        assert again.texts() == []


def test_after_a_broken_state_lines_are_linked_to_their_input_again(
    path: Path,
) -> None:
    other = "16#20389 11:35:30.000#nextLap#"
    out = OutputList(path)
    take(out, TAKEN, other)
    out.set_time(1, ms("20389 11:35:31.000"), Change("typed"))
    again = broken_state(path)
    assert [line.origin for line in again.lines] == [
        {"input": TAKEN},
        {"input": other},
    ]
    assert [line.method for line in again.lines] == ["input", "typed"]
    current = "15#20389 11:35:29.700#nextLap#"
    again.copy_input(0, current)  # the chronometer's correction replaces its line
    assert again.texts() == [current, "16#20389 11:35:31.000#nextLap#"]


def broken_or_not(path: Path) -> OutputList:
    """The list opened again, its state as it is."""
    return OutputList(path)


def broken_state(path: Path) -> OutputList:
    """The list started again after its state file was found broken."""
    path.with_name(path.name + ".state.json").write_text("{broken")
    return OutputList(path)


def test_lines_adopted_from_the_file_and_copies_are_in_the_journal(path: Path) -> None:
    path.write_text(TAKEN + "\n")  # an output chosen with a line in it
    out = OutputList(path)
    take(out, TAKEN)  # the input's line: adopted, not taken twice
    assert len(out.texts()) == 1
    assert [e["op"] for e in journal(out)] == ["outside_change", "take"]
    out.set_number(0, "51")  # the referee's correction first
    changed = "15#20389 11:35:29.700#nextLap#"
    out.copy_input(0, changed)
    assert journal(out)[-1]["taken"] == TAKEN
    out.state_path.write_text("{broken")
    assert OutputList(path).taken == [changed]


def test_each_write_is_handed_on_after_it_is_on_disk_before_the_journal(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = OutputList(path)
    handed: list[tuple[bytes, bytes, bool]] = []
    journal = path.with_name(path.name + ".journal.txt")
    output.on_written = lambda data: handed.append(
        (data, path.read_bytes(), journal.exists())
    )
    output.add("15", 36_000_000, "finish", Change("typed"))
    [(data, on_disk, journaled)] = handed
    assert data == on_disk == output.written
    assert not journaled  # the journal comes after: one that refuses holds none back


def test_a_listener_that_fails_changes_nothing_of_the_change(path: Path) -> None:
    output = OutputList(path)

    def broken(data: bytes) -> None:
        raise RuntimeError("the listener's own")

    output.on_written = broken
    output.add("15", 36_000_000, "finish", Change("typed"))
    assert path.read_bytes() == output.written != b""


def test_a_version_written_back_after_an_outside_change_is_handed_on(
    path: Path,
) -> None:
    output = OutputList(path)
    output.add("15", 36_000_000, "finish", Change("typed"))
    handed: list[bytes] = []
    output.on_written = handed.append
    path.write_bytes(b"99#0 1:0:0.000#finish#\n")
    assert output.check_outside()
    assert handed == [output.written] and b"15#" in handed[0]
