"""GitHub as Py Builder uses it: sign in, keep one private repository per project,
push the project, start a build, watch it and download the results.

Everything goes through the REST API with the user's own token, so no `git` program is
needed. Pushing uses the Git Data API (blobs, trees, commits), which also lets the
client skip files that have not changed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .http import GitHubUnreachable, Response, Transport, UrllibTransport

API = "https://api.github.com"
LOGIN = "https://github.com"
SCOPES = "repo workflow"  # create private repos, push, run and read workflows


class GitHubError(Exception):
    """A GitHub request failed. The message is written for the user."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


class AuthError(GitHubError):
    """Sign-in failed, expired or was refused."""


@dataclass
class DeviceCode:
    device_code: str
    user_code: str
    verification_uri: str
    interval: int
    expires_in: int


@dataclass
class PushResult:
    commit_sha: str | None  # None when nothing changed
    uploaded: int
    unchanged: int
    changed: bool


@dataclass
class RunInfo:
    id: int
    status: str  # queued, in_progress, completed
    conclusion: str | None  # success, failure, cancelled, ...
    html_url: str = ""
    jobs: list[dict] = field(default_factory=list)


def git_blob_sha(data: bytes) -> str:
    """The SHA-1 Git gives a file, so unchanged files can be recognised without uploading."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


_SECRET_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def check_secret_name(name: str) -> None:
    if not _SECRET_NAME.match(name) or name.startswith("GITHUB_"):
        raise GitHubError(f"{name!r} is not a valid secret name.")


def encrypt_secret(public_key_b64: str, value: str) -> str:
    """Encrypt a value the way GitHub requires: a libsodium sealed box, base64 encoded."""
    from base64 import b64decode, b64encode

    try:
        from nacl.public import PublicKey, SealedBox
    except ImportError as error:  # PyNaCl is a dependency, but fail clearly if it is missing
        raise GitHubError("The PyNaCl package is needed to upload signing secrets.") from error
    box = SealedBox(PublicKey(b64decode(public_key_b64)))
    return b64encode(box.encrypt(value.encode("utf-8"))).decode("ascii")


def repo_name_for(project_name: str) -> str:
    cleaned = _NAME_RE.sub("-", project_name.strip()).strip("-.")
    return (cleaned or "project")[:90] + "-builds"


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        transport: Transport | None = None,
        client_id: str = "",
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.token = token
        self.client_id = client_id
        self._transport = transport or UrllibTransport()
        self._sleep = sleep

    # ---- plumbing ---------------------------------------------------------

    def _headers(self, auth: bool = True) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "py-builder",
        }
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _call(self, method: str, path: str, body: dict | None = None, ok=(200, 201, 202, 204)) -> Response:
        url = path if path.startswith("http") else API + path
        data = json.dumps(body).encode() if body is not None else None
        headers = self._headers()
        if data is not None:
            headers["Content-Type"] = "application/json"
        response = self._transport.request(method, url, headers, data)
        if response.status in ok:
            return response
        raise self._error(response)

    @staticmethod
    def _message(response: Response) -> str:
        try:
            return str(json.loads(response.body or b"{}").get("message", "")).strip()
        except (ValueError, AttributeError):
            return ""

    def _error(self, response: Response) -> GitHubError:
        detail = self._message(response)
        status = response.status
        if status == 401:
            return AuthError("GitHub no longer accepts this sign-in. Sign in again.", status)
        if status == 403 and response.headers.get("x-ratelimit-remaining") == "0":
            return GitHubError("GitHub's request limit was reached. Wait a few minutes and try again.", status)
        if status == 403:
            return GitHubError(f"GitHub refused this action ({detail or 'forbidden'}). "
                               "Check that the sign-in has permission for this repository.", status)
        if status == 404:
            return GitHubError(f"GitHub could not find that ({detail or 'not found'}).", status)
        if status == 409 or status == 422:
            return GitHubError(f"GitHub rejected the request: {detail or status}.", status)
        return GitHubError(f"GitHub returned an error {status}: {detail}".strip().rstrip(":"), status)

    def _json(self, method: str, path: str, body: dict | None = None, ok=(200, 201, 202, 204)):
        response = self._call(method, path, body, ok)
        return json.loads(response.body) if response.body else {}

    # ---- sign in (device flow) -------------------------------------------

    def _form_post(self, url: str, fields: dict[str, str]) -> dict:
        from urllib.parse import urlencode

        headers = {"Accept": "application/json", "User-Agent": "py-builder",
                   "Content-Type": "application/x-www-form-urlencoded"}
        response = self._transport.request("POST", url, headers, urlencode(fields).encode())
        if response.status != 200:
            raise GitHubError(f"GitHub sign-in failed ({response.status}).", response.status)
        return json.loads(response.body or b"{}")

    def start_device_login(self) -> DeviceCode:
        if not self.client_id:
            raise AuthError("No GitHub app is set up for sign-in yet. Add its Client ID in the settings.")
        data = self._form_post(f"{LOGIN}/login/device/code", {"client_id": self.client_id, "scope": SCOPES})
        if "device_code" not in data:
            raise AuthError(data.get("error_description") or "GitHub did not start the sign-in.")
        return DeviceCode(
            data["device_code"], data["user_code"], data["verification_uri"],
            int(data.get("interval", 5)), int(data.get("expires_in", 900)),
        )

    def finish_device_login(self, code: DeviceCode, cancelled: Callable[[], bool] = lambda: False) -> str:
        """Wait for the user to approve the code, then keep and return the token."""
        interval = max(code.interval, 1)
        deadline = time.monotonic() + code.expires_in
        while True:
            if cancelled():
                raise AuthError("Sign-in cancelled.")
            self._sleep(interval)
            data = self._form_post(
                f"{LOGIN}/login/oauth/access_token",
                {
                    "client_id": self.client_id,
                    "device_code": code.device_code,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                },
            )
            if "access_token" in data:
                self.token = data["access_token"]
                return self.token
            error = data.get("error", "")
            if error == "authorization_pending":
                pass
            elif error == "slow_down":
                interval = int(data.get("interval", interval + 5))
            elif error == "expired_token":
                raise AuthError("The sign-in code expired. Start again.")
            elif error == "access_denied":
                raise AuthError("Sign-in was declined on GitHub.")
            else:
                raise AuthError(data.get("error_description") or f"GitHub sign-in failed ({error or 'unknown'}).")
            if time.monotonic() > deadline + 5:
                raise AuthError("The sign-in code expired. Start again.")

    def current_user(self) -> str:
        return self._json("GET", "/user")["login"]

    # ---- repository -------------------------------------------------------

    def get_repo(self, full_name: str) -> dict | None:
        try:
            return self._json("GET", f"/repos/{full_name}")
        except GitHubError as error:
            if error.status == 404:
                return None
            raise

    def ensure_repo(self, owner: str, name: str) -> tuple[dict, bool]:
        """Return (repo, created). The repository is private and made on first use."""
        existing = self.get_repo(f"{owner}/{name}")
        if existing is not None:
            return existing, False
        repo = self._json(
            "POST", "/user/repos",
            {"name": name, "private": True, "auto_init": True,
             "description": "Builds made with Py Builder"},
        )
        return repo, True

    def delete_repo(self, full_name: str) -> None:
        """Delete a repository. Needs the `delete_repo` permission, which sign-in does not ask for."""
        self._call("DELETE", f"/repos/{full_name}", ok=(204,))

    # ---- secrets ----------------------------------------------------------

    def put_secrets(self, full_name: str, secrets: dict[str, str]) -> list[str]:
        """Encrypt each value with the repository's public key and store it as an Actions secret.

        Values are encrypted on this computer; GitHub never receives them in readable form.
        Returns the names that were stored.
        """
        if not secrets:
            return []
        key = self._json("GET", f"/repos/{full_name}/actions/secrets/public-key")
        stored = []
        for name, value in secrets.items():
            check_secret_name(name)
            self._call(
                "PUT", f"/repos/{full_name}/actions/secrets/{name}",
                {"encrypted_value": encrypt_secret(key["key"], value), "key_id": key["key_id"]},
                ok=(201, 204),
            )
            stored.append(name)
        return stored

    def list_secret_names(self, full_name: str) -> list[str]:
        data = self._json("GET", f"/repos/{full_name}/actions/secrets?per_page=100")
        return [item["name"] for item in data.get("secrets", [])]

    def delete_secrets(self, full_name: str, names: list[str]) -> None:
        for name in names:
            check_secret_name(name)
            self._call("DELETE", f"/repos/{full_name}/actions/secrets/{name}", ok=(204, 404))

    # ---- pushing files ----------------------------------------------------

    def push_files(
        self,
        full_name: str,
        branch: str,
        files: dict[str, bytes],
        message: str,
        modes: dict[str, str] | None = None,
        on_log: Callable[[str], None] = lambda _m: None,
    ) -> PushResult:
        """Make the branch hold exactly `files`. Unchanged files are not uploaded again."""
        modes = modes or {}
        ref = self._json("GET", f"/repos/{full_name}/git/ref/heads/{branch}")
        head = ref["object"]["sha"]
        commit = self._json("GET", f"/repos/{full_name}/git/commits/{head}")
        existing_tree = self._json("GET", f"/repos/{full_name}/git/trees/{commit['tree']['sha']}?recursive=1")
        if existing_tree.get("truncated"):
            on_log("The repository is large; every file will be checked again.")
        known = {e["path"]: e["sha"] for e in existing_tree.get("tree", []) if e.get("type") == "blob"}

        entries, uploaded, unchanged = [], 0, 0
        for path in sorted(files):
            data = files[path]
            sha = git_blob_sha(data)
            if known.get(path) != sha:
                blob = self._json(
                    "POST", f"/repos/{full_name}/git/blobs",
                    {"content": base64.b64encode(data).decode(), "encoding": "base64"},
                )
                sha = blob["sha"]
                uploaded += 1
            else:
                unchanged += 1
            entries.append({"path": path, "mode": modes.get(path, "100644"), "type": "blob", "sha": sha})

        if set(known) == set(files) and uploaded == 0:
            return PushResult(None, 0, unchanged, False)

        tree = self._json("POST", f"/repos/{full_name}/git/trees", {"tree": entries})
        new_commit = self._json(
            "POST", f"/repos/{full_name}/git/commits",
            {"message": message, "tree": tree["sha"], "parents": [head]},
        )
        self._json(
            "PATCH", f"/repos/{full_name}/git/refs/heads/{branch}",
            {"sha": new_commit["sha"], "force": False},
        )
        return PushResult(new_commit["sha"], uploaded, unchanged, True)

    def resolve_action_pins(self, actions: dict[str, str]) -> dict[str, str]:
        """Turn "owner/name@tag" into "owner/name@<commit> # tag", using the user's sign-in."""
        pins: dict[str, str] = {}
        for ref in actions.values():
            repo, _, tag = ref.partition("@")
            data = self._json("GET", f"/repos/{repo}/git/ref/tags/{tag}")
            obj = data["object"]
            if obj["type"] == "tag":  # annotated tag: follow it to the commit
                obj = self._json("GET", f"/repos/{repo}/git/tags/{obj['sha']}")["object"]
            pins[ref] = f"{repo}@{obj['sha']} # {tag}"
        return pins

    # ---- running builds ---------------------------------------------------

    def dispatch(self, full_name: str, workflow: str, branch: str, inputs: dict[str, str]) -> None:
        self._call(
            "POST", f"/repos/{full_name}/actions/workflows/{workflow}/dispatches",
            {"ref": branch, "inputs": inputs}, ok=(204,),
        )

    def find_run(self, full_name: str, workflow: str, branch: str, request_id: str) -> RunInfo | None:
        data = self._json(
            "GET",
            f"/repos/{full_name}/actions/workflows/{workflow}/runs"
            f"?event=workflow_dispatch&branch={branch}&per_page=20",
        )
        for run in data.get("workflow_runs", []):
            if request_id in (run.get("display_title") or run.get("name") or ""):
                return self._run_info(run)
        return None

    @staticmethod
    def _run_info(run: dict) -> RunInfo:
        return RunInfo(run["id"], run["status"], run.get("conclusion"), run.get("html_url", ""))

    def get_run(self, full_name: str, run_id: int) -> RunInfo:
        info = self._run_info(self._json("GET", f"/repos/{full_name}/actions/runs/{run_id}"))
        jobs = self._json("GET", f"/repos/{full_name}/actions/runs/{run_id}/jobs?per_page=50")
        info.jobs = jobs.get("jobs", [])
        return info

    def cancel_run(self, full_name: str, run_id: int) -> None:
        self._call("POST", f"/repos/{full_name}/actions/runs/{run_id}/cancel", ok=(202, 409))

    def job_log_tail(self, full_name: str, job_id: int, lines: int = 40) -> str:
        """The end of a job's log. GitHub answers with a redirect to the text."""
        response = self._transport.request(
            "GET", f"{API}/repos/{full_name}/actions/jobs/{job_id}/logs", self._headers(), None
        )
        if response.status in (301, 302, 307) and response.headers.get("location"):
            response = self._transport.request("GET", response.headers["location"], self._headers(auth=False), None)
        if response.status != 200:
            return ""
        text = response.body.decode("utf-8", errors="replace")
        return "\n".join(text.splitlines()[-lines:])

    def list_artifacts(self, full_name: str, run_id: int) -> list[dict]:
        data = self._json("GET", f"/repos/{full_name}/actions/runs/{run_id}/artifacts?per_page=50")
        return [a for a in data.get("artifacts", []) if not a.get("expired")]

    def download_artifact(self, full_name: str, artifact_id: int) -> bytes:
        """Download an artifact's zip. The file lives on another host, so the token is not sent there."""
        response = self._transport.request(
            "GET", f"{API}/repos/{full_name}/actions/artifacts/{artifact_id}/zip", self._headers(), None
        )
        if response.status in (301, 302, 307) and response.headers.get("location"):
            response = self._transport.request("GET", response.headers["location"], self._headers(auth=False), None)
        if response.status != 200:
            raise self._error(response)
        return response.body


__all__ = [
    "AuthError", "DeviceCode", "GitHubClient", "GitHubError", "GitHubUnreachable",
    "PushResult", "RunInfo", "check_secret_name", "encrypt_secret", "git_blob_sha", "repo_name_for",
]
