"""Which Python versions Py Builder accepts.

Any CPython version at or above MIN_PYTHON is accepted, so a new release such as
3.15 works without a code change. KNOWN_VERSIONS only feeds the suggestions in the
GUI and the default pick; add a new line there when a version ships.
"""

from __future__ import annotations

import re

from packaging.specifiers import InvalidSpecifier, SpecifierSet

MIN_PYTHON: tuple[int, int] = (3, 12)
KNOWN_VERSIONS: tuple[str, ...] = ("3.12", "3.13", "3.14")
DEFAULT_VERSION = "3.13"

_VERSION_RE = re.compile(r"^\s*(\d+)\.(\d+)(?:\.\d+)?\s*$")


def _parse(text: str) -> tuple[int, int] | None:
    match = _VERSION_RE.match(text or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def is_supported(text: str) -> bool:
    """True for any "major.minor" at or above the minimum version."""
    parsed = _parse(text)
    return parsed is not None and parsed >= MIN_PYTHON


def normalize_version(text: str) -> str:
    """Reduce "3.13.1" to "3.13". Returns the input unchanged when it is not a version."""
    parsed = _parse(text)
    if parsed is None:
        return text
    return f"{parsed[0]}.{parsed[1]}"


def pick_from_requires(requires_python: str | None) -> str:
    """Choose a build version allowed by a project's `requires-python` setting.

    Prefers the default, then the lowest known version that fits. Falls back to the
    default when the setting is missing, invalid or excludes every known version.
    """
    if not requires_python:
        return DEFAULT_VERSION
    try:
        spec = SpecifierSet(requires_python)
    except InvalidSpecifier:
        return DEFAULT_VERSION
    ordered = [DEFAULT_VERSION] + [v for v in KNOWN_VERSIONS if v != DEFAULT_VERSION]
    for version in ordered:
        if spec.contains(f"{version}.0"):
            return version
    return DEFAULT_VERSION
