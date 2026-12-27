import os
import stat
import subprocess
import sys
import threading
import time

import pytest

from py_builder.analyzer import analyze_project
from py_builder.config import ProjectProfile
from py_builder.jobs import BuildCancelled, BuildError, LocalBuild, clean_env, find_python
from py_builder.jobs import pythons

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="uses shell scripts and process groups")


def make_build(tmp_path, **kwargs):
    logs, stages = [], []
    build = LocalBuild(
        tmp_path,
        ProjectProfile(name="x", entry_point="main.py"),
        on_log=logs.append,
        on_stage=lambda name, state: stages.append((name, state)),
        **kwargs,
    )
    build.work_dir.mkdir(parents=True, exist_ok=True)
    return build, logs, stages


def is_alive(pid):
    """True while the process runs. A killed process that nobody has reaped yet (a zombie)
    still answers os.kill, so on Linux its state is read from /proc instead."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return handle.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        pass  # no /proc on this system, or the process is gone
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def make_script(path, body):
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


# ---- finding Python ----------------------------------------------------------


def test_find_python_returns_a_usable_interpreter():
    info, hint = find_python()
    assert info is not None and hint == ""
    assert info.version >= (3, 12)


def test_find_python_prefers_the_requested_version():
    current = f"{sys.version_info[0]}.{sys.version_info[1]}"
    info, _ = find_python(current)
    assert info is not None and info.label == current


def test_find_python_explains_when_nothing_is_usable(monkeypatch):
    monkeypatch.setattr(pythons, "_candidates", lambda prefer: [])
    info, hint = find_python()
    assert info is None
    assert "3.12 or newer was not found" in hint


def test_find_python_explains_an_old_python(monkeypatch):
    monkeypatch.setattr(pythons, "_candidates", lambda prefer: [["fake"]])
    monkeypatch.setattr(pythons, "_probe", lambda command: ((3, 10), True))
    info, hint = find_python()
    assert info is None and "older than 3.12" in hint


def test_find_python_explains_missing_venv_support(monkeypatch):
    monkeypatch.setattr(pythons, "_candidates", lambda prefer: [["fake"]])
    monkeypatch.setattr(pythons, "_probe", lambda command: ((3, 13), False))
    info, hint = find_python()
    assert info is None and "python3-venv" in hint


# ---- environment for child programs -----------------------------------------


def test_clean_env_removes_leaking_variables(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/evil")
    monkeypatch.setenv("VIRTUAL_ENV", "/some/venv")
    env = clean_env({"EXTRA": "1"})
    assert "PYTHONPATH" not in env and "VIRTUAL_ENV" not in env
    assert env["EXTRA"] == "1" and env["PYTHONUTF8"] == "1"


def test_clean_env_restores_library_path_for_a_packaged_app(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/py-builder/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/lib/custom")
    assert clean_env()["LD_LIBRARY_PATH"] == "/usr/lib/custom"
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG")
    assert "LD_LIBRARY_PATH" not in clean_env()


# ---- running programs, cancel ------------------------------------------------


def test_run_streams_output_and_returns_the_exit_code(tmp_path):
    build, logs, _ = make_build(tmp_path)
    code = build._run([sys.executable, "-c", "print('one'); print('two'); raise SystemExit(3)"], tmp_path)
    assert code == 3
    assert logs == ["one", "two"]


@posix_only
def test_cancel_stops_a_running_program_and_its_children(tmp_path):
    build, _, _ = make_build(tmp_path)
    marker = tmp_path / "child.pid"
    script = (
        "import subprocess, sys, time\n"
        f"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(marker)!r}, 'w').write(str(child.pid))\n"
        "print('started', flush=True)\n"
        "time.sleep(60)\n"
    )
    outcome = {}

    def work():
        try:
            build._run([sys.executable, "-c", script], tmp_path)
        except BuildCancelled:
            outcome["cancelled"] = True

    thread = threading.Thread(target=work)
    started = time.monotonic()
    thread.start()
    while not marker.exists() and time.monotonic() - started < 10:
        time.sleep(0.05)
    assert marker.exists()
    build.cancel()
    thread.join(timeout=10)
    assert outcome.get("cancelled")
    assert time.monotonic() - started < 10
    time.sleep(0.3)
    assert not is_alive(int(marker.read_text()))  # the child process is gone too


def test_a_cancelled_build_refuses_to_start_more_work(tmp_path):
    build, _, _ = make_build(tmp_path)
    build.cancel()
    with pytest.raises(BuildCancelled):
        build._run([sys.executable, "-c", "print(1)"], tmp_path)


# ---- the launch check --------------------------------------------------------


@posix_only
def test_launch_check_passes_when_the_app_exits_cleanly(tmp_path):
    build, logs, stages = make_build(tmp_path, smoke_seconds=5)
    app = make_script(tmp_path / "app", "echo hello")
    build._check(app)
    assert ("Check", "done") in stages
    assert "hello" in logs and any("finished normally" in line for line in logs)


@posix_only
def test_launch_check_passes_when_the_app_keeps_running_and_stops_it(tmp_path):
    build, logs, stages = make_build(tmp_path, smoke_seconds=0.8)
    app = make_script(tmp_path / "app", "echo up; sleep 30")
    started = time.monotonic()
    build._check(app)
    assert time.monotonic() - started < 6
    assert ("Check", "done") in stages
    assert any("kept running" in line for line in logs)


@posix_only
def test_launch_check_fails_with_the_apps_last_output(tmp_path):
    build, _, _ = make_build(tmp_path, smoke_seconds=5)
    app = make_script(tmp_path / "app", "echo 'Traceback: boom' >&2; exit 4")
    with pytest.raises(BuildError) as error:
        build._check(app)
    assert "exit code 4" in str(error.value) and "Traceback: boom" in str(error.value)


def test_launch_check_can_be_skipped(tmp_path):
    build, logs, stages = make_build(tmp_path, smoke_test=False)
    build._check(tmp_path / "does-not-exist")
    assert ("Check", "skipped") in stages


# ---- whole builds that fail early -------------------------------------------


def test_an_invalid_profile_stops_before_any_work(tmp_path):
    (tmp_path / "main.py").write_text("print(1)\n", encoding="utf-8")
    logs, stages = [], []
    build = LocalBuild(
        tmp_path,
        ProjectProfile(name="", entry_point="missing.py", python_version="3.10"),
        on_log=logs.append,
        on_stage=lambda n, s: stages.append((n, s)),
    )
    result = build.run()
    assert not result.ok and not result.cancelled
    assert "Fix these on the Review screen" in result.message
    assert "missing.py" in result.message and "3.10" in result.message
    assert stages == [("Prepare", "running"), ("Prepare", "failed")]
    assert not build.venv_dir.exists()
    assert result.log_path.is_file()


def test_missing_python_is_reported_clearly(tmp_path, monkeypatch):
    (tmp_path / "main.py").write_text("print(1)\n", encoding="utf-8")
    monkeypatch.setattr("py_builder.jobs.runner.find_python", lambda prefer: (None, "No Python here."))
    build = LocalBuild(tmp_path, ProjectProfile(name="x", entry_point="main.py"))
    result = build.run()
    assert not result.ok and result.message == "No Python here."


def test_requirements_are_deduplicated_and_include_pyinstaller(tmp_path):
    build = LocalBuild(
        tmp_path,
        ProjectProfile(name="x", entry_point="m.py", dependencies=["rich", " rich ", "requests"], extra_pip=["wheel", "rich"]),
    )
    assert build._requirements() == ["rich", "requests", "wheel", "pyinstaller"]


# ---- real builds (slow: they download PyInstaller) --------------------------

slow = pytest.mark.skipif(
    os.environ.get("PY_BUILDER_SLOW") != "1", reason="set PY_BUILDER_SLOW=1 to run real PyInstaller builds"
)

FLAT = {
    "main.py": (
        "import sys\n"
        "from pathlib import Path\n"
        "import colorama\n\n"
        "def main():\n"
        '    data = Path(__file__).parent / "assets" / "msg.txt"\n'
        '    print("hello from the bundle:", data.read_text().strip(), colorama.__version__)\n\n'
        'if __name__ == "__main__":\n'
        "    main()\n"
    ),
    "requirements.txt": "colorama==0.4.6\n",
    "assets/msg.txt": "data file found\n",
}
PACKAGE = {
    "src/pkgapp/__init__.py": 'GREETING = "package app works"\n',
    "src/pkgapp/helper.py": "def shout(text):\n    return text.upper()\n",
    "src/pkgapp/__main__.py": (
        "from pathlib import Path\n"
        "from . import GREETING\n"
        "from .helper import shout\n\n"
        "def main():\n"
        '    extra = (Path(__file__).parent / "data" / "x.txt").read_text().strip()\n'
        '    print(shout(GREETING), "|", extra)\n\n'
        'if __name__ == "__main__":\n'
        "    main()\n"
    ),
    "src/pkgapp/data/x.txt": "relative data ok\n",
}


def write_project(root, files):
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def run_built(executable):
    return subprocess.run([str(executable)], capture_output=True, text=True, timeout=60)


@slow
def test_real_build_of_a_flat_console_project(tmp_path):
    root = write_project(tmp_path / "flat", FLAT)
    profile = analyze_project(root).profile
    assert profile.data_files == ["assets"]
    logs = []
    build = LocalBuild(root, profile, on_log=logs.append, smoke_seconds=20)
    result = build.run()
    assert result.ok, result.message + "\n" + "\n".join(logs[-30:])
    assert result.executable.is_file()
    output = run_built(result.executable)
    assert output.returncode == 0, output.stderr
    assert "hello from the bundle: data file found 0.4.6" in output.stdout
    assert result.log_path.read_text(encoding="utf-8").strip()

    # A second build reuses the environment instead of installing again.
    logs.clear()
    again = LocalBuild(root, profile, on_log=logs.append, smoke_test=False).run()
    assert again.ok, again.message
    assert any("Reusing the build environment" in line for line in logs)
    assert any("not installed again" in line for line in logs)


@slow
def test_real_build_of_a_src_layout_package_with_relative_imports(tmp_path):
    root = write_project(tmp_path / "pkg", PACKAGE)
    profile = analyze_project(root).profile
    assert profile.entry_point == "src/pkgapp/__main__.py"
    assert profile.data_files == ["src/pkgapp/data"]
    result = LocalBuild(root, profile, smoke_seconds=20).run()
    assert result.ok, result.message
    output = run_built(result.executable)
    assert output.returncode == 0, output.stderr
    assert "PACKAGE APP WORKS | relative data ok" in output.stdout


@slow
def test_real_build_that_crashes_is_caught_by_the_launch_check(tmp_path):
    root = write_project(tmp_path / "crash", {"main.py": 'raise RuntimeError("startup failure")\n'})
    profile = ProjectProfile(name="crash", entry_point="main.py")
    result = LocalBuild(root, profile, smoke_seconds=20).run()
    assert not result.ok
    assert "exit code" in result.message and "startup failure" in result.message
    assert result.executable is None


@slow
@pytest.mark.skipif(not sys.platform.startswith("linux") or not __import__("shutil").which("dpkg-deb"), reason="needs Linux with dpkg-deb")
def test_real_build_can_also_make_a_deb(tmp_path):
    root = write_project(tmp_path / "flat", FLAT)
    profile = analyze_project(root).profile
    stages = []
    build = LocalBuild(root, profile, on_stage=lambda n, s: stages.append((n, s)), smoke_seconds=20, make_installer=True)
    result = build.run()
    assert result.ok, result.message
    debs = list((root / "dist" / "installers").glob("*.deb"))
    assert len(debs) == 1 and str(debs[0]) in result.message
    assert ("Installer", "done") in stages
    listing = subprocess.run(["dpkg-deb", "-c", str(debs[0])], capture_output=True, text=True, check=True).stdout
    assert "./usr/share/applications/" in listing and "./opt/" in listing


def test_installer_problems_are_reported_as_build_errors(tmp_path, monkeypatch):
    root = write_project(tmp_path / "flat", FLAT)
    profile = analyze_project(root).profile
    build = LocalBuild(root, profile, make_installer=True)
    build.work_dir.mkdir(parents=True)
    from py_builder.generators import package_script

    real = package_script.load_script

    def broken():
        module = real()
        module.build_installer = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("dpkg-deb was not found."))
        return module

    monkeypatch.setattr(package_script, "load_script", broken)
    with pytest.raises(BuildError, match="dpkg-deb was not found"):
        build._installer()
