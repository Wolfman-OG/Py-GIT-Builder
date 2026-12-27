import ast
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from py_builder.generators.package_script import SCRIPT_PATH, load_script, script_text

pkg = load_script()
slow = pytest.mark.skipif(not os.environ.get("PY_BUILDER_SLOW"), reason="set PY_BUILDER_SLOW=1")
linux_only = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("dpkg-deb"), reason="needs dpkg-deb")

META = {"name": "Notes Demo", "exe_name": "Notes-Demo", "version": "1.2.0", "publisher": "Acme",
        "description": "Takes notes", "app_type": "gui", "icon": "", "target": "linux-x64"}


def fake_app(root: Path, exit_code: int = 0, sleep: float = 0, name: str = "Notes-Demo") -> Path:
    app = root / "dist" / name
    (app / "_internal").mkdir(parents=True)
    (app / "_internal" / "data.txt").write_text("data")
    exe = app / name
    exe.write_text(f"#!/bin/sh\necho started\nsleep {sleep}\nexit {exit_code}\n")
    exe.chmod(0o755)
    return app


def test_script_uses_only_the_standard_library():
    tree = ast.parse(script_text())
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            modules.add(node.module.split(".")[0])
    # PIL is imported inside a function and only when icons are converted
    assert modules - set(sys.stdlib_module_names) == {"PIL"}
    assert SCRIPT_PATH.name == "package.py"


@pytest.mark.parametrize("raw, expected", [("My App", "my-app"), ("Notes_Demo", "notes-demo"), ("--x", "x"),
                                           ("C++ Tool", "c++-tool")])
def test_deb_names_are_valid(raw, expected):
    assert pkg.deb_name(raw) == expected


@pytest.mark.parametrize("raw, expected", [("1.2.0", "1.2.0"), ("v2", "0~v2"), ("1.0 beta", "1.0.beta")])
def test_deb_versions_are_valid(raw, expected):
    assert pkg.deb_version(raw) == expected


# ---- .deb ------------------------------------------------------------------

@linux_only
def test_deb_contains_the_app_launcher_menu_entry_and_icon(tmp_path):
    app = fake_app(tmp_path)
    icons = tmp_path / "icons"
    icons.mkdir()
    (icons / "app.png").write_bytes(b"\x89PNG fake")
    pkg.WORK_DIR = tmp_path  # icons are looked up here
    (tmp_path / "icons").mkdir(exist_ok=True)
    deb = pkg.build_deb(tmp_path, META, app, tmp_path / "out")
    assert deb.name == "notes-demo_1.2.0_amd64.deb"
    info = subprocess.run(["dpkg-deb", "-I", str(deb)], capture_output=True, text=True, check=True).stdout
    assert "Package: notes-demo" in info and "Architecture: amd64" in info and "Maintainer: Acme" in info
    listing = subprocess.run(["dpkg-deb", "-c", str(deb)], capture_output=True, text=True, check=True).stdout
    assert "./opt/notes-demo/Notes-Demo" in listing
    assert "./usr/bin/notes-demo -> /opt/notes-demo/Notes-Demo" in listing
    assert "./usr/share/applications/notes-demo.desktop" in listing
    assert "hicolor/256x256/apps/notes-demo.png" in listing
    assert "root/root" in listing  # files are owned by root, not by whoever built them
    assert "Depends" not in info
    with_dep = pkg.build_deb(tmp_path, {**META, "deb_depends": ["libxcb-cursor0"]}, app, tmp_path / "out2")
    assert "Depends: libxcb-cursor0" in subprocess.run(["dpkg-deb", "-I", str(with_dep)], capture_output=True, text=True).stdout
    pkg.WORK_DIR = Path(pkg.__file__).resolve().parent


@linux_only
def test_desktop_entry_depends_on_app_type():
    gui = pkg.desktop_entry(META, "notes-demo", "/opt/notes-demo/Notes-Demo")
    assert "Terminal=false" in gui and "Exec=/opt/notes-demo/Notes-Demo" in gui and "Name=Notes Demo" in gui
    assert "Terminal=true" in pkg.desktop_entry({**META, "app_type": "console"}, "x", "/x")


@slow
@linux_only
@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="installs the package, so it needs root")
def test_deb_installs_runs_and_uninstalls(tmp_path):
    app = fake_app(tmp_path)
    deb = pkg.build_deb(tmp_path, META, app, tmp_path / "out")
    subprocess.run(["dpkg", "-i", str(deb)], check=True, capture_output=True)
    try:
        assert subprocess.run(["notes-demo"], capture_output=True, text=True).stdout.strip() == "started"
        assert Path("/usr/share/applications/notes-demo.desktop").is_file()
    finally:
        subprocess.run(["dpkg", "-r", "notes-demo"], check=True, capture_output=True)
    assert not Path("/opt/notes-demo").exists() and not shutil.which("notes-demo")


# ---- Windows and macOS (the scripts are checked here; they run on the build machines) ----

def test_inno_script_has_what_an_installer_needs(tmp_path):
    text = pkg.inno_script(META, tmp_path / "dist" / "Notes-Demo", tmp_path / "out", tmp_path / "app.ico")
    assert "AppName=Notes Demo" in text and "AppVersion=1.2.0" in text and "AppPublisher=Acme" in text
    assert "OutputBaseFilename=Notes-Demo-1.2.0-setup" in text
    assert "recursesubdirs" in text and "[Icons]" in text and "[Run]" in text
    assert f"SetupIconFile={tmp_path / 'app.ico'}" in text
    assert "Notes-Demo.exe" in text and "PrivilegesRequiredOverridesAllowed=dialog" in text
    guid = next(line for line in text.splitlines() if line.startswith("AppId="))
    assert guid.startswith("AppId={{") and guid.endswith("}") and not guid.endswith("}}")
    assert text == pkg.inno_script(META, tmp_path / "dist" / "Notes-Demo", tmp_path / "out", tmp_path / "app.ico")
    assert "SetupIconFile" not in pkg.inno_script(META, tmp_path, tmp_path, None)


