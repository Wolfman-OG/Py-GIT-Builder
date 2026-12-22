"""A small HTTP layer for the GitHub client.

The client talks to a `Transport`, so tests can supply canned answers and the app can
use the standard library. Redirects are not followed automatically: GitHub sends
artifact downloads to another host, and the sign-in token must not go along.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Response:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)


class Transport(Protocol):
    def request(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None = None
    ) -> Response: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401
        return None


class UrllibTransport:
    """The real transport, built on urllib (no extra packages needed)."""

    def __init__(self, timeout: float = 60.0) -> None:
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def request(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None = None
    ) -> Response:
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with self._opener.open(req, timeout=self.timeout) as reply:
                return Response(reply.status, reply.read(), {k.lower(): v for k, v in reply.headers.items()})
        except urllib.error.HTTPError as error:
            return Response(error.code, error.read(), {k.lower(): v for k, v in error.headers.items()})
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise GitHubUnreachable(f"Could not reach GitHub: {getattr(error, 'reason', error)}") from error


class GitHubUnreachable(Exception):
    """The network is down or GitHub did not answer."""
