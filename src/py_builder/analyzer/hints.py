"""Hidden imports: modules PyInstaller cannot see by reading the code."""

from __future__ import annotations

import ast

from .imports_map import is_stdlib
from .scan import ProjectScan

# Packages whose submodules are loaded dynamically and are commonly missed.
PACKAGE_HINTS: dict[str, list[str]] = {
    "uvicorn": [
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.lifespan.on",
    ],
    "tiktoken": ["tiktoken_ext", "tiktoken_ext.openai_public"],
}

_DYNAMIC_IMPORT_CALLS = {("importlib", "import_module"), (None, "__import__")}
_PLUGIN_CALLS = {"iter_modules", "walk_packages", "entry_points"}


def _call_target(node: ast.Call) -> tuple[str | None, str] | None:
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id, func.attr
    if isinstance(func, ast.Name):
        return None, func.id
    return None


def find_hidden_imports(
    scan: ProjectScan, imported_tops: set[str]
) -> tuple[list[str], list[tuple[str, str]]]:
    """Return (hidden imports to add, findings).

    Findings are (level, message) pairs. A literal `importlib.import_module("x")` is
    added directly. A computed name or a plugin scan cannot be resolved, so it becomes
    a warning that points to the file and line.
    """
    hidden: set[str] = set()
    findings: list[tuple[str, str]] = []
    for top, modules in PACKAGE_HINTS.items():
        if top in imported_tops:
            hidden.update(modules)
    for rel, tree in scan.project_trees():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            target = _call_target(node)
            if target is None:
                continue
            if target in _DYNAMIC_IMPORT_CALLS:
                arg = node.args[0] if node.args else None
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if not is_stdlib(arg.value):
                        hidden.add(arg.value)
                else:
                    findings.append(
                        (
                            "warning",
                            f"{rel}:{node.lineno} imports a module by a computed name. "
                            "Add the modules it can load to Hidden imports.",
                        )
                    )
            elif target[1] in _PLUGIN_CALLS:
                findings.append(
                    (
                        "warning",
                        f"{rel}:{node.lineno} looks up plugins at run time ({target[1]}). "
                        "List the plugin modules under Hidden imports.",
                    )
                )
    return sorted(hidden), findings
