"""Passwords for signing, kept in the operating system's keychain (never in a file).

Certificates themselves are not stored: only their location is remembered, and the file is read
when a build uploads it. Without a keychain the passwords last for this session only.
"""

from __future__ import annotations

SERVICE = "py-builder-signing"


class PasswordStore:
    def __init__(self, backend=None) -> None:
        self._memory: dict[str, str] = {}
        self._keyring = backend if backend is not None else self._load()

    @staticmethod
    def _load():
        try:
            import keyring

            return keyring
        except Exception:
            return None

    @property
    def persistent(self) -> bool:
        return self._keyring is not None

    def get(self, project: str, name: str) -> str:
        key = f"{project}|{name}"
        if self._keyring is not None:
            try:
                value = self._keyring.get_password(SERVICE, key)
                if value is not None:
                    return value
            except Exception:
                pass
        return self._memory.get(key, "")

    def set(self, project: str, name: str, value: str) -> None:
        key = f"{project}|{name}"
        if not value:
            self.delete(project, name)
            return
        self._memory[key] = value
        if self._keyring is not None:
            try:
                self._keyring.set_password(SERVICE, key, value)
            except Exception:
                pass

    def delete(self, project: str, name: str) -> None:
        key = f"{project}|{name}"
        self._memory.pop(key, None)
        if self._keyring is not None:
            try:
                self._keyring.delete_password(SERVICE, key)
            except Exception:
                pass
