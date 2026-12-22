"""Walk a project folder once and parse its Python files."""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass, field
from pathlib import Path

IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        "node_modules",
        "build",
        "dist",
        ".tox",
        ".nox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "site-packages",
        ".idea",
        ".vscode",
    }
)

PYTHON_SUFFIXES = frozenset({".py", ".pyw"})


def _skip_dir(parent: Path, name: str) -> bool:
    if name in IGNORED_DIRS or name.endswith(".egg-info"):
        return True
    # A folder with pyvenv.cfg is a virtual environment, whatever it is called.
    return (parent / name / "pyvenv.cfg").is_file()


def is_test_path(rel: str) -> bool:
    """True for test files, which should not drive dependency or entry point detection."""
    parts = rel.split("/")
    name = parts[-1]
    if any(part in {"tests", "test", "testing"} for part in parts[:-1]):
        return True
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


@dataclass
class ProjectScan:
    root: Path
    files: list[Path] = field(default_factory=list)
    python_files: list[Path] = field(default_factory=list)
    trees: dict[Path, ast.Module] = field(default_factory=dict)
    syntax_errors: list[Path] = field(default_factory=list)

    @classmethod
    def build(cls, root: Path) -> ProjectScan:
        scan = cls(root=Path(root))
        for dirpath, dirnames, filenames in os.walk(scan.root):
            here = Path(dirpath)
            dirnames[:] = sorted(d for d in dirnames if not _skip_dir(here, d))
            for name in sorted(filenames):
                path = here / name
                scan.files.append(path)
                if path.suffix.lower() not in PYTHON_SUFFIXES:
                    continue
                scan.python_files.append(path)
                tree = _parse(path)
                if tree is None:
                    scan.syntax_errors.append(path)
                else:
                    scan.trees[path] = tree
        return scan

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def project_trees(self):
        """Yield (relative path, tree) for non-test files that parsed."""
        for path, tree in self.trees.items():
            rel = self.rel(path)
            if not is_test_path(rel):
                yield rel, tree


def _parse(path: Path) -> ast.Module | None:
    try:
        source = path.read_text(encoding="utf-8-sig", errors="replace")
        return ast.parse(source, filename=str(path))
    except (SyntaxError, ValueError, RecursionError, OSError):
        return None
