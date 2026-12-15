"""Private, resumable per-device exports. Only Django reads credential contents."""

import os
from pathlib import Path
import re
import stat
from uuid import UUID, uuid4

from tools.setup_wizard import windows
from tools.setup_wizard.kit import require


def export_path(installation, site, hardware):
    require(
        str(UUID(installation)) == installation
        and type(site) is int
        and site > 0
        and re.fullmatch("[A-F0-9]{6}", hardware),
        "Invalid export identity.",
    )
    path = Path(os.environ["LOCALAPPDATA"])
    for segment in ("ComPallete", "Enrollments", installation, str(site), hardware):
        path /= segment
        if path.exists() or path.is_symlink():
            verify_directory(path)
    existing = []
    if path.exists():
        for child in path.iterdir():
            if re.fullmatch("[0-9a-f-]{36}", child.name):
                verify_directory(child)
                existing.append(child)
    require(len(existing) <= 1, "Multiple exports exist. Ask an administrator to identify the original.")
    return existing[0] if existing else path / str(uuid4())


def verify_directory(path):
    require(
        path.is_dir()
        and not path.is_symlink()
        and not getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
        "The export folder must be a local directory without links.",
    )


def protect(path):
    # Restrict inheritance before any credential can be written. Use the same ACL as the setup kit.
    current = export_path(path.parents[2].name, int(path.parents[1].name), path.parent.name)
    require(current == path or not current.exists(), "An export appeared after review. Refresh before continuing.")
    for directory in (path.parents[3], path):
        directory.mkdir(parents=True, exist_ok=True)
        verify_directory(directory)
        windows.protect(directory)
