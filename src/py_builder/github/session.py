"""The signed-in GitHub account for this app: the keychain token plus a few settings."""

from __future__ import annotations

from ..storage import Settings
from .client import GitHubClient
from .http import Transport
from .tokens import TokenStore


class GitHubSession:
    def __init__(
        self,
        settings: Settings,
        tokens: TokenStore | None = None,
        transport: Transport | None = None,
    ) -> None:
        self.settings = settings
        self.tokens = tokens or TokenStore()
        self.transport = transport
        self._token = self.tokens.load()

    @property
    def signed_in(self) -> bool:
        return bool(self._token)

    @property
    def login(self) -> str:
        return self.settings.github_login

    def client(self) -> GitHubClient:
        return GitHubClient(self._token, self.transport, client_id=self.settings.github_client_id)

    def sign_in(self, token: str, login: str) -> bool:
        """Keep the token. Returns True when it went to the keychain (survives a restart)."""
        self._token = token
        self.settings.github_login = login
        self.settings.save()
        return self.tokens.save(token)

    def sign_out(self) -> None:
        self._token = None
        self.tokens.clear()
        self.settings.github_login = ""
        self.settings.save()
