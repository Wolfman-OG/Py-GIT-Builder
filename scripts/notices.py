"""Print third-party notices for Py Builder's installed dependencies (run: python scripts/notices.py)."""

from __future__ import annotations

import re
import sys
from importlib import metadata

ROOT = "py-builder"


def requirement_name(text: str) -> str:
    return re.split(r"[\s;<>=!~\[(]", text, maxsplit=1)[0].lower().replace("_", "-")


def declared() -> list[str]:
    """Direct dependencies from pyproject.toml, so this works without installing Py Builder."""
    import tomllib
    from pathlib import Path

    data = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8"))
    return [requirement_name(r) for r in data["project"]["dependencies"]]


def collect(root: str = ROOT) -> dict[str, metadata.Distribution]:
    seen: dict[str, metadata.Distribution] = {}
    todo = declared()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        seen[name] = dist
        for req in dist.requires or []:
            if "extra ==" in req:
                continue
            todo.append(requirement_name(req))
    seen.pop(root, None)
    return seen


def licence_of(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expr = meta.get("License-Expression") or ""
    if expr:
        return expr
    for classifier in meta.get_all("Classifier") or []:
        if classifier.startswith("License ::"):
            return classifier.split("::")[-1].strip()
    text = (meta.get("License") or "").strip().splitlines()
    return text[0][:80] if text else "see project"


def render(dists: dict[str, metadata.Distribution]) -> str:
    lines = ["# Third-party notices", "", "Py Builder includes or depends on:", ""]
    for name in sorted(dists):
        dist = dists[name]
        home = dist.metadata.get("Home-page") or ""
        lines.append(f"* **{dist.metadata['Name']} {dist.version}**: {licence_of(dist)} {home}".rstrip())
    lines += [
        "",
        "PySide6 / Qt for Python is licensed under the LGPL v3. Its licence text and source are available",
        "from https://doc.qt.io/qtforpython/ . PyInstaller is GPL-2.0-or-later with an exception that",
        "allows bundling into any application.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.write(render(collect()))
