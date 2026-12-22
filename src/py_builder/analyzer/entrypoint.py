"""Find the file that starts an app."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from .scan import ProjectScan, is_test_path

NAME_SCORES = {
    "main.py": 100,
    "__main__.py": 90,
    "app.py": 80,
    "run.py": 70,
    "cli.py": 60,
    "manage.py": 50,
}
GUARD_SCORE = 30
SCRIPT_SCORE = 50
DEPTH_PENALTY = 10
AMBIGUITY_MARGIN = 10
_NEVER_ENTRY = {"setup.py", "conftest.py"}


@dataclass(frozen=True)
class EntryCandidate:
    path: str
    score: int
    reasons: tuple[str, ...]


def _is_main_test(test: ast.expr) -> bool:
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.Eq):
        return False
    left, right = test.left, test.comparators[0]

    def is_name(node: ast.expr) -> bool:
        return isinstance(node, ast.Name) and node.id == "__name__"

    def is_main(node: ast.expr) -> bool:
        return isinstance(node, ast.Constant) and node.value == "__main__"

    return (is_name(left) and is_main(right)) or (is_main(left) and is_name(right))


def has_main_guard(tree: ast.Module) -> bool:
    """True when the module has a top-level `if __name__ == "__main__":` block."""
    return any(isinstance(node, ast.If) and _is_main_test(node.test) for node in tree.body)


def find_entry_points(
    scan: ProjectScan, script_files: list[Path] | None = None
) -> list[EntryCandidate]:
    """Rank the files that could start the app, best first."""
    script_rels = {scan.rel(p) for p in (script_files or []) if p.is_relative_to(scan.root)}
    candidates: list[EntryCandidate] = []
    for path in scan.python_files:
        rel = scan.rel(path)
        name = path.name.lower()
        if is_test_path(rel) or name in _NEVER_ENTRY:
            continue
        score = 0
        reasons: list[str] = []
        if name in NAME_SCORES:
            score += NAME_SCORES[name]
            reasons.append(f"named {name}")
        tree = scan.trees.get(path)
        if tree is not None and has_main_guard(tree):
            score += GUARD_SCORE
            reasons.append('has an if __name__ == "__main__" block')
        if tree is None:
            reasons.append("has syntax errors, so it was ranked by name only")
        if rel in script_rels:
            score += SCRIPT_SCORE
            reasons.append("is a script target in pyproject.toml")
        if not reasons or (tree is None and name not in NAME_SCORES):
            continue
        depth = len(rel.split("/")) - 1
        score -= DEPTH_PENALTY * depth
        candidates.append(EntryCandidate(rel, score, tuple(reasons)))
    candidates.sort(key=lambda c: (-c.score, c.path))
    return candidates


def is_ambiguous(candidates: list[EntryCandidate]) -> bool:
    """True when the best two candidates are too close to pick between safely."""
    return len(candidates) > 1 and candidates[0].score - candidates[1].score < AMBIGUITY_MARGIN
