"""Build on GitHub: push the project, start the workflow, watch it, download the results."""

from __future__ import annotations

import io
import time
import uuid
import zipfile
from collections.abc import Callable
from pathlib import Path

from ..config import ProjectProfile
from ..generators import (
    CI_DIR,
    TARGETS,
    WORKFLOW_PATH,
    ci_files,
    normalize_targets,
    workflow_text,
)
from ..generators.workflow import ACTIONS
from ..github import AuthError, GitHubClient, GitHubError, GitHubUnreachable, collect_sources, repo_name_for
from .runner import BuildCancelled, BuildResult

CI_STAGES = ("Prepare", "Upload", "Build", "Download")
WORKFLOW_FILE = "build.yml"
DOWNLOAD_DIR = Path("dist") / "github"


def minutes_estimate(targets: list[str]) -> str:
    """A rough, honest warning about GitHub's free-minute allowance (macOS minutes cost 10x)."""
    macos = sum(1 for t in targets if t.startswith("macos"))
    other = len(targets) - macos
    return (
        f"{len(targets)} target(s). Roughly {other * 4 + macos * 40} billable minutes on a private "
        f"repository, because macOS minutes count ten times. Check your plan's free allowance on GitHub."
    )


class CIBuild:
    """Same shape as LocalBuild: `run()` returns a BuildResult, `cancel()` can be called from any thread."""

    stages = CI_STAGES

    def __init__(
        self,
        root: Path,
        profile: ProjectProfile,
        client: GitHubClient,
        on_log: Callable[[str], None] = lambda _m: None,
        on_stage: Callable[[str, str], None] = lambda _s, _t: None,
        targets: list[str] | None = None,
        smoke_test: bool = True,
        signing=None,
        poll_seconds: float = 10.0,
        sleep: Callable[[float], None] = time.sleep,
        find_timeout: float = 90.0,
        **_ignored,
    ) -> None:
        self.root = Path(root)
        self.profile = profile
        self.client = client
        self.on_log = on_log
        self.on_stage = on_stage
        self.targets = normalize_targets(targets if targets is not None else profile.targets)
        self.poll_seconds = poll_seconds
        self._sleep = sleep
        self.find_timeout = find_timeout
        self.smoke_test = smoke_test
        self.signing = signing  # a SigningPlan: secrets to upload and secrets to remove
        self._cancelled = False
        self._run_id: int | None = None
        self._full_name = ""

    # ---- control ----------------------------------------------------------

    def cancel(self) -> None:
        self._cancelled = True

    def _check(self) -> None:
        if self._cancelled:
            raise BuildCancelled()

    def _wait(self, seconds: float) -> None:
        """Sleep in short steps so Cancel is noticed quickly."""
        remaining = seconds
        while remaining > 0:
            self._check()
            step = min(0.5, remaining)
            self._sleep(step)
            remaining -= step

    # ---- the build --------------------------------------------------------

    def run(self) -> BuildResult:
        try:
            return self._run()
        except BuildCancelled:
            self._cancel_remote()
            return BuildResult(False, "Build cancelled.", cancelled=True)
        except AuthError as error:
            return BuildResult(False, str(error))
        except GitHubUnreachable as error:
            return BuildResult(False, f"{error} Check the internet connection and try again.")
        except GitHubError as error:
            return BuildResult(False, str(error))
        except Exception as error:  # never let a worker thread die silently
            return BuildResult(False, f"Build failed unexpectedly: {error}")

    def _stage(self, name: str, state: str) -> None:
        self.on_stage(name, state)

    def _cancel_remote(self) -> None:
        if self._run_id and self._full_name:
            try:
                self.client.cancel_run(self._full_name, self._run_id)
                self.on_log("Asked GitHub to stop the build.")
            except Exception:
                self.on_log("Could not ask GitHub to stop the build. It may keep running there.")

    def _run(self) -> BuildResult:
        if not self.targets:
            return BuildResult(False, "Choose at least one target to build for.")
        problems = self.profile.validate(self.root)
        if problems:
            return BuildResult(False, "Fix these first: " + " ".join(problems))
        if not self.client.token:
            return BuildResult(False, "Sign in to GitHub first.")

        # 1. Prepare
        self._stage("Prepare", "running")
        collected = collect_sources(self.root)
        for rel in collected.skipped_secrets:
            self.on_log(f"Not uploaded (looks like a secret): {rel}")
        for rel in collected.skipped_large:
            self.on_log(f"Not uploaded (over 50 MB): {rel}")
        generated, notes = ci_files(self.profile, self.root)
        for note in notes:
            self.on_log(note)
        self._check()
        pins = self.client.resolve_action_pins(ACTIONS)
        workflow = workflow_text(self.profile, pins)
        files = dict(collected.files)
        files.update(generated)
        files[WORKFLOW_PATH] = workflow.encode()
        modes = dict(collected.modes)
        self.on_log(f"{len(files)} files ready. {minutes_estimate(self.targets)}")
        self._stage("Prepare", "done")

        # 2. Upload
        self._stage("Upload", "running")
        login = self.client.current_user()
        name = repo_name_for(self.profile.name)
        repo, created = self.client.ensure_repo(login, name)
        self._full_name = repo["full_name"]
        branch = repo.get("default_branch", "main")
        self.on_log(
            f"{'Created the private repository' if created else 'Using the private repository'} {self._full_name}."
        )
        self._check()
        self._signing_secrets()
        pushed = self.client.push_files(
            self._full_name, branch, files, f"Update {self.profile.name} {self.profile.version}", modes, self.on_log
        )
        if pushed.changed:
            self.on_log(f"Uploaded {pushed.uploaded} changed file(s); {pushed.unchanged} were already there.")
        else:
            self.on_log("The repository is already up to date.")
        self._stage("Upload", "done")

        # 3. Build
        self._stage("Build", "running")
        request_id = uuid.uuid4().hex[:8]
        self._dispatch(branch, request_id)
        run = self._find_run(branch, request_id)
        self._run_id = run.id
        self.on_log(f"Started build {run.id}: {run.html_url}")
        final = self._watch(run.id)
        failed = [j for j in final.jobs if j.get("conclusion") not in ("success", "skipped", None)]
        if final.conclusion == "cancelled" and self._cancelled:
            raise BuildCancelled()
        self._stage("Build", "done" if final.conclusion == "success" else "failed")

        # 4. Download (even after a partial failure, so finished targets are not lost)
        self._stage("Download", "running")
        out_dir = self.root / DOWNLOAD_DIR
        saved = self._download(run.id, out_dir)
        self._stage("Download", "done" if saved else "skipped")

        if final.conclusion == "success":
            if not saved:
                return BuildResult(False, "The build finished, but GitHub returned no files.")
            return BuildResult(True, f"Built {len(saved)} target(s) on GitHub.", output_dir=out_dir)
        tail = ""
        if failed:
            tail = self.client.job_log_tail(self._full_name, failed[0]["id"])
            if tail:
                self.on_log("--- end of the failed job's log ---\n" + tail)
        names = ", ".join(j.get("name", "?") for j in failed) or "the build"
        extra = f" {len(saved)} target(s) still finished and were saved." if saved else ""
        return BuildResult(False, f"Build failed on GitHub: {names}.{extra} See {run.html_url}", output_dir=out_dir if saved else None)

    def _signing_secrets(self) -> None:
        """Store the signing credentials as encrypted repository secrets, and remove ones no longer wanted."""
        plan = self.signing
        if plan is None:
            return
        if plan.secrets:
            names = self.client.put_secrets(self._full_name, plan.secrets)
            self.on_log(f"Stored {len(names)} signing secret(s), encrypted on this computer before upload.")
        if plan.clear:
            existing = set(self.client.list_secret_names(self._full_name))
            stale = [n for n in plan.clear if n in existing]
            if stale:
                self.client.delete_secrets(self._full_name, stale)
                self.on_log(f"Removed {len(stale)} signing secret(s) that are no longer in use.")

    def _dispatch(self, branch: str, request_id: str) -> None:
        inputs = {
            "targets": ",".join(self.targets),
            "python_version": self.profile.python_version,
            "smoke_test": "true" if self.smoke_test else "false",
            "request_id": request_id,
        }
        # A workflow pushed a moment ago can take a few seconds to be recognised.
        for attempt in range(8):
            try:
                self.client.dispatch(self._full_name, WORKFLOW_FILE, branch, inputs)
                return
            except GitHubError as error:
                if error.status in (404, 422) and attempt < 7:
                    self.on_log("Waiting for GitHub to register the workflow…")
                    self._wait(4)
                    continue
                raise

    def _find_run(self, branch: str, request_id: str):
        waited = 0.0
        while waited < self.find_timeout:
            self._check()
            run = self.client.find_run(self._full_name, WORKFLOW_FILE, branch, request_id)
            if run:
                return run
            self._wait(3)
            waited += 3
        raise GitHubError("GitHub did not start the build in time. Open the repository on GitHub to check.")

    def _watch(self, run_id: int):
        seen: dict[tuple[int, str], str] = {}
        while True:
            self._check()
            info = self.client.get_run(self._full_name, run_id)
            for job in info.jobs:
                for step in job.get("steps", []):
                    key = (job["id"], step.get("name", ""))
                    state = f"{step.get('status')}/{step.get('conclusion')}"
                    if seen.get(key) != state and step.get("status") != "queued":
                        seen[key] = state
                        label = step.get("conclusion") or step.get("status")
                        self.on_log(f"[{job.get('name')}] {step.get('name')}: {label}")
            if info.status == "completed":
                return info
            self._wait(self.poll_seconds)

    def _download(self, run_id: int, out_dir: Path) -> list[Path]:
        saved: list[Path] = []
        artifacts = self.client.list_artifacts(self._full_name, run_id)
        for artifact in artifacts:
            self._check()
            data = self.client.download_artifact(self._full_name, artifact["id"])
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for member in archive.namelist():
                    target = (out_dir / Path(member).name).resolve()
                    if not target.is_relative_to(out_dir.resolve()) or member.endswith("/"):
                        continue
                    out_dir.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.read(member))
                    saved.append(target)
                    self.on_log(f"Saved {target}")
        return saved


__all__ = ["CIBuild", "CI_STAGES", "minutes_estimate", "CI_DIR", "TARGETS"]
