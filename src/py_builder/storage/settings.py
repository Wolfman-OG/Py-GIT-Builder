"""Small JSON settings file: theme choice and recent project folders.

Secrets such as GitHub tokens never go here; they use the OS keychain.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

MAX_RECENT = 5
THEME_VALUES = ("system", "light", "dark")


def config_dir() -> Path:
    override = os.environ.get("PY_BUILDER_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "py-builder"


@dataclass
class Settings:
    theme: str = "system"
    recent_folders: list[str] = field(default_factory=list)
    github_client_id: str = ""
    github_login: str = ""  # shown in the window; the token itself lives in the keychain
    upload_consent: bool = False  # the user has agreed that source is pushed to their private repository
    signing: dict = field(default_factory=dict)  # per project folder: signing choices (no passwords)

    @staticmethod
    def path() -> Path:
        return config_dir() / "settings.json"

    @classmethod
    def load(cls) -> Settings:
        try:
            data = json.loads(cls.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        theme = data.get("theme")
        recent = data.get("recent_folders")
        return cls(
            theme=theme if theme in THEME_VALUES else "system",
            recent_folders=[str(p) for p in recent][:MAX_RECENT] if isinstance(recent, list) else [],
            github_client_id=str(data.get("github_client_id") or ""),
            github_login=str(data.get("github_login") or ""),
            upload_consent=bool(data.get("upload_consent")),
            signing=data.get("signing") if isinstance(data.get("signing"), dict) else {},
        )

    def save(self) -> None:
        """Write the settings. A failure is ignored, because losing a preference is harmless."""
        try:
            path = self.path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "theme": self.theme,
                        "recent_folders": self.recent_folders,
                        "github_client_id": self.github_client_id,
                        "github_login": self.github_login,
                        "upload_consent": self.upload_consent,
                        "signing": self.signing,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def add_recent(self, folder: str | Path) -> None:
        text = str(folder)
        self.recent_folders = [text] + [p for p in self.recent_folders if p != text]
        del self.recent_folders[MAX_RECENT:]
        self.save()
