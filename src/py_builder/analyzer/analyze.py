"""Analyze a project folder and describe what Py Builder found."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from ..config import ProjectProfile, load_profile, pick_from_requires
from .apptype import detect_app_type
from .assets import find_data_files, find_icon
from .dependencies import collect_imported_modules, detect_dependencies, system_library_notes
from .entrypoint import EntryCandidate, find_entry_points, is_ambiguous
from .hints import find_hidden_imports
from .pyproject import (
    project_author,
    project_name,
    project_version,
    read_pyproject,
    requires_python,
    resolve_module_file,
    script_targets,
)
from .scan import ProjectScan

LEVEL_ORDER = {"error": 0, "warning": 1, "info": 2}


@dataclass(frozen=True)
class Finding:
    level: str  # "error", "warning" or "info"
    message: str


@dataclass
class AnalysisResult:
    root: Path
    detected_profile: ProjectProfile
    profile: ProjectProfile
    entry_candidates: list[EntryCandidate] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    from_saved: bool = False
    dependency_source: str = ""


def _find_version(scan: ProjectScan) -> str:
    """Look for a top-level `__version__ = "x"` in the project's code."""
    for _rel, tree in scan.project_trees():
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            if not any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets):
                continue
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return node.value.value
    return ""


def _list_preview(items: list[str], limit: int = 4) -> str:
    shown = ", ".join(items[:limit])
    return shown if len(items) <= limit else f"{shown} and {len(items) - limit} more"


def analyze_project(root: str | Path, use_saved: bool = True) -> AnalysisResult:
    """Scan a project folder and return a profile plus findings for the review screen.

    When the folder holds a saved `packager.toml` and `use_saved` is true, the saved
    values replace the detected ones. The detected profile is still returned so the
    review screen can offer to reset to it.
    """
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"Not a folder: {root}")

    scan = ProjectScan.build(root)
    pyproject = read_pyproject(root)
    findings: list[Finding] = []

    if not scan.python_files:
        findings.append(Finding("error", "No Python files were found in this folder."))
    for path in scan.syntax_errors:
        findings.append(
            Finding("warning", f"{scan.rel(path)} has syntax errors and could not be analyzed.")
        )

    # Entry point
    script_files = [
        f for f in (resolve_module_file(root, m) for m in script_targets(pyproject)) if f
    ]
    candidates = find_entry_points(scan, script_files)
    entry = candidates[0].path if candidates else ""
    if not candidates:
        if scan.python_files:
            findings.append(
                Finding("error", "No entry point was found. Choose the file that starts your app.")
            )
    elif is_ambiguous(candidates):
        names = ", ".join(c.path for c in candidates[:3])
        findings.append(
            Finding("warning", f"Several files could start the app ({names}). Check the entry point.")
        )
    else:
        findings.append(Finding("info", f"Entry point: {entry}."))

    # Dependencies
    deps = detect_dependencies(root, scan, pyproject)
    if deps.guessed:
        findings.append(
            Finding(
                "warning",
                "No requirements.txt or pyproject.toml dependencies were found. The list was "
                "guessed from imports, so check the package names.",
            )
        )
    else:
        findings.append(
            Finding("info", f"Read {len(deps.packages)} dependencies from {deps.source}.")
        )
    for module in deps.unresolved:
        findings.append(
            Finding("warning", f"Could not tell which package provides '{module}'. Add it by hand.")
        )
    for note in system_library_notes(deps.packages):
        findings.append(Finding("warning", note))

    # App type
    app_type, evidence = detect_app_type(scan)
    if app_type == "gui":
        findings.append(Finding("info", f"Looks like a GUI app (imports {evidence})."))
    elif app_type == "web":
        findings.append(
            Finding(
                "warning",
                f"Looks like a web app (imports {evidence}). It will be packaged as a program "
                "that starts a local server, so check this is what you want.",
            )
        )
    else:
        findings.append(Finding("info", "Looks like a console app."))

    # Data files and icon
    data_files = find_data_files(scan)
    if data_files:
        count = len(data_files)
        noun = "data item" if count == 1 else "data items"
        findings.append(
            Finding("info", f"Found {count} {noun} to bundle: {_list_preview(data_files)}.")
        )
    icon = find_icon(scan)

    # Hidden imports
    imported_tops = {m.split(".")[0] for m in collect_imported_modules(scan)}
    hidden, hidden_findings = find_hidden_imports(scan, imported_tops)
    findings.extend(Finding(level, message) for level, message in hidden_findings)

    # Metadata
    name = project_name(pyproject) or root.name
    version = project_version(pyproject) or _find_version(scan) or "0.1.0"
    python_version = pick_from_requires(requires_python(pyproject))

    detected = ProjectProfile(
        name=name,
        version=version,
        publisher=project_author(pyproject),
        icon=icon,
        entry_point=entry,
        python_version=python_version,
        app_type=app_type,
        dependencies=list(deps.packages),
        data_files=data_files,
        hidden_imports=hidden,
        extra_pip=[],
    )

    profile = detected
    from_saved = False
    if use_saved:
        saved = load_profile(root)
        if saved is not None:
            profile = saved
            from_saved = True
            findings.insert(0, Finding("info", "Loaded your saved settings from packager.toml."))
            if saved.entry_point and not (root / saved.entry_point).is_file():
                findings.append(
                    Finding(
                        "warning",
                        f"The saved entry point {saved.entry_point} no longer exists in the project.",
                    )
                )

    findings.sort(key=lambda f: LEVEL_ORDER[f.level])
    return AnalysisResult(
        root=root,
        detected_profile=detected,
        profile=profile,
        entry_candidates=candidates,
        findings=findings,
        from_saved=from_saved,
        dependency_source=deps.source,
    )
