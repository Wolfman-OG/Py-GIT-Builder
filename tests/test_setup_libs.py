import hashlib
import sys
import importlib.util
import json
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "src/py_builder/generators/assets/setup_libs.py"
spec = importlib.util.spec_from_file_location("setup_libs", SCRIPT)
sl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sl)

pkg = importlib.util.spec_from_file_location("pkgscript", SCRIPT.with_name("package.py"))
package = importlib.util.module_from_spec(pkg)
pkg.loader.exec_module(package)


def make_app(tmp_path, with_qt=True):
    app = tmp_path / "dist" / "Demo"
    (app / "_internal" / "other").mkdir(parents=True)
    (app / "_internal" / "other" / "x.bin").write_bytes(b"x")
    (app / "Demo").write_text("#!/bin/sh\necho hi\n")
    if with_qt:
        (app / "_internal" / "PySide6" / "Qt" / "lib").mkdir(parents=True)
        (app / "_internal" / "PySide6" / "Qt" / "lib" / "libQt6Core.so.6").write_bytes(b"q" * 5000)
        (app / "_internal" / "shiboken6").mkdir()
        (app / "_internal" / "shiboken6" / "s.so").write_bytes(b"s")
    return app


META = {"name": "Demo", "exe_name": "Demo", "version": "1.0.0", "libs_how_to_get": "Ask the sender."}


def split(tmp_path, monkeypatch):
    def fake_setup(meta, work):
        (work / "fake-setup").write_bytes(b"setup")
        return work / "fake-setup"

    monkeypatch.setattr(package, "build_setup_exe", fake_setup)
    (tmp_path / "work").mkdir()
    return package.split_libs(make_app(tmp_path), META, tmp_path / "out", tmp_path / "work")


@pytest.mark.skipif(sys.platform == "win32", reason="relies on Unix file modes and shell scripts")
def test_split_moves_qt_out_and_writes_instructions(tmp_path, monkeypatch):
    base, archive = split(tmp_path, monkeypatch)
    assert not (base / "_internal" / "PySide6").exists() and (base / "_internal" / "other" / "x.bin").exists()
    needs = json.loads((base / "needs.json").read_text())
    assert needs["archive"] == archive.name == "demo-libs_1.0.0.tar.xz"
    assert needs["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert (base / "Demo-setup").is_file() and (base / "Demo-launch").stat().st_mode & 0o111
    assert "demo/app-1.0.0" in (base / "Demo-launch").read_text()
    assert "Ask the sender." in sl.instructions_text(needs)


def test_nothing_to_split_is_an_error(tmp_path):
    with pytest.raises(RuntimeError, match="no Qt libraries"):
        package.split_libs(make_app(tmp_path, with_qt=False), META, tmp_path / "out", tmp_path / "work")


def test_setup_installs_a_complete_copy_for_the_user(tmp_path, monkeypatch):
    base, archive = split(tmp_path, monkeypatch)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    needs = sl.load_needs(base)
    sl.check_archive(archive, needs)
    dest = sl.install(base, archive, needs)
    assert (dest / "_internal" / "PySide6" / "Qt" / "lib" / "libQt6Core.so.6").stat().st_size == 5000
    assert (dest / "_internal" / "other" / "x.bin").exists() and not (dest / "Demo-setup").exists()
    assert sl.already_installed(needs) == dest and not (dest.parent / (dest.name + ".partial")).exists()


def test_a_wrong_or_damaged_file_is_refused(tmp_path, monkeypatch):
    base, archive = split(tmp_path, monkeypatch)
    needs = sl.load_needs(base)
    bad = tmp_path / "bad.tar.xz"
    bad.write_bytes(archive.read_bytes()[:-10] + b"0" * 10)
    with pytest.raises(sl.SetupError):
        sl.check_archive(bad, needs)


def test_unsafe_archives_are_refused(tmp_path, monkeypatch):
    base, _ = split(tmp_path, monkeypatch)
    needs = sl.load_needs(base)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    evil = tmp_path / "evil.tar.xz"
    with tarfile.open(evil, "w:xz") as tar:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        import io
        tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(sl.SetupError, match="unsafe"):
        sl.install(base, evil, needs)
    assert not (tmp_path / "data" / "demo" / "escape.txt").exists()
    assert not list((tmp_path / "data" / "demo").glob("*.partial"))


def test_archive_is_found_in_search_folders(tmp_path, monkeypatch):
    base, archive = split(tmp_path, monkeypatch)
    needs = sl.load_needs(base)
    folder = tmp_path / "Dl"
    folder.mkdir()
    needs["search"] = [str(folder)]
    assert sl.find_archives(needs, base) == []
    (folder / archive.name).write_bytes(archive.read_bytes())
    assert sl.find_archives(needs, base) == [folder / archive.name]


def test_profile_setting_reaches_the_build_script(tmp_path):
    from py_builder.config import ProjectProfile
    from py_builder.generators.pyinstaller import installer_meta

    assert installer_meta(ProjectProfile(name="A", split_libs=True))["split_libs"] is True
    assert ProjectProfile.from_dict({"split_libs": True}).split_libs is True
    assert ProjectProfile.from_dict({"split_libs": "yes"}).split_libs is False


def test_other_big_folders_move_too(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    (app / "_internal" / "huge").mkdir()
    (app / "_internal" / "huge" / "blob").write_bytes(b"0" * (11 * 1024 * 1024))
    monkeypatch.setattr(package, "build_setup_exe", lambda m, w: [(w / "s").write_bytes(b"x"), w / "s"][1])
    (tmp_path / "work").mkdir()
    base, archive = package.split_libs(app, META, tmp_path / "out", tmp_path / "work")
    assert not (base / "_internal" / "huge").exists() and (base / "_internal" / "other").exists()
    with tarfile.open(archive) as tar:
        assert any(n.startswith("_internal/huge") for n in tar.getnames())
