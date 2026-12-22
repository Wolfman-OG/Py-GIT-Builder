"""The project profile: what Py Builder needs to know to package a project.

A profile is saved as `packager.toml` inside the user's project, so repeat builds
reuse the reviewed settings.
"""

from __future__ import annotations

import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

import tomli_w

from .versions import DEFAULT_VERSION, MIN_PYTHON, is_supported, normalize_version

PROFILE_FILENAME = "packager.toml"
SCHEMA_VERSION = 1
APP_TYPES = ("gui", "console", "web")

KNOWN_TARGETS = ("windows-x64", "macos-arm64", "macos-x64", "linux-x64")
_LIST_FIELDS = ("dependencies", "data_files", "hidden_imports", "extra_pip", "targets", "excludes", "exclude_files")


@dataclass
class ProjectProfile:
    name: str = ""
    version: str = "0.1.0"
    publisher: str = ""
    icon: str = ""
    entry_point: str = ""
    python_version: str = DEFAULT_VERSION
    app_type: str = "console"
    dependencies: list[str] = field(default_factory=list)
    data_files: list[str] = field(default_factory=list)
    hidden_imports: list[str] = field(default_factory=list)
    extra_pip: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=lambda: list(KNOWN_TARGETS))
    excludes: list[str] = field(default_factory=list)  # modules to leave out of the app to make it smaller
    exclude_files: list[str] = field(default_factory=list)  # file patterns to leave out of the bundle
    split_libs: bool = False  # Linux: ship the large Qt libraries as a separate file, finished by a first-run setup

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectProfile:
        """Build a profile from loose data, ignoring unknown keys and bad types."""
        known = {f.name for f in fields(cls)}
        profile = cls()
        for key, value in data.items():
            if key not in known:
                continue
            if key in _LIST_FIELDS:
                if isinstance(value, list):
                    setattr(profile, key, [str(item) for item in value])
            elif key == "split_libs":
                if isinstance(value, bool):
                    profile.split_libs = value
            elif isinstance(value, str):
                setattr(profile, key, value)
        return profile

    def validate(self, root: Path | None = None) -> list[str]:
        """Return a list of problems. An empty list means the profile can be saved."""
        problems: list[str] = []
        if not self.name.strip():
            problems.append("Enter an application name.")
        if not self.entry_point.strip():
            problems.append("Choose the entry point file that starts the app.")
        elif not self.entry_point.lower().endswith((".py", ".pyw")):
            problems.append("The entry point must be a .py or .pyw file.")
        elif root is not None and not (root / self.entry_point).is_file():
            problems.append(f"Entry point not found in the project: {self.entry_point}")
        if not is_supported(self.python_version):
            problems.append(
                f"Python {self.python_version or '?'} is not supported. "
                f"Use {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer, written like 3.13."
            )
        if self.app_type not in APP_TYPES:
            problems.append(f"The app type must be one of: {', '.join(APP_TYPES)}.")
        if self.icon.strip() and root is not None and not (root / self.icon).is_file():
            problems.append(f"Icon file not found in the project: {self.icon}")
        return problems


def save_profile(root: Path, profile: ProjectProfile) -> Path:
    """Write the profile to `packager.toml` in the project folder and return its path."""
    data = profile.to_dict()
    data["python_version"] = normalize_version(data["python_version"])
    path = Path(root) / PROFILE_FILENAME
    document = {"schema_version": SCHEMA_VERSION, "profile": data}
    path.write_bytes(tomli_w.dumps(document).encode("utf-8"))
    return path


def load_profile(root: Path) -> ProjectProfile | None:
    """Read a saved profile, or return None when there is none or it cannot be read."""
    path = Path(root) / PROFILE_FILENAME
    if not path.is_file():
        return None
    try:
        with path.open("rb") as handle:
            document = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return None
    table = document.get("profile")
    if not isinstance(table, dict):
        return None
    return ProjectProfile.from_dict(table)
