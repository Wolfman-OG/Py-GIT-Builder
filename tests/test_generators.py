import ast

import pytest

from py_builder.analyzer import analyze_project
from py_builder.config import ProjectProfile
from py_builder.generators import (
    LAUNCHER_NAME,
    data_mapping,
    entry_module,
    safe_name,
    spec_text,
    write_build_files,
)


def run_spec(text):
    """Execute a spec file against stand-ins for PyInstaller's classes and return what it asked for."""
    calls = {}

    def fake(name):
        def build(*args, **kwargs):
            calls[name] = {"args": args, "kwargs": kwargs}
            return type(name, (), {"pure": [], "scripts": [], "binaries": [], "datas": []})()

        return build

    namespace = {n: fake(n) for n in ("Analysis", "PYZ", "EXE", "COLLECT", "BUNDLE")}
    exec(compile(text, "<spec>", "exec"), namespace)
    return calls


@pytest.mark.parametrize(
    "name, expected",
    [("My App", "My-App"), ("pyside-notes", "pyside-notes"), ("  ", "app"), ("a/b\\c:d", "a-b-c-d"),
     ("...x...", "x"), ("Büro Tool", "B-ro-Tool")],
)  # fmt: skip
def test_safe_name(name, expected):
    assert safe_name(name) == expected


def test_entry_module_for_package_and_script(sample):
    root = sample("pyside_app")
    assert entry_module(root, "src/notes/__main__.py") == "notes.__main__"
    flat = sample("console_app")
    assert entry_module(flat, "main.py") is None


