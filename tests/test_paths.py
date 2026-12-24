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
    beside = str(tmp_path / "race" / "start.txt")
    assert paths.portable_path(beside) == beside
