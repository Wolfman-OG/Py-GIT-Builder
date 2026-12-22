"""Read the parts of pyproject.toml that Py Builder cares about."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any


def read_pyproject(root: Path) -> dict[str, Any]:
    path = Path(root) / "pyproject.toml"
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _poetry(data: dict[str, Any]) -> dict[str, Any]:
    tool = data.get("tool")
    poetry = tool.get("poetry") if isinstance(tool, dict) else None
    return poetry if isinstance(poetry, dict) else {}


def _project(data: dict[str, Any]) -> dict[str, Any]:
    project = data.get("project")
    return project if isinstance(project, dict) else {}


def project_name(data: dict[str, Any]) -> str:
    name = _project(data).get("name") or _poetry(data).get("name")
    return name if isinstance(name, str) else ""


def project_version(data: dict[str, Any]) -> str:
    version = _project(data).get("version") or _poetry(data).get("version")
    return version if isinstance(version, str) else ""


def project_author(data: dict[str, Any]) -> str:
    authors = _project(data).get("authors")
    if isinstance(authors, list) and authors:
        first = authors[0]
        if isinstance(first, dict) and isinstance(first.get("name"), str):
            return first["name"]
    poetry_authors = _poetry(data).get("authors")
    if isinstance(poetry_authors, list) and poetry_authors and isinstance(poetry_authors[0], str):
        return re.sub(r"\s*<[^>]*>\s*$", "", poetry_authors[0]).strip()
    return ""


def requires_python(data: dict[str, Any]) -> str | None:
    value = _project(data).get("requires-python")
    if isinstance(value, str):
        return value
    poetry_python = _poetry(data).get("dependencies", {})
    if isinstance(poetry_python, dict) and isinstance(poetry_python.get("python"), str):
        spec = poetry_python["python"]
        # Poetry's caret form (^3.12) means ">=3.12,<4".
        if spec.startswith("^"):
            return f">={spec[1:]},<4"
        return spec
    return None


def declared_dependencies(data: dict[str, Any]) -> list[str]:
    deps = _project(data).get("dependencies")
    if isinstance(deps, list):
        return [str(item) for item in deps]
    poetry_deps = _poetry(data).get("dependencies")
    if isinstance(poetry_deps, dict):
        return [name for name in poetry_deps if name.lower() != "python"]
    return []


def script_targets(data: dict[str, Any]) -> list[str]:
    """Return module paths behind console and GUI scripts, like "notes.app"."""
    tables: list[Any] = [
        _project(data).get("scripts"),
        _project(data).get("gui-scripts"),
        _poetry(data).get("scripts"),
    ]
    modules: list[str] = []
    for table in tables:
        if not isinstance(table, dict):
            continue
        for target in table.values():
            if isinstance(target, str):
                module = target.split(":", 1)[0].strip()
                if module:
                    modules.append(module)
    return modules


def resolve_module_file(root: Path, module: str) -> Path | None:
    """Find the source file for a dotted module name, checking the root and `src/`."""
    parts = module.split(".")
    for base in (Path(root), Path(root) / "src"):
        target = base.joinpath(*parts)
        if target.with_suffix(".py").is_file():
            return target.with_suffix(".py")
        if (target / "__init__.py").is_file():
            return target / "__init__.py"
    return None
