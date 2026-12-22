"""Where the GitHub sign-in token is kept: the operating system's keychain.

The token is never written to a config file. If no keychain is available the token is
held in memory for this session only, and the app tells the user.
"""

from __future__ import annotations

SERVICE = "py-builder"
ACCOUNT = "github-token"


class TokenStore:
    def __init__(self, backend=None) -> None:
        self._memory: str | None = None
        self._keyring = backend if backend is not None else self._load_keyring()

    @staticmethod
    def _load_keyring():
        try:
            import keyring

            return keyring
        except Exception:  # not installed, or no usable backend
            return None

    @property
    def persistent(self) -> bool:
        """True when the token survives closing the app."""
        return self._keyring is not None

    def load(self) -> str | None:
        if self._keyring is not None:
            try:
                value = self._keyring.get_password(SERVICE, ACCOUNT)
                if value:
                    return value
            except Exception:
                pass
        return self._memory

    def save(self, token: str) -> bool:
        """Store the token. Returns True if it went to the keychain."""
        self._memory = token
        if self._keyring is not None:
            try:
                self._keyring.set_password(SERVICE, ACCOUNT, token)
                return True
            except Exception:
                return False
        return False

    def clear(self) -> None:
        self._memory = None
        if self._keyring is not None:
            try:
                self._keyring.delete_password(SERVICE, ACCOUNT)
            except Exception:
                pass
