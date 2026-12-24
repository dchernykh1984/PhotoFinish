"""Tests for app.paths base-dir resolution."""

from __future__ import annotations

from pathlib import Path, PureWindowsPath

import pytest

from app import paths


def test_base_dir_in_development_is_cwd() -> None:
    assert paths.base_dir() == Path.cwd()


def test_app_path_joins_under_base_dir(monkeypatch) -> None:
    monkeypatch.setattr(paths, "base_dir", lambda: Path("/opt/app"))
    assert paths.app_path("data", "results.txt") == Path("/opt/app/data/results.txt")


def test_base_dir_frozen_uses_executable_folder(monkeypatch) -> None:
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        paths.sys, "executable", "/downloads/PhotoFinish", raising=False
    )
    # resolve() adds the drive on Windows, as base_dir() itself does.
    assert paths.base_dir() == Path("/downloads").resolve()


def test_base_dir_frozen_macos_app_uses_bundle_parent(monkeypatch) -> None:
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        paths.sys,
        "executable",
        "/Applications/PhotoFinish.app/Contents/MacOS/PhotoFinish",
        raising=False,
    )
    assert paths.base_dir() == Path("/Applications").resolve()


def test_a_picked_path_is_kept_from_the_folder_however_its_name_is_spelt(
    monkeypatch, tmp_path
) -> None:
    # A Mac's disk keeps the two parts of this letter apart, the dialog joins them. The
    # file's own name stays as the dialog gave it: other disks tell the two apart.
    apart, joined = "\u0438\u0306", "\u0439"
    monkeypatch.setattr(paths, "base_dir", lambda: tmp_path / f"race {apart}")
    picked = str(tmp_path / f"race {joined}" / "data" / f"{apart}.txt")
    assert paths.portable_path(picked) == f"data/{apart}.txt"


def test_a_path_out_of_the_folder_is_kept_from_it_too(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(paths, "base_dir", lambda: tmp_path / "2026" / "app")
    for picked, kept in (
        (tmp_path / "2026" / "lists" / "start.txt", "../lists/start.txt"),
        (tmp_path / "start.txt", "../../start.txt"),
        (tmp_path / "2026", ".."),
    ):
        assert paths.portable_path(str(picked)) == kept
        assert paths.app_path(kept).resolve() == picked.resolve()
    # What is not whole is kept as it is, and what shares nothing but the root whole.
    for whole in ("", "start.txt", "../start.txt", "/no-such-volume/start.txt"):
        assert paths.portable_path(whole) == whole


def _link(link: Path, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(folder, target_is_directory=True)
    except OSError:
        pytest.skip("no links for this account on this system")
    return link


def test_a_link_in_a_picked_path_stays_a_link(monkeypatch, tmp_path) -> None:
    # "current" is led to the next race's folder: its files are the ones to read then.
    home = tmp_path / "program"
    home.mkdir()
    for link in (tmp_path / "current", home / "current"):
        _link(link, tmp_path / "race-1")
    monkeypatch.setattr(paths, "base_dir", lambda: home)
    inside, beside = home / "current" / "start.txt", tmp_path / "current" / "start.txt"
    assert paths.portable_path(str(inside)) == "current/start.txt"
    assert paths.portable_path(str(beside)) == "../current/start.txt"


def test_a_folder_the_program_is_in_by_a_link_to_it_is_that_folder(
    monkeypatch, tmp_path
) -> None:
    # A copy of it, made for the next race, has files of its own.
    cloud = _link(tmp_path / "Dropbox", tmp_path / "CloudStorage" / "Dropbox")
    monkeypatch.setattr(
        paths,
        "base_dir",
        lambda: tmp_path / "CloudStorage" / "Dropbox" / "race" / "app",
    )
    for own, kept in (("app/s.txt", "s.txt"), ("lists/s.txt", "../lists/s.txt")):
        assert paths.portable_path(str(cloud / "race" / own)) == kept


def test_a_link_from_another_volume_is_followed_to_the_programs(
    monkeypatch, tmp_path
) -> None:
    stick = tmp_path / "STICK"
    lists = _link(tmp_path / "lists", stick / "lists")
    monkeypatch.setattr(paths, "base_dir", lambda: stick / "program")
    monkeypatch.setattr(paths.os.path, "ismount", lambda path: Path(path) == stick)
    assert paths.portable_path(str(lists / "start.txt")) == "../lists/start.txt"


def test_a_file_on_another_volume_keeps_its_whole_path(monkeypatch, tmp_path) -> None:
    # A Mac's volumes share the folder they hang in, and a copy elsewhere shares none.
    stick, other = tmp_path / "STICK", tmp_path / "NAS" / "start.txt"
    monkeypatch.setattr(paths, "base_dir", lambda: stick / "races" / "program")
    monkeypatch.setattr(paths.os.path, "ismount", lambda path: Path(path) == stick)
    assert paths.portable_path(str(other)) == str(other)
    assert paths.portable_path(str(stick / "start.txt")) == "../../start.txt"


def test_windows_drives_and_shares_are_volumes_too() -> None:
    home = PureWindowsPath("C:/races/program")
    for path, kept in (
        ("C:/races/program/data/start.txt", "data/start.txt"),
        ("c:/Lists/start.txt", "../../Lists/start.txt"),
        ("D:/lists/start.txt", ""),
        ("//nas/lists/start.txt", ""),
    ):
        assert paths._from(home, PureWindowsPath(path)) == kept


def test_a_path_on_a_share_that_is_gone_stays_as_it_is(monkeypatch) -> None:
    def gone(path: Path) -> Path:
        raise OSError(64, "The specified network name is no longer available")

    monkeypatch.setattr(paths, "base_dir", lambda: Path("/races/program"))
    monkeypatch.setattr(Path, "resolve", gone)
    assert paths.portable_path("/no-such-share/start.txt") == "/no-such-share/start.txt"
