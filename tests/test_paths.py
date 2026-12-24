"""Tests for app.paths base-dir resolution."""

from __future__ import annotations

from pathlib import Path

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
