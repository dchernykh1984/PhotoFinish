"""Resolve where the app keeps its data.

A downloaded portable build keeps its config/data next to the executable the
user ran. In development the behaviour is unchanged: data is resolved against
the current working directory, exactly as the original relative paths were.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from pathlib import Path, PurePath


def base_dir() -> Path:
    """Directory the app reads and writes its data in.

    Frozen (PyInstaller): the folder that contains the runnable, so data sits
    next to the downloaded program. On macOS the runnable lives inside
    ``<name>.app/Contents/MacOS/``, so the bundle's parent folder is used. In
    development: the current working directory (preserving the original
    relative-path behaviour).
    """
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        if (
            exe.parent.name == "MacOS"
            and exe.parents[1].name == "Contents"
            and exe.parents[2].suffix == ".app"
        ):
            return exe.parents[3]
        return exe.parent
    return Path.cwd()


def app_path(*parts: str) -> Path:
    """Path to a data file/folder resolved against :func:`base_dir`."""
    return base_dir().joinpath(*parts)


def portable_path(kept: str) -> str:
    """A path as the settings keep it: from :func:`base_dir`, out of it too (``../``),
    so a copied folder, alone or with what lies beside it, uses its own files and not
    the original's. Whole where the two share no folder: another drive or volume."""
    if not Path(kept).is_absolute():
        return kept
    try:
        home = base_dir().resolve()
        spelt, real = _from(home, Path(kept)), _from(home, Path(kept).resolve())
        # As it is spelt first: a link in it stays a link, wherever it leads later. But
        # the program's own folder by a link to it is its own: a copy has its own too.
        if spelt.startswith("../") and real and not real.startswith("../"):
            return real
        return spelt or real or kept
    except OSError:  # a share that is gone answers nothing about its paths
        return kept


def _from(home: PurePath, path: PurePath) -> str:
    """``path`` as it lies from ``home``, or "" where they share no folder."""
    left = home
    for up, folder in enumerate((home, *home.parents)):
        # Out of the program's own volume, or nothing but "/" in common: other volumes
        # hang there (a Mac's in /Volumes).
        root = folder == folder.parent and not folder.drive
        if up and (root or os.path.ismount(left)):
            break
        left = folder
        for within in (path, *path.parents):
            if _composed(within) == _composed(folder):
                return type(path)(*[".."] * up, path.relative_to(within)).as_posix()
    return ""


def _composed(path: PurePath) -> PurePath:
    """For comparing: a Mac's disk may keep a letter and its mark apart (U+0439 as
    U+0438 U+0306) where the dialog names the same folder with the one letter."""
    return type(path)(unicodedata.normalize("NFC", str(path)))
