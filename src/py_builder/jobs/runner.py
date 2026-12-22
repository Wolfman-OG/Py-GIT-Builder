"""Build a project on this computer with PyInstaller.

The build never touches the user's own Python setup. It makes a clean virtual
environment inside the project (`build/py-builder/venv`), installs the reviewed
dependencies and PyInstaller into it, and packages from there. The environment is
reused on later builds when the dependency list has not changed.

This module has no Qt code, so it can be tested alone. The window runs it in a worker
thread and shows the log lines and stages it reports.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..config import ProjectProfile
from ..generators import write_build_files
from .pythons import find_python

STAGES = ("Prepare", "Environment", "Install", "Package", "Check")
STAGES_WITH_INSTALLER = (*STAGES, "Installer")
INSTALLER_SUBDIR = "installers"
WORK_SUBDIR = Path("build") / "py-builder"
DIST_SUBDIR = "dist"
STAMP_NAME = "installed.stamp"
TAIL_LINES = 15


class BuildError(Exception):
    """A build step failed. The message is written for the user."""


class BuildCancelled(Exception):
    pass


@dataclass
class BuildResult:
    ok: bool
    message: str
    output_dir: Path | None = None
    executable: Path | None = None
    log_path: Path | None = None
    cancelled: bool = False


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for child programs, without settings that leak from this app.

    A packaged Py Builder changes LD_LIBRARY_PATH to find its own libraries. Passing that
    on would make other programs load the wrong ones, so the original value is restored.
    """
    env = dict(os.environ)
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP"):
        env.pop(name, None)
    if getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if original is None:
            env.pop("LD_LIBRARY_PATH", None)
        else:
            env["LD_LIBRARY_PATH"] = original
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    if extra:
        env.update(extra)
    return env


def _venv_python(venv: Path, platform: str) -> Path:
    return venv / ("Scripts/python.exe" if platform == "win32" else "bin/python")


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=15
            )
        else:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
        pass


def _popen(cmd: list[str], cwd: Path, env: dict[str, str]) -> subprocess.Popen:
    options: dict = {}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True  # one process group, so cancel stops every child
    return subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        **options,
    )


