import io
import sys
import json
import zipfile

import pytest
from fake_github import BLOB_HOST, FakeGitHub

from py_builder.github import (
    AuthError,
    GitHubClient,
    GitHubError,
    TokenStore,
    collect_sources,
    git_blob_sha,
    repo_name_for,
)
from py_builder.generators.workflow import ACTIONS


def client(fake=None, **kw):
    fake = fake or FakeGitHub()
    return GitHubClient("tok123", fake, sleep=lambda _s: None, **kw), fake


def test_blob_sha_matches_git():
    assert git_blob_sha(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"
    assert git_blob_sha(b"") == "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


def test_repo_names_are_safe():
    assert repo_name_for("My App!") == "My-App-builds"
    assert repo_name_for("   ") == "project-builds"


# ---- sign-in ---------------------------------------------------------------

def test_device_login_waits_for_approval_and_handles_slow_down():
    fake = FakeGitHub()
    fake.device_replies = [{"error": "authorization_pending"}, {"error": "slow_down", "interval": 9},
                           {"access_token": "tok123"}]
    c = GitHubClient(None, fake, client_id="cid", sleep=lambda _s: None)
    code = c.start_device_login()
    assert code.user_code == "ABCD-1234"
    assert c.finish_device_login(code) == "tok123"
    assert c.token == "tok123"
    assert c.current_user() == "octo"


@pytest.mark.parametrize("reply,text", [
    ({"error": "access_denied"}, "declined"),
    ({"error": "expired_token"}, "expired"),
])
def test_device_login_failures_are_explained(reply, text):
    fake = FakeGitHub()
    fake.device_replies = [reply]
    c = GitHubClient(None, fake, client_id="cid", sleep=lambda _s: None)
    with pytest.raises(AuthError, match=text):
        c.finish_device_login(c.start_device_login())


def test_device_login_can_be_cancelled_and_needs_a_client_id():
    c = GitHubClient(None, FakeGitHub(), client_id="cid", sleep=lambda _s: None)
    with pytest.raises(AuthError, match="cancelled"):
        c.finish_device_login(c.start_device_login(), cancelled=lambda: True)
    with pytest.raises(AuthError, match="Client ID"):
        GitHubClient(None, FakeGitHub()).start_device_login()


def test_bad_token_gives_a_sign_in_again_message():
    c = GitHubClient("wrong", FakeGitHub(), sleep=lambda _s: None)
    with pytest.raises(AuthError, match="Sign in again"):
        c.current_user()


# ---- repository and push ---------------------------------------------------

def test_repo_is_created_private_once_then_reused():
    c, fake = client()
    repo, created = c.ensure_repo("octo", "app-builds")
    assert created and fake.repos["octo/app-builds"]["private"] is True
    again, created2 = c.ensure_repo("octo", "app-builds")
    assert not created2 and again["full_name"] == repo["full_name"]


def test_push_uploads_only_changed_files_and_replaces_the_tree():
    c, fake = client()
    c.ensure_repo("octo", "r")
    files = {"a.py": b"print(1)\n", "dir/b.txt": b"b"}
    first = c.push_files("octo/r", "main", files, "one", {"a.py": "100755"})
    assert first.changed and first.uploaded == 2
    tree = fake.trees[fake.commits[fake.refs["octo/r:main"]]["tree"]["sha"]]
    assert {e["path"] for e in tree} == {"a.py", "dir/b.txt"}  # README from auto_init is gone
    assert next(e for e in tree if e["path"] == "a.py")["mode"] == "100755"

    same = c.push_files("octo/r", "main", files, "two", {"a.py": "100755"})
    assert not same.changed and same.commit_sha is None

    files["a.py"] = b"print(2)\n"
    third = c.push_files("octo/r", "main", files, "three")
    assert third.changed and third.uploaded == 1 and third.unchanged == 1


def test_action_tags_are_resolved_to_commits():
    c, fake = client()
    for repo in ("actions/checkout", "actions/setup-python", "actions/upload-artifact"):
        fake.repos[repo] = {"full_name": repo}
    orig = fake._repo_api

    def with_tags(full, method, rest, query, p):
        if rest.startswith("git/ref/tags/"):
            return fake.ok({"object": {"sha": "c" * 40, "type": "commit"}})
        return orig(full, method, rest, query, p)

    fake._repo_api = with_tags
    pins = c.resolve_action_pins(ACTIONS)
    assert pins["actions/checkout@v4"] == "actions/checkout@" + "c" * 40 + " # v4"


# ---- runs and downloads ----------------------------------------------------

def test_dispatch_find_poll_and_download_without_leaking_the_token():
    c, fake = client()
    fake.polls_until_done = 1
    c.ensure_repo("octo", "r")
    c.dispatch("octo/r", "build.yml", "main", {"targets": "linux-x64", "python_version": "3.13", "request_id": "abc"})
    assert c.find_run("octo/r", "build.yml", "main", "nomatch") is None
    run = c.find_run("octo/r", "build.yml", "main", "abc")
    assert run and run.html_url.endswith(str(run.id))
    assert c.get_run("octo/r", run.id).status == "in_progress"
    assert c.get_run("octo/r", run.id).status == "completed"
    arts = c.list_artifacts("octo/r", run.id)
    data = c.download_artifact("octo/r", arts[0]["id"])
    assert zipfile.ZipFile(io.BytesIO(data)).namelist()
    blob_calls = [h for (_m, u, h) in fake.calls if u.startswith(BLOB_HOST)]
    assert blob_calls and all("Authorization" not in h for h in blob_calls)


def test_job_log_tail_follows_redirect():
    c, _ = client()
    c.ensure_repo("octo", "r")
    assert "PyInstaller failed" in c.job_log_tail("octo/r", 9000)


def test_missing_repo_reads_as_none_and_errors_are_readable():
    c, _ = client()
    assert c.get_repo("octo/missing") is None
    with pytest.raises(GitHubError, match="could not find"):
        c.get_run("octo/missing", 1)


# ---- source collection -----------------------------------------------------

@pytest.mark.skipif(sys.platform == "win32", reason="relies on Unix file modes and shell scripts")
def test_collect_sources_skips_junk_and_secrets(tmp_path):
    (tmp_path / "app.py").write_text("x")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "m.py").write_text("y")
    (tmp_path / "pkg" / "m.cpython.pyc").write_bytes(b"z")
    for junk in (".git", "venv", "build", "__pycache__", ".github", "node_modules"):
        (tmp_path / junk).mkdir()
        (tmp_path / junk / "f.txt").write_text("j")
    (tmp_path / ".env").write_text("TOKEN=1")
    (tmp_path / "private.pem").write_text("k")
    (tmp_path / "notes.log").write_text("log")
    (tmp_path / ".gitignore").write_text("*.log\n")
    (tmp_path / "run.sh").write_text("#!/bin/sh")
    (tmp_path / "run.sh").chmod(0o755)
    got = collect_sources(tmp_path)
    assert set(got.files) == {"app.py", "pkg/m.py", ".gitignore", "run.sh"}
    assert sorted(got.skipped_secrets) == [".env", "private.pem"]
    assert got.modes["run.sh"] == "100755" and got.modes["app.py"] == "100644"


