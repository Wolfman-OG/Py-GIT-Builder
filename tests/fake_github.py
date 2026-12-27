"""A tiny in-memory GitHub, used as the transport in tests. It never touches the network."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import zipfile
from urllib.parse import parse_qs, urlparse

from py_builder.github import Response, git_blob_sha

BLOB_HOST = "https://blob.example.net/"


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


class FakeGitHub:
    def __init__(self, token: str = "tok123", login: str = "octo") -> None:
        self.token, self.login = token, login
        self.calls: list[tuple[str, str, dict]] = []
        self.repos: dict[str, dict] = {}
        self.blobs: dict[str, bytes] = {}
        self.trees: dict[str, list[dict]] = {}
        self.commits: dict[str, dict] = {}
        self.refs: dict[str, str] = {}
        self.dispatches: list[dict] = []
        self.runs: dict[int, dict] = {}
        self.polls_until_done = 2
        self.fail_targets: set[str] = set()
        self.dispatch_404s = 0
        self.cancelled_runs: list[int] = []
        # secrets: a real key pair, so tests can decrypt what was uploaded
        from nacl.public import PrivateKey

        self.secret_key = PrivateKey.generate()
        self.secrets: dict[str, bytes] = {}
        # device flow
        self.device_replies: list[dict] = []

    # helpers ---------------------------------------------------------------

    def ok(self, data, status=200, headers=None) -> Response:
        return Response(status, json.dumps(data).encode(), headers or {})

    def err(self, status, message="nope", headers=None) -> Response:
        return Response(status, json.dumps({"message": message}).encode(), headers or {})

    def request(self, method, url, headers, body=None) -> Response:
        parsed = urlparse(url)
        path, query = parsed.path, parse_qs(parsed.query)
        payload = {}
        if body and headers.get("Content-Type") == "application/json":
            payload = json.loads(body)
        elif body:
            payload = {k: v[0] for k, v in parse_qs(body.decode()).items()}
        self.calls.append((method, url, dict(headers)))

        if url.startswith(BLOB_HOST):
            return self._blob_download(url, headers)
        if parsed.netloc == "github.com":
            return self._login(path, payload)
        if headers.get("Authorization") != f"Bearer {self.token}":
            return self.err(401, "Bad credentials")
        return self._api(method, path, query, payload)

    # sign-in ---------------------------------------------------------------

    def _login(self, path, payload) -> Response:
        if path == "/login/device/code":
            return self.ok({"device_code": "dev1", "user_code": "ABCD-1234",
                            "verification_uri": "https://github.com/login/device",
                            "interval": 1, "expires_in": 900})
        if path == "/login/oauth/access_token":
            reply = self.device_replies.pop(0) if self.device_replies else {"access_token": self.token}
            return self.ok(reply)
        return self.err(404)

    # api -------------------------------------------------------------------

    def _api(self, method, path, query, payload) -> Response:
        if path == "/user":
            return self.ok({"login": self.login})
        if method == "POST" and path == "/user/repos":
            name = payload["name"]
            full = f"{self.login}/{name}"
            readme = b"# init\n"
            tree = self._make_tree([{"path": "README.md", "mode": "100644", "type": "blob",
                                     "sha": self._add_blob(readme)}])
            commit = self._make_commit(tree, [], "Initial commit")
            self.refs[f"{full}:main"] = commit
            self.repos[full] = {"full_name": full, "private": payload.get("private"),
                                "default_branch": "main", "name": name}
            return self.ok(self.repos[full], 201)
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)(?:/(.*))?", path)
        if not m:
            return self.err(404)
        full, rest = m.group(1), m.group(2) or ""
        if method == "DELETE" and not rest:
            self.repos.pop(full, None)
            return Response(204)
        if full not in self.repos and not full.startswith("actions/"):
            return self.err(404, "Not Found")
        if not rest:
            return self.ok(self.repos[full])
        return self._repo_api(full, method, rest, query, payload)

    def secret_value(self, name: str) -> str:
        from nacl.public import SealedBox

        return SealedBox(self.secret_key).decrypt(self.secrets[name]).decode()

    def _add_blob(self, data: bytes) -> str:
        sha = git_blob_sha(data)
        self.blobs[sha] = data
        return sha

    def _make_tree(self, entries) -> str:
        sha = _sha(json.dumps(sorted(entries, key=lambda e: e["path"])))
        self.trees[sha] = list(entries)
        return sha

    def _make_commit(self, tree, parents, message) -> str:
        sha = _sha(f"{tree}{parents}{message}{len(self.commits)}")
        self.commits[sha] = {"sha": sha, "tree": {"sha": tree}, "parents": parents, "message": message}
        return sha

    def _repo_api(self, full, method, rest, query, p) -> Response:
        if full.startswith("actions/"):
            return self.err(404)
        if rest == "actions/secrets/public-key":
            return self.ok({"key_id": "k1", "key": base64.b64encode(bytes(self.secret_key.public_key)).decode()})
        if rest == "actions/secrets":
            return self.ok({"secrets": [{"name": n} for n in self.secrets]})
        if m := re.fullmatch(r"actions/secrets/([A-Z0-9_]+)", rest):
            if method == "PUT":
                assert p["key_id"] == "k1"
                self.secrets[m.group(1)] = base64.b64decode(p["encrypted_value"])
                return Response(201)
            if method == "DELETE":
                return Response(204 if self.secrets.pop(m.group(1), None) is not None else 404)
        if m := re.fullmatch(r"git/ref/heads/(.+)", rest):
            sha = self.refs.get(f"{full}:{m.group(1)}")
            return self.ok({"object": {"sha": sha, "type": "commit"}}) if sha else self.err(404)
        if m := re.fullmatch(r"git/commits/(\w+)", rest):
            return self.ok(self.commits[m.group(1)])
        if m := re.fullmatch(r"git/trees/(\w+)", rest):
            return self.ok({"sha": m.group(1), "tree": self.trees[m.group(1)], "truncated": False})
        if method == "POST" and rest == "git/blobs":
            return self.ok({"sha": self._add_blob(base64.b64decode(p["content"]))}, 201)
        if method == "POST" and rest == "git/trees":
            return self.ok({"sha": self._make_tree(p["tree"])}, 201)
        if method == "POST" and rest == "git/commits":
            return self.ok({"sha": self._make_commit(p["tree"], p["parents"], p["message"])}, 201)
        if method == "PATCH" and (m := re.fullmatch(r"git/refs/heads/(.+)", rest)):
            self.refs[f"{full}:{m.group(1)}"] = p["sha"]
            return self.ok({"ok": True})
        if method == "POST" and rest.endswith("/dispatches"):
            if self.dispatch_404s > 0:
                self.dispatch_404s -= 1
                return self.err(404, "Workflow does not exist")
            self.dispatches.append(p)
            run_id = 1000 + len(self.runs)
            targets = p["inputs"]["targets"].split(",")
            self.runs[run_id] = {"id": run_id, "polls": 0, "targets": targets, "repo": full,
                                 "title": f"Build {p['inputs']['targets']} [{p['inputs']['request_id']}]"}
            return Response(204)
        if rest.startswith("actions/workflows/") and rest.split("?")[0].endswith("/runs"):
            runs = [{"id": r["id"], "status": "queued", "conclusion": None, "display_title": r["title"],
                     "html_url": f"https://github.com/{full}/actions/runs/{r['id']}"}
                    for r in self.runs.values() if r["repo"] == full]
            return self.ok({"workflow_runs": runs})
        if m := re.fullmatch(r"actions/runs/(\d+)", rest):
            return self.ok(self._run_json(int(m.group(1)), full))
        if m := re.fullmatch(r"actions/runs/(\d+)/jobs", rest):
            run = self.runs[int(m.group(1))]
            run["polls"] += 1
            return self.ok({"jobs": self._jobs(run)})
        if method == "POST" and (m := re.fullmatch(r"actions/runs/(\d+)/cancel", rest)):
            self.cancelled_runs.append(int(m.group(1)))
            self.runs[int(m.group(1))]["cancelled"] = True
            return Response(202)
        if m := re.fullmatch(r"actions/runs/(\d+)/artifacts", rest):
            run = self.runs[int(m.group(1))]
            arts = [{"id": 5000 + i, "name": f"app-{t}", "expired": False}
                    for i, t in enumerate(run["targets"]) if t not in self.fail_targets]
            return self.ok({"artifacts": arts})
        if m := re.fullmatch(r"actions/artifacts/(\d+)/zip", rest):
            return Response(302, b"", {"location": f"{BLOB_HOST}artifact/{m.group(1)}"})
        if m := re.fullmatch(r"actions/jobs/(\d+)/logs", rest):
            return Response(302, b"", {"location": f"{BLOB_HOST}log/{m.group(1)}"})
        return self.err(404, f"unhandled {method} {rest}")

    def _done(self, run) -> bool:
        return run["polls"] >= self.polls_until_done or run.get("cancelled", False)

    def _run_json(self, run_id, full) -> dict:
        run = self.runs[run_id]
        if run.get("cancelled"):
            status, conclusion = "completed", "cancelled"
        elif self._done(run):
            bad = any(t in self.fail_targets for t in run["targets"])
            status, conclusion = "completed", "failure" if bad else "success"
        else:
            status, conclusion = "in_progress", None
        return {"id": run_id, "status": status, "conclusion": conclusion,
                "html_url": f"https://github.com/{full}/actions/runs/{run_id}"}

    def _jobs(self, run) -> list[dict]:
        jobs = []
        for i, t in enumerate(run["targets"]):
            done = self._done(run)
            conclusion = None
            if done:
                conclusion = "failure" if t in self.fail_targets else "success"
            jobs.append({"id": 9000 + i, "name": t, "conclusion": conclusion,
                         "steps": [{"name": "Build the app", "status": "completed" if done else "in_progress",
                                    "conclusion": conclusion}]})
        return jobs

    def _blob_download(self, url, headers) -> Response:
        if "Authorization" in headers:
            return Response(403, b"token leaked to another host")
        if "/log/" in url:
            return Response(200, b"line1\nBoom: PyInstaller failed\n")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            aid = url.rsplit("/", 1)[-1]
            z.writestr(f"app-{aid}.tar.gz", b"archive-bytes-" + aid.encode())
        return Response(200, buffer.getvalue())