def test_entry_module_walks_up_nested_packages(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    for rel in ("a/__init__.py", "a/b/__init__.py", "a/b/run.py"):
        (tmp_path / rel).write_text("", encoding="utf-8")
    assert entry_module(tmp_path, "a/b/run.py") == "a.b.run"


def test_data_mapping_keeps_files_beside_the_code_that_reads_them(sample):
    root = sample("pyside_app")
    pairs, notes = data_mapping(root, ["src/notes/ui", "src/notes/ui/main.ui"])
    assert notes == []
    assert pairs[0] == (str((root / "src/notes/ui").resolve()), "notes/ui")
    assert pairs[1] == (str((root / "src/notes/ui/main.ui").resolve()), "notes/ui")


def test_data_mapping_for_flat_project_and_bad_entries(sample):
    root = sample("tkinter_app")
    pairs, notes = data_mapping(root, ["assets", "assets/icon.png", "missing.txt", "../outside.txt"])
    assert pairs == [
        (str((root / "assets").resolve()), "assets"),
        (str((root / "assets/icon.png").resolve()), "assets"),
    ]
    assert any("does not exist" in n and "missing.txt" in n for n in notes)
    assert any("outside the project" in n for n in notes)


def test_spec_for_a_flat_console_project(sample, tmp_path):
    root = sample("console_app")
    profile = analyze_project(root).profile
    profile.name = "My Tool"
    files = write_build_files(profile, root, tmp_path / "work", platform="linux")
    assert files.launcher_path is None
    assert files.spec_path.name == "My-Tool.spec"
    ast.parse(files.spec_path.read_text(encoding="utf-8"))
    calls = run_spec(files.spec_path.read_text(encoding="utf-8"))
    analysis = calls["Analysis"]
    assert analysis["args"][0] == [str((root / "main.py").resolve())]
    assert analysis["kwargs"]["pathex"] == [str(root.resolve())]
    assert calls["EXE"]["kwargs"]["console"] is True
    assert calls["EXE"]["kwargs"]["name"] == "My-Tool"
    assert calls["COLLECT"]["kwargs"]["name"] == "My-Tool"
    assert "icon" not in calls["EXE"]["kwargs"]


def test_spec_for_a_package_entry_uses_a_launcher(sample, tmp_path):
    root = sample("pyside_app")
    profile = analyze_project(root).profile
    files = write_build_files(profile, root, tmp_path / "work", platform="linux")
    assert files.launcher_path is not None and files.launcher_path.name == LAUNCHER_NAME
    launcher = files.launcher_path.read_text(encoding="utf-8")
    ast.parse(launcher)
    assert 'runpy.run_module("notes.__main__"' in launcher
    calls = run_spec(files.spec_path.read_text(encoding="utf-8"))
    kwargs = calls["Analysis"]["kwargs"]
    assert calls["Analysis"]["args"][0] == [str(files.launcher_path)]
    assert kwargs["pathex"] == [str((root / "src").resolve()), str(root.resolve())]
    assert "notes.__main__" in kwargs["hiddenimports"]
    assert kwargs["datas"] == [(str((root / "src/notes/ui").resolve()), "notes/ui")]
    assert calls["EXE"]["kwargs"]["console"] is False  # a GUI app opens no terminal window
    assert any("started as notes.__main__" in n for n in files.notes)


def test_hidden_imports_are_deduplicated_and_kept_in_order(sample):
    root = sample("console_app")
    profile = ProjectProfile(name="x", entry_point="main.py", hidden_imports=["b", "a", "b", ""])
    text, _ = spec_text(profile, root, root / "main.py", profile.hidden_imports, "linux")
    assert run_spec(text)["Analysis"]["kwargs"]["hiddenimports"] == ["b", "a"]


@pytest.mark.parametrize(
    "platform, icon, used",
    [("win32", "assets/icon.ico", True), ("win32", "assets/icon.png", False),
     ("darwin", "assets/icon.icns", True), ("darwin", "assets/icon.png", False),
     ("linux", "assets/icon.png", False)],
)  # fmt: skip
def test_icon_is_only_used_when_the_system_accepts_its_format(sample, tmp_path, platform, icon, used):
    root = sample("tkinter_app")
    target = root / icon
    if not target.exists():
        target.write_bytes((root / "assets/icon.png").read_bytes())
    profile = ProjectProfile(name="x", entry_point="app.py", icon=icon, app_type="gui")
    files = write_build_files(profile, root, tmp_path / "w", platform=platform)
    kwargs = run_spec(files.spec_path.read_text(encoding="utf-8"))["EXE"]["kwargs"]
    assert ("icon" in kwargs) is used
    if platform != "linux" and not used:
        assert any("was not used" in n for n in files.notes)


def test_missing_icon_is_reported_not_fatal(sample, tmp_path):
    root = sample("console_app")
    profile = ProjectProfile(name="x", entry_point="main.py", icon="nope.ico")
    files = write_build_files(profile, root, tmp_path / "w", platform="win32")
    assert any("Icon file not found" in n for n in files.notes)


def test_macos_gui_apps_get_an_app_bundle_and_console_apps_do_not(sample, tmp_path):
    root = sample("tkinter_app")
    gui = ProjectProfile(name="Cool App", version="2.1", publisher="Acme Co", entry_point="app.py", app_type="gui")
    calls = run_spec(write_build_files(gui, root, tmp_path / "a", platform="darwin").spec_path.read_text())
    bundle = calls["BUNDLE"]["kwargs"]
    assert bundle["name"] == "Cool-App.app"
    assert bundle["bundle_identifier"] == "com.acmeco.coolapp"
    assert bundle["info_plist"]["CFBundleShortVersionString"] == "2.1"
    console = ProjectProfile(name="x", entry_point="app.py", app_type="console")
    assert "BUNDLE" not in run_spec(write_build_files(console, root, tmp_path / "b", platform="darwin").spec_path.read_text())
    assert "BUNDLE" not in run_spec(write_build_files(gui, root, tmp_path / "c", platform="linux").spec_path.read_text())
    assert "BUNDLE" not in run_spec(write_build_files(gui, root, tmp_path / "d", platform="win32").spec_path.read_text())


# ---- making apps smaller ---------------------------------------------------

from py_builder.generators.pyinstaller import (  # noqa: E402
    auto_excludes,
    deb_depends,
    drop_patterns,
    used_qt_modules,
)


def test_only_real_qt_imports_count_as_used(tmp_path):
    (tmp_path / "a.py").write_text("from PySide6.QtWidgets import QWidget\nfrom PySide6 import QtCore, QtGui\n")
    (tmp_path / "b.py").write_text("import PySide6.QtSvg\nNAMES = ['QtQml', 'QtPdf']  # only mentioned, not imported\n")
    (tmp_path / "broken.py").write_text("from PySide6.QtNetwork import (\n")  # cannot be parsed: kept to be safe
    assert used_qt_modules(tmp_path) == {"QtWidgets", "QtCore", "QtGui", "QtSvg", "QtNetwork"}


def test_unused_qt_modules_are_excluded_for_pyside_apps_only(tmp_path):
    (tmp_path / "a.py").write_text("from PySide6.QtWidgets import QWidget\nfrom PySide6.QtQml import QQmlEngine\n")
    gui = ProjectProfile(name="x", entry_point="a.py", dependencies=["PySide6>=6.6"], excludes=["gi"])
    items = auto_excludes(gui, tmp_path)
    assert "gi" in items and "PySide6.QtPdf" in items and "PySide6.QtWebEngineWidgets" in items
    assert "PySide6.QtQml" not in items and "PySide6.QtWidgets" not in items  # used, so kept
    other = ProjectProfile(name="x", entry_point="a.py", dependencies=["requests"], excludes=["tkinter"])
    assert auto_excludes(other, tmp_path) == ["tkinter"]


def test_excluded_qt_modules_also_drop_their_libraries():
    profile = ProjectProfile(name="x", entry_point="a.py", exclude_files=["*libqgtk3*"])
    patterns = drop_patterns(profile, ["PySide6.QtQuick", "gi"])
    assert "*Qt6Quick*" in patterns and "*Qt6EglFS*" in patterns and "*libqgtk3*" in patterns
    assert drop_patterns(ProjectProfile(name="x", entry_point="a.py"), ["gi"]) == []


def test_spec_removes_matching_files_from_the_bundle(sample, tmp_path):
    root = sample("tkinter_app")
    profile = ProjectProfile(name="x", entry_point="app.py", exclude_files=["PySide6/Qt/translations/*", "libgtk-3*"])
    text = write_build_files(profile, root, tmp_path / "w", platform="linux").spec_path.read_text()

    class Analysis:
        def __init__(self, *a, **k):
            self.pure, self.scripts = [], []
            self.binaries = [("PySide6/Qt/lib/libQt6Core.so.6", "/x", "BINARY"), ("libgtk-3.so.0", "/y", "BINARY")]
            self.datas = [("PySide6/Qt/translations/qt_de.qm", "/z", "DATA"), ("notes/ui/a.txt", "/w", "DATA")]

    seen = {}

    def grab(name):
        def build(*args, **kwargs):
            seen[name] = args
            return type(name, (), {})()
        return build

    namespace = {"Analysis": Analysis, "PYZ": grab("PYZ"), "EXE": grab("EXE"), "COLLECT": grab("COLLECT")}
    exec(compile(text, "<spec>", "exec"), namespace)
    kept_binaries = [e[0] for e in seen["COLLECT"][1]]
    kept_datas = [e[0] for e in seen["COLLECT"][2]]
    assert kept_binaries == ["PySide6/Qt/lib/libQt6Core.so.6"] and kept_datas == ["notes/ui/a.txt"]


def test_profile_keeps_its_slimming_settings_through_save_and_load(tmp_path):
    from py_builder.config import load_profile, save_profile

    profile = ProjectProfile(name="x", entry_point="a.py", excludes=["gi"], exclude_files=["*libfoo*"])
    save_profile(tmp_path, profile)
    loaded = load_profile(tmp_path)
    assert loaded.excludes == ["gi"] and loaded.exclude_files == ["*libfoo*"]


def test_deb_depends_on_the_qt_xcb_library_for_qt_apps():
    deps = deb_depends(ProjectProfile(name="x", entry_point="a.py", dependencies=["PySide6>=6.6"]))
    assert "libxcb-cursor0" in deps and "libegl1" in deps
    assert deb_depends(ProjectProfile(name="x", entry_point="a.py", dependencies=["requests"])) == []