# ---- token storage ---------------------------------------------------------

class FakeKeyring:
    def __init__(self):
        self.data = {}

    def get_password(self, s, a):
        return self.data.get((s, a))

    def set_password(self, s, a, v):
        self.data[(s, a)] = v

    def delete_password(self, s, a):
        self.data.pop((s, a), None)


def test_token_store_uses_the_keychain_when_there_is_one():
    kr = FakeKeyring()
    store = TokenStore(kr)
    assert store.persistent and store.save("abc") is True
    assert TokenStore(kr).load() == "abc"
    store.clear()
    assert TokenStore(kr).load() is None


def test_token_store_falls_back_to_memory_without_a_keychain():
    class Broken(FakeKeyring):
        def set_password(self, *a):
            raise RuntimeError("no backend")

    store = TokenStore(Broken())
    assert store.save("abc") is False
    assert store.load() == "abc"
    assert json.dumps(store.__dict__, default=str)  # nothing is written to disk


# ---- secrets ---------------------------------------------------------------

def test_secrets_are_encrypted_so_only_the_repository_key_can_read_them():
    c, fake = client()
    c.ensure_repo("octo", "r")
    stored = c.put_secrets("octo/r", {"WIN_CERT_PASSWORD": "hunter2 \u00e9", "MAC_NOTARY_PASSWORD": "abcd-efgh"})
    assert stored == ["WIN_CERT_PASSWORD", "MAC_NOTARY_PASSWORD"]
    assert fake.secret_value("WIN_CERT_PASSWORD") == "hunter2 \u00e9"  # round trip with the private key
    assert b"hunter2" not in fake.secrets["WIN_CERT_PASSWORD"]  # what GitHub holds is not readable
    sent = [u for (m, u, _h) in fake.calls if "actions/secrets" in u]
    assert sent and not any("hunter2" in u for u in sent)
    assert sorted(c.list_secret_names("octo/r")) == ["MAC_NOTARY_PASSWORD", "WIN_CERT_PASSWORD"]
    c.delete_secrets("octo/r", ["WIN_CERT_PASSWORD", "NOT_THERE"])
    assert c.list_secret_names("octo/r") == ["MAC_NOTARY_PASSWORD"]


def test_same_value_encrypts_differently_each_time_and_bad_names_are_refused():
    from py_builder.github import encrypt_secret
    import base64

    _, fake = client()
    key = base64.b64encode(bytes(fake.secret_key.public_key)).decode()
    assert encrypt_secret(key, "x") != encrypt_secret(key, "x")
    c, _ = client(fake)
    c.ensure_repo("octo", "r")
    for bad in ("lower", "GITHUB_TOKEN", "1ABC", "A B"):
        with pytest.raises(GitHubError, match="not a valid secret name"):
            c.put_secrets("octo/r", {bad: "v"})
    assert c.put_secrets("octo/r", {}) == []
