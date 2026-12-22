"""Find the packages a project needs."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from .imports_map import dist_for, is_stdlib
from .pyproject import declared_dependencies
from .scan import ProjectScan

# Packages that usually need system libraries on the build machine.
NEEDS_SYSTEM_LIBS = {
    "psycopg2": "libpq",
    "mysqlclient": "MySQL client libraries",
    "pyaudio": "PortAudio",
    "pycairo": "Cairo",
    "pygobject": "GTK and GObject",
    "python-ldap": "OpenLDAP",
    "pyodbc": "unixODBC",
    "cx-oracle": "Oracle client libraries",
}


@dataclass
class DependencyInfo:
    packages: list[str]
    source: str
    guessed: bool = False
    unresolved: tuple[str, ...] = ()


_OPTION_RE = re.compile(r"^(?:-r|--requirement)[\s=]*(.+)$")


def parse_requirements_text(
    text: str, base_dir: Path | None = None, _seen: set[Path] | None = None
) -> list[str]:
    """Parse requirements.txt content, following `-r other.txt` includes."""
    seen = _seen if _seen is not None else set()
    packages: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()
        line = re.sub(r"\s+--hash=\S+", "", line).rstrip("\\ ").strip()
        include = _OPTION_RE.match(line)
        if include:
            if base_dir is not None:
                target = (base_dir / include.group(1).strip()).resolve()
                if target not in seen and target.is_file():
                    seen.add(target)
                    packages.extend(
                        parse_requirements_text(
                            target.read_text(encoding="utf-8-sig", errors="replace"),
                            target.parent,
                            seen,
                        )
                    )
            continue
        if line.startswith("-") or not line:
            continue
        packages.append(line)
    return packages


def normalize_name(requirement: str) -> str:
    name = re.split(r"[<>=!~;\[\s@(]", requirement.strip(), maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", name).lower()


def _unique(requirements: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in requirements:
        key = normalize_name(item)
        if key and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def local_module_names(scan: ProjectScan) -> set[str]:
    """Top-level names that belong to the project itself, so they are not on PyPI."""
    names: set[str] = set()
    for path in scan.python_files:
        parts = scan.rel(path).split("/")
        if parts[0] == "src" and len(parts) > 1:
            parts = parts[1:]
        names.add(Path(parts[0]).stem if len(parts) == 1 else parts[0])
    return names


def collect_imported_modules(scan: ProjectScan) -> set[str]:
    """Absolute imports found in non-test files, as dotted module names."""
    modules: set[str] = set()
    for _rel, tree in scan.project_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules.add(node.module)
    return modules


def guess_from_imports(scan: ProjectScan) -> DependencyInfo:
    local = local_module_names(scan)
    packages: set[str] = set()
    unresolved: set[str] = set()
    for module in collect_imported_modules(scan):
        top = module.split(".")[0]
        if is_stdlib(module) or top in local or top == "__future__":
            continue
        dist = dist_for(module)
        if dist is None:
            unresolved.add(module)
        else:
            packages.add(dist)
    ordered = sorted(packages, key=str.lower)
    return DependencyInfo(ordered, "imports", guessed=True, unresolved=tuple(sorted(unresolved)))


def detect_dependencies(root: Path, scan: ProjectScan, pyproject: dict) -> DependencyInfo:
    """Use requirements.txt first, then pyproject.toml, then a scan of the imports."""
    requirements = Path(root) / "requirements.txt"
    if requirements.is_file():
        text = requirements.read_text(encoding="utf-8-sig", errors="replace")
        packages = _unique(parse_requirements_text(text, requirements.parent, {requirements.resolve()}))
        if packages:
            return DependencyInfo(packages, "requirements.txt")
    declared = _unique(declared_dependencies(pyproject))
    if declared:
        return DependencyInfo(declared, "pyproject.toml")
    return guess_from_imports(scan)


def system_library_notes(packages: list[str]) -> list[str]:
    notes = []
    for requirement in packages:
        key = normalize_name(requirement)
        if key in NEEDS_SYSTEM_LIBS:
            notes.append(f"{key} needs {NEEDS_SYSTEM_LIBS[key]} installed on the build machine.")
    return notes
