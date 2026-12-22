"""Find data files an app needs at run time, and its icon."""

from __future__ import annotations

from pathlib import Path

from .scan import PYTHON_SUFFIXES, ProjectScan, is_test_path

DATA_EXTENSIONS = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg", ".ico", ".icns",
        ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".csv", ".txt", ".xml",
        ".db", ".sqlite", ".sqlite3", ".ui", ".qss", ".qrc", ".html", ".htm", ".css", ".js",
        ".ttf", ".otf", ".woff", ".woff2", ".wav", ".mp3", ".ogg", ".mp4", ".sql", ".j2",
    }
)  # fmt: skip
_NOT_DATA_NAMES = frozenset(
    {
        "requirements.txt",
        "packager.toml",
        "pyproject.toml",
        "setup.cfg",
        "tox.ini",
        "license.txt",
        "readme.txt",
        "changelog.txt",
        "package.json",
        "package-lock.json",
        "mypy.ini",
        "pytest.ini",
    }
)
ICON_STEMS = frozenset({"icon", "app", "appicon", "app_icon", "logo"})
ICON_ORDER = (".png", ".svg", ".ico", ".icns")
ICON_FOLDERS = ("", "assets", "resources", "images", "icons", "static")


def _dirs_with_python(scan: ProjectScan) -> set[Path]:
    """Every folder that contains Python code, directly or in a subfolder."""
    dirs: set[Path] = {scan.root}  # the root always counts, so climbing stops there
    for path in scan.python_files:
        parent = path.parent
        while parent != scan.root:
            dirs.add(parent)
            parent = parent.parent
    return dirs


def find_data_files(scan: ProjectScan) -> list[str]:
    """List data files and folders to bundle.

    A folder that holds no Python code at any depth is listed once as a folder
    (for example `assets`), not file by file.
    """
    code_dirs = _dirs_with_python(scan)
    found: set[str] = set()
    for path in scan.files:
        rel = scan.rel(path)
        name = path.name.lower()
        if (
            path.suffix.lower() in PYTHON_SUFFIXES
            or path.suffix.lower() not in DATA_EXTENSIONS
            or name in _NOT_DATA_NAMES
            or is_test_path(rel)
        ):
            continue
        top = path.parent
        if top in code_dirs:
            found.add(rel)
            continue
        # Climb to the highest ancestor that still holds no Python code. The root is
        # always in code_dirs, so this loop ends at or below the project root.
        while top.parent not in code_dirs:
            top = top.parent
        found.add(scan.rel(top))
    return sorted(found)


def find_icon(scan: ProjectScan) -> str:
    """Pick a likely app icon, or return an empty string."""
    by_rel = {scan.rel(p): p for p in scan.files}
    for suffix in ICON_ORDER:
        for folder in ICON_FOLDERS:
            for stem in sorted(ICON_STEMS):
                rel = f"{folder}/{stem}{suffix}" if folder else f"{stem}{suffix}"
                if rel in by_rel:
                    return rel
    return ""
