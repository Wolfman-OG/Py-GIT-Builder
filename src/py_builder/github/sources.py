"""Choose which project files are pushed to GitHub.

Build folders, virtual environments, caches and secrets files are left out. The
project's own `.gitignore` is honoured with simple pattern matching.
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path

ALWAYS_SKIP_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env", ".env.d", "node_modules",
    ".idea", ".vscode", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", "build", "dist",
    ".eggs", ".github", ".py-builder",
}
ALWAYS_SKIP_FILES = {".DS_Store", "Thumbs.db"}
ALWAYS_SKIP_SUFFIXES = (".pyc", ".pyo", ".egg-info")
SECRET_NAMES = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa", "id_ed25519", "secrets.*")
MAX_FILE_BYTES = 50 * 1024 * 1024  # well under GitHub's 100 MB limit


@dataclass
class Collected:
    files: dict[str, bytes] = field(default_factory=dict)
    modes: dict[str, str] = field(default_factory=dict)  # "100644" or "100755"
    skipped_secrets: list[str] = field(default_factory=list)
    skipped_large: list[str] = field(default_factory=list)

    @property
    def total_bytes(self) -> int:
        return sum(len(v) for v in self.files.values())


def _read_gitignore(root: Path) -> list[str]:
    path = root / ".gitignore"
    if not path.is_file():
        return []
    patterns = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "!")):
            patterns.append(line)
    return patterns


def _ignored(rel: str, is_dir: bool, patterns: list[str]) -> bool:
    name = rel.rsplit("/", 1)[-1]
    for pattern in patterns:
        dir_only = pattern.endswith("/")
        pat = pattern.rstrip("/").lstrip("/")
        if dir_only and not is_dir:
            continue
        if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel, pat):
            return True
    return False


def collect_sources(root: Path) -> Collected:
    """Read the project's files, ready to push."""
    root = Path(root).resolve()
    patterns = _read_gitignore(root)
    out = Collected()
    for folder, dirs, names in os.walk(root):
        rel_folder = Path(folder).relative_to(root).as_posix()
        rel_folder = "" if rel_folder == "." else rel_folder
        dirs[:] = sorted(
            d for d in dirs
            if d not in ALWAYS_SKIP_DIRS
            and not d.endswith(ALWAYS_SKIP_SUFFIXES)
            and not _ignored(f"{rel_folder}/{d}".lstrip("/"), True, patterns)
        )
        for name in sorted(names):
            rel = f"{rel_folder}/{name}".lstrip("/")
            if name in ALWAYS_SKIP_FILES or name.endswith(ALWAYS_SKIP_SUFFIXES):
                continue
            if _ignored(rel, False, patterns):
                continue
            if any(fnmatch.fnmatch(name, pat) for pat in SECRET_NAMES):
                out.skipped_secrets.append(rel)
                continue
            path = Path(folder) / name
            if path.is_symlink() or not path.is_file():
                continue
            if path.stat().st_size > MAX_FILE_BYTES:
                out.skipped_large.append(rel)
                continue
            out.files[rel] = path.read_bytes()
            out.modes[rel] = "100755" if os.access(path, os.X_OK) and os.name != "nt" else "100644"
    return out