class LocalBuild:
    def __init__(
        self,
        root: str | Path,
        profile: ProjectProfile,
        *,
        on_log: Callable[[str], None] | None = None,
        on_stage: Callable[[str, str], None] | None = None,
        smoke_test: bool = True,
        make_installer: bool = False,
        smoke_seconds: float = 8.0,
        smoke_env: dict[str, str] | None = None,
        platform: str = sys.platform,
    ) -> None:
        self.root = Path(root).resolve()
        self.profile = profile
        self.work_dir = self.root / WORK_SUBDIR
        self.venv_dir = self.work_dir / "venv"
        self.log_path = self.work_dir / "build.log"
        self.smoke_test = smoke_test
        self.make_installer = make_installer
        self.smoke_seconds = smoke_seconds
        self.smoke_env = smoke_env or {}
        self.platform = platform
        self._on_log = on_log
        self._on_stage = on_stage
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._log_file = None

    # ---- reporting -------------------------------------------------------

    def log(self, line: str = "") -> None:
        if self._log_file is not None:
            try:
                self._log_file.write(line + "\n")
                self._log_file.flush()
            except OSError:
                pass
        if self._on_log is not None:
            self._on_log(line)

    def _stage(self, name: str, state: str) -> None:
        if self._on_stage is not None:
            self._on_stage(name, state)

    # ---- cancel ----------------------------------------------------------

    def cancel(self) -> None:
        """Stop the build. Safe to call from another thread."""
        self._cancelled.set()
        with self._lock:
            proc = self._proc
        if proc is not None:
            _kill_tree(proc)

    def _check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise BuildCancelled()

    # ---- running programs ------------------------------------------------

    def _run(self, cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> int:
        """Run a program, send each output line to the log, and return its exit code."""
        self._check_cancelled()
        proc = _popen(cmd, cwd, env or clean_env())
        with self._lock:
            self._proc = proc
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                self.log(raw.rstrip("\r\n"))
            code = proc.wait()
        finally:
            with self._lock:
                self._proc = None
            _kill_tree(proc)
        self._check_cancelled()
        return code

    # ---- the build -------------------------------------------------------

    def run(self) -> BuildResult:
        started = time.monotonic()
        try:
            self.work_dir.mkdir(parents=True, exist_ok=True)
            self._log_file = self.log_path.open("w", encoding="utf-8")
        except OSError as error:
            return BuildResult(False, f"Could not create the build folder in the project: {error}")
        stage = ""
        try:
            stage = "Prepare"
            python = self._prepare()
            stage = "Environment"
            venv_python = self._environment(python)
            stage = "Install"
            self._install(venv_python, python.label)
            stage = "Package"
            executable = self._package(venv_python)
            stage = "Check"
            self._check(executable)
            installer = None
            if self.make_installer:
                stage = "Installer"
                installer = self._installer()
        except BuildCancelled:
            self._stage(stage, "failed")
            self.log("Build cancelled.")
            return BuildResult(False, "Build cancelled.", log_path=self.log_path, cancelled=True)
        except BuildError as error:
            self._stage(stage, "failed")
            self.log(f"Build failed: {error}")
            return BuildResult(False, str(error), log_path=self.log_path)
        except Exception as error:  # report anything unexpected instead of crashing the window
            self._stage(stage, "failed")
            self.log(f"Build failed unexpectedly: {error!r}")
            return BuildResult(False, f"Build failed unexpectedly: {error}", log_path=self.log_path)
        finally:
            if self._log_file is not None:
                self._log_file.close()
                self._log_file = None
        seconds = int(time.monotonic() - started)
        output = executable.parent
        message = f"Built {self.profile.name} in {seconds // 60}m {seconds % 60:02d}s."
        if installer is not None:
            message += f"\nInstaller: {installer}"
        return BuildResult(True, message, output, executable, self.log_path)

    def _prepare(self):
        self._stage("Prepare", "running")
        problems = self.profile.validate(self.root)
        if problems:
            raise BuildError("Fix these on the Review screen first:\n" + "\n".join(problems))
        python, hint = find_python(self.profile.python_version)
        if python is None:
            raise BuildError(hint)
        self.log(f"Project: {self.root}")
        self.log(f"Using Python {python.label} ({' '.join(python.command)}).")
        if python.label != self.profile.python_version:
            self.log(
                f"Note: the settings ask for Python {self.profile.python_version}. "
                "GitHub builds will use that version."
            )
        self._check_cancelled()
        self._stage("Prepare", "done")
        return python

    def _environment(self, python) -> Path:
        self._stage("Environment", "running")
        venv_python = _venv_python(self.venv_dir, self.platform)
        stamp = self.venv_dir / STAMP_NAME
        reuse = venv_python.is_file() and stamp.is_file() and stamp.read_text().startswith(python.label)
        if reuse:
            self.log("Reusing the build environment.")
        else:
            if self.venv_dir.exists():
                self.log("Rebuilding the build environment.")
                shutil.rmtree(self.venv_dir, ignore_errors=True)
            self.log("Creating a clean build environment…")
            code = self._run([*python.command, "-m", "venv", str(self.venv_dir)], self.work_dir)
            if code != 0 or not venv_python.is_file():
                raise BuildError("Could not create the build environment. See the log above.")
        self._stage("Environment", "done")
        return venv_python

    def _installer(self) -> Path:
        """Make the installer for this system: .deb on Linux, Setup .exe on Windows, .dmg on macOS."""
        self._stage("Installer", "running")
        from ..generators import installer_meta
        from ..generators.package_script import load_script

        script = load_script()
        script.WORK_DIR = self.work_dir
        meta = installer_meta(self.profile)
        for note in script.make_icons(self.root, meta):
            self.log(f"Note: {note}")
        out = self.root / DIST_SUBDIR / INSTALLER_SUBDIR
        kind = {"win32": "Windows setup program", "darwin": "macOS disk image"}.get(self.platform, ".deb package")
        self.log(f"Making the {kind}…")
        try:
            path = script.build_installer(self.root, meta, out, self.platform)
        except RuntimeError as error:
            raise BuildError(str(error)) from error
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or b"")
            detail = detail.decode("utf-8", "replace") if isinstance(detail, bytes) else str(detail)
            raise BuildError(f"The installer tool failed: {detail.strip() or error}") from error
        self.log(f"Installer: {path}")
        self._stage("Installer", "done")
        return path

    def _requirements(self) -> list[str]:
        items = [*self.profile.dependencies, *self.profile.extra_pip, "pyinstaller"]
        return list(dict.fromkeys(item.strip() for item in items if item.strip()))

    def _install(self, venv_python: Path, python_label: str) -> None:
        self._stage("Install", "running")
        requirements = self._requirements()
        digest = hashlib.sha256("\n".join(requirements).encode("utf-8")).hexdigest()
        stamp = self.venv_dir / STAMP_NAME
        wanted = f"{python_label} {digest}"
        if stamp.is_file() and stamp.read_text().strip() == wanted:
            self.log("Dependencies are unchanged, so they are not installed again.")
            self._stage("Install", "done")
            return
        listing = self.work_dir / "requirements.txt"
        listing.write_text("\n".join(requirements) + "\n", encoding="utf-8")
        self.log(f"Installing {len(requirements)} packages (including PyInstaller)…")
        code = self._run(
            [str(venv_python), "-m", "pip", "install", "--progress-bar", "off", "--no-input",
             "-r", str(listing)],
            self.work_dir,
        )  # fmt: skip
        if code != 0:
            raise BuildError(
                "Installing the dependencies failed. Check the package names on the Review screen "
                "and read the log above for the package that failed."
            )
        stamp.write_text(wanted, encoding="utf-8")
        self._stage("Install", "done")

    def _package(self, venv_python: Path) -> Path:
        self._stage("Package", "running")
        files = write_build_files(self.profile, self.root, self.work_dir, self.platform)
        for note in files.notes:
            self.log(f"Note: {note}")
        dist = self.root / DIST_SUBDIR
        self.log("Packaging with PyInstaller…")
        code = self._run(
            [str(venv_python), "-m", "PyInstaller", "--noconfirm", "--clean",
             "--distpath", str(dist), "--workpath", str(self.work_dir / "pyinstaller"),
             str(files.spec_path)],
            self.work_dir,
        )  # fmt: skip
        if code != 0:
            raise BuildError("PyInstaller failed. The log above shows the reason.")
        suffix = ".exe" if self.platform == "win32" else ""
        executable = dist / files.exe_name / f"{files.exe_name}{suffix}"
        if not executable.is_file():
            raise BuildError(f"PyInstaller finished, but the app was not found at {executable}.")
        self.log(f"Built: {executable}")
        self._stage("Package", "done")
        return executable

    def _check(self, executable: Path) -> None:
        if not self.smoke_test:
            self.log("Launch check skipped.")
            self._stage("Check", "skipped")
            return
        self._stage("Check", "running")
        self.log(f"Launching the built app for {self.smoke_seconds:g} seconds to check it starts…")
        proc = _popen([str(executable)], executable.parent, clean_env(self.smoke_env))
        with self._lock:
            self._proc = proc
        lines: list[str] = []

        def reader() -> None:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                lines.append(line)
                self.log(line)

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + self.smoke_seconds
            while proc.poll() is None and time.monotonic() < deadline:
                if self._cancelled.is_set():
                    raise BuildCancelled()
                time.sleep(0.1)
            if proc.poll() is None:
                _kill_tree(proc)
                thread.join(timeout=3)
                self.log("The app started and kept running, so the check passed.")
            else:
                thread.join(timeout=3)
                if proc.returncode != 0:
                    tail = "\n".join(lines[-TAIL_LINES:])
                    raise BuildError(
                        f"The built app stopped with exit code {proc.returncode} right after it "
                        f"started. If it waits for typed input, turn the launch check off.\n{tail}"
                    )
                self.log("The app started and finished normally, so the check passed.")
        finally:
            with self._lock:
                self._proc = None
            _kill_tree(proc)
        self._stage("Check", "done")
