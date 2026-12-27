import threading

import pytest
from fake_github import FakeGitHub

from py_builder.config import ProjectProfile
from py_builder.generators.workflow import ACTIONS
from py_builder.github import GitHubClient
from py_builder.jobs import CIBuild, minutes_estimate


@pytest.fixture
def project(tmp_path):
    (tmp_path / "main.py").write_text("print('hi')\n")
    (tmp_path / ".env").write_text("SECRET=1")
    return tmp_path


def make_fake():
    fake = FakeGitHub()
    for repo in ("actions/checkout", "actions/setup-python", "actions/upload-artifact"):
        fake.repos[repo] = {"full_name": repo}
    orig = fake._repo_api

    def with_tags(full, method, rest, query, p):
        if full.startswith("actions/") and rest.startswith("git/ref/tags/"):
            return fake.ok({"object": {"sha": "d" * 40, "type": "commit"}})
        return orig(full, method, rest, query, p)

    fake._repo_api = with_tags
    # the fake treats "actions/..." repos specially; let the tag lookup through
    return fake


def build(project, fake, targets=None, **kw):
    logs, stages = [], []
    profile = ProjectProfile(name="Hello App", version="1.0.0", entry_point="main.py", app_type="console")
    client = GitHubClient("tok123", fake, sleep=lambda _s: None)
    job = CIBuild(project, profile, client, on_log=logs.append, on_stage=lambda n, s: stages.append((n, s)),
                  targets=targets, poll_seconds=0, sleep=lambda _s: None, **kw)
    return job, logs, stages


def test_full_build_pushes_dispatches_and_downloads(project):
    fake = make_fake()
    job, logs, stages = build(project, fake, ["linux-x64", "windows-x64"])
    result = job.run()
    assert result.ok, result.message
    assert [s for s in stages if s[1] == "done"] == [(n, "done") for n in ("Prepare", "Upload", "Build", "Download")]
    # a private repo was made and the right files are in it
    assert fake.repos["octo/Hello-App-builds"]["private"] is True
    tree = fake.trees[fake.commits[fake.refs["octo/Hello-App-builds:main"]]["tree"]["sha"]]
    paths = {e["path"] for e in tree}
    assert {"main.py", ".github/workflows/build.yml", ".py-builder/linux.spec",
            ".py-builder/requirements.txt", "packager.toml"} - paths == {"packager.toml"}  # toml is saved by the GUI step
    assert ".env" not in paths
    assert any("looks like a secret): .env" in line for line in logs)
    # workflow pinned to commits
    wf_sha = next(e["sha"] for e in tree if e["path"].endswith("build.yml"))
    assert "actions/checkout@" + "d" * 40 in fake.blobs[wf_sha].decode()
    # dispatch carried targets and the Python version
    sent = fake.dispatches[0]["inputs"]
    assert sent["targets"] == "windows-x64,linux-x64" and sent["python_version"] == "3.13"
    # files saved into the project
    saved = sorted(p.name for p in (project / "dist" / "github").iterdir())
    assert len(saved) == 2 and result.output_dir == project / "dist" / "github"
    assert any("[windows-x64] Build the app: success" in line for line in logs)


def test_second_build_reuses_the_repository_and_skips_the_push(project):
    fake = make_fake()
    job, _, _ = build(project, fake, ["linux-x64"])
    assert job.run().ok
    job2, logs2, _ = build(project, fake, ["linux-x64"])
    assert job2.run().ok
    assert any("Using the private repository" in line for line in logs2)
    assert any("already up to date" in line for line in logs2)
    assert len(fake.repos) == 4  # 3 actions repos + the project repo, nothing duplicated


def test_failed_target_reports_the_log_and_keeps_the_good_one(project):
    fake = make_fake()
    fake.fail_targets = {"windows-x64"}
    job, logs, stages = build(project, fake, ["windows-x64", "linux-x64"])
    result = job.run()
    assert not result.ok and "windows-x64" in result.message
    assert "still finished" in result.message and result.output_dir is not None
    assert any("PyInstaller failed" in line for line in logs)
    assert ("Build", "failed") in stages


def test_workflow_not_ready_yet_is_retried(project):
    fake = make_fake()
    fake.dispatch_404s = 2
    job, logs, _ = build(project, fake, ["linux-x64"])
    assert job.run().ok
    assert sum("Waiting for GitHub to register" in line for line in logs) == 2


def test_cancel_stops_the_remote_run(project):
    fake = make_fake()
    fake.polls_until_done = 10_000
    job, logs, _ = build(project, fake, ["linux-x64"])
    original = job.client.get_run

    def get_run_then_cancel(*a, **k):
        job.cancel()
        return original(*a, **k)

    job.client.get_run = get_run_then_cancel
    result = job.run()
    assert result.cancelled and not result.ok
    assert fake.cancelled_runs and any("stop the build" in line for line in logs)


def test_problems_are_reported_before_anything_is_sent(project):
    fake = make_fake()
    job, _, _ = build(project, fake, [])
    assert "at least one target" in job.run().message
    profile = ProjectProfile(name="", entry_point="main.py")
    bad = CIBuild(project, profile, GitHubClient("tok123", fake), targets=["linux-x64"])
    assert "application name" in bad.run().message
    signed_out = CIBuild(project, ProjectProfile(name="x", entry_point="main.py"), GitHubClient(None, fake),
                         targets=["linux-x64"])
    assert "Sign in" in signed_out.run().message
    assert not [c for c in fake.calls if c[0] == "POST"]


def test_expired_sign_in_is_a_clear_message(project):
    fake = make_fake()
    job, _, _ = build(project, fake, ["linux-x64"])
    job.client.token = "revoked"
    assert "Sign in again" in job.run().message


def test_estimate_counts_macos_heavily():
    assert "4 target(s)" in minutes_estimate(["windows-x64", "macos-arm64", "macos-x64", "linux-x64"])
    assert "ten times" in minutes_estimate(["macos-x64"])