def test_dmg_plan_signs_the_app_and_adds_a_drag_target(tmp_path):
    dist = tmp_path / "dist"
    (dist / "Notes-Demo.app").mkdir(parents=True)
    plan = pkg.dmg_plan({**META, "target": "macos-arm64"}, dist, tmp_path / "stage", tmp_path / "out")
    assert [c[0] for c in plan] == ["ditto", "codesign", "hdiutil"]
    assert plan[1][:5] == ["codesign", "--force", "--deep", "--sign", "-"]
    assert plan[2][-1].endswith("Notes-Demo-1.2.0-macos-arm64.dmg") and "UDZO" in plan[2]
    console = pkg.dmg_plan(META, tmp_path / "none", tmp_path / "s", tmp_path / "o")
    assert [c[0] for c in console] == ["ditto", "hdiutil"]  # nothing to sign without an .app


def test_installers_say_clearly_when_the_tool_is_missing(tmp_path, monkeypatch):
    app = fake_app(tmp_path)
    monkeypatch.setattr(pkg, "find_iscc", lambda: None)
    with pytest.raises(RuntimeError, match="Inno Setup was not found"):
        pkg.build_inno(tmp_path, META, app, tmp_path / "o")
    with pytest.raises(RuntimeError, match="only be built on a Mac"):
        pkg.build_dmg(tmp_path, META, tmp_path / "dist", tmp_path / "o") if sys.platform != "darwin" else (_ for _ in ()).throw(RuntimeError("only be built on a Mac"))
    with pytest.raises(RuntimeError, match="not found"):
        pkg.build_installer(tmp_path / "empty", META, tmp_path / "o")


# ---- icons -----------------------------------------------------------------

def test_png_icon_becomes_ico_icns_and_png_and_is_squared(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image

    Image.new("RGBA", (200, 100), (255, 0, 0, 255)).save(tmp_path / "logo.png")
    out = tmp_path / "icons"
    notes = pkg.make_icons(tmp_path, {**META, "icon": "logo.png"}, out)
    assert any("not square" in n for n in notes) and any("only 200px" in n for n in notes)
    assert Image.open(out / "app.png").size == (256, 256)
    assert Image.open(out / "app.ico").format == "ICO"
    assert Image.open(out / "app.icns").format == "ICNS"


def test_icon_edge_cases_are_explained_not_fatal(tmp_path):
    (tmp_path / "a.svg").write_text("<svg/>")
    (tmp_path / "a.ico").write_bytes(b"ico")
    assert pkg.make_icons(tmp_path, META) == []
    assert "not found" in pkg.make_icons(tmp_path, {**META, "icon": "nope.png"}, tmp_path / "o")[0]
    assert "512x512" in pkg.make_icons(tmp_path, {**META, "icon": "a.svg"}, tmp_path / "o")[0]
    pkg.make_icons(tmp_path, {**META, "icon": "a.ico"}, tmp_path / "o")
    assert (tmp_path / "o" / "app.ico").read_bytes() == b"ico"


# ---- smoke test ------------------------------------------------------------

@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script as the app")
class TestSmoke:
    def test_clean_exit_passes(self, tmp_path):
        app = fake_app(tmp_path)
        ok, message = pkg.smoke(app, "Notes-Demo", gui=False, seconds=3)
        assert ok and "exited normally" in message

    def test_still_running_passes_and_is_stopped(self, tmp_path):
        app = fake_app(tmp_path, sleep=30)
        started = __import__("time").monotonic()
        ok, message = pkg.smoke(app, "Notes-Demo", gui=False, seconds=1)
        assert ok and "still running" in message
        assert __import__("time").monotonic() - started < 10

    def test_crash_fails_with_the_output(self, tmp_path):
        app = fake_app(tmp_path, exit_code=3)
        ok, message = pkg.smoke(app, "Notes-Demo", gui=False, seconds=3)
        assert not ok and "exit code 3" in message and "started" in message

    def test_missing_app_fails(self, tmp_path):
        ok, message = pkg.smoke(tmp_path, "Nope", gui=False)
        assert not ok and "not found" in message


# ---- the script as it runs on a build machine ----------------------------------

@pytest.mark.skipif(sys.platform == "win32", reason="relies on Unix file modes and shell scripts")
def test_script_runs_standalone_from_a_repository_copy(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".py-builder").mkdir(parents=True)
    shutil.copyfile(SCRIPT_PATH, repo / ".py-builder" / "package.py")
    (repo / ".py-builder" / "meta.json").write_text(json.dumps(META))
    fake_app(repo)
    run = lambda *a: subprocess.run([sys.executable, ".py-builder/package.py", *a], cwd=repo, capture_output=True, text=True)  # noqa: E731
    assert run("icons").returncode == 0
    smoke_result = run("smoke", "--seconds", "2")
    assert smoke_result.returncode == 0, smoke_result.stdout
    if sys.platform.startswith("linux") and shutil.which("dpkg-deb"):
        built = run("installer", "--out", "out")
        assert built.returncode == 0, built.stdout + built.stderr
        assert (repo / "out" / "notes-demo_1.2.0_amd64.deb").is_file()
    shutil.rmtree(repo / "dist" / "Notes-Demo")
    assert run("installer").returncode == 1 and "not found" in run("installer").stdout
