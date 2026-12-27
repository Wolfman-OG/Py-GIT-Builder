import pytest

from py_builder.analyzer import analyze_project
from py_builder.analyzer.dependencies import normalize_name, parse_requirements_text
from py_builder.analyzer.entrypoint import find_entry_points, is_ambiguous
from py_builder.analyzer.scan import ProjectScan, is_test_path
from py_builder.config import ProjectProfile, save_profile


def messages(result, level=None):
    return [f.message for f in result.findings if level is None or f.level == level]


def test_console_app_reads_requirements_and_follows_includes(sample):
    result = analyze_project(sample("console_app"))
    profile = result.profile
    assert profile.entry_point == "main.py"
    assert profile.app_type == "console"
    assert profile.dependencies == ["requests>=2.31", "rich", "colorama==0.4.6"]
    assert result.dependency_source == "requirements.txt"
    assert profile.name == "console_app"
    assert profile.version == "0.1.0"
    assert not any("guessed" in m for m in messages(result))


def test_tkinter_app_is_gui_with_icon_and_collapsed_asset_folder(sample):
    result = analyze_project(sample("tkinter_app"))
    profile = result.profile
    assert profile.entry_point == "app.py"
    assert profile.app_type == "gui"
    assert profile.dependencies == []  # tkinter is standard library
    assert profile.data_files == ["assets"]  # two files, one folder entry
    assert profile.icon == "assets/icon.png"


def test_pyside_src_layout_uses_pyproject(sample):
    result = analyze_project(sample("pyside_app"))
    profile = result.profile
    assert profile.name == "pyside-notes"
    assert profile.version == "2.1.0"
    assert profile.publisher == "Ada Lovelace"
    assert profile.entry_point == "src/notes/__main__.py"
    assert profile.app_type == "gui"
    assert profile.dependencies == ["PySide6>=6.6", "markdown"]
    assert result.dependency_source == "pyproject.toml"
    assert profile.python_version == "3.13"
    assert profile.data_files == ["src/notes/ui"]


def test_imports_are_mapped_and_local_modules_and_stdlib_excluded(sample):
    result = analyze_project(sample("no_requirements"))
    assert result.dependency_source == "imports"
    assert result.profile.dependencies == ["numpy", "opencv-python", "Pillow", "PyYAML"]
    assert any("guessed" in m for m in messages(result, "warning"))


def test_ambiguous_entry_points_are_flagged(sample):
    result = analyze_project(sample("ambiguous_entry"))
    assert [c.path for c in result.entry_candidates] == ["server.py", "worker.py"]
    assert is_ambiguous(result.entry_candidates)
    assert result.profile.entry_point == "server.py"
    assert any("Several files" in m for m in messages(result, "warning"))


def test_clear_entry_point_is_not_ambiguous(sample):
    result = analyze_project(sample("console_app"))
    assert not is_ambiguous(result.entry_candidates)


def test_dynamic_imports_add_literals_and_warn_about_computed_names(sample):
    result = analyze_project(sample("dynamic_imports"))
    assert result.profile.hidden_imports == ["plugins.csv_export"]
    warnings = messages(result, "warning")
    assert any("computed name" in m and "main.py:" in m for m in warnings)
    assert any("looks up plugins" in m for m in warnings)


def test_virtualenv_build_output_and_tests_are_ignored(sample):
    result = analyze_project(sample("noisy_project"))
    assert result.profile.dependencies == ["requests"]
    assert [c.path for c in result.entry_candidates] == ["main.py"]


def test_web_app_is_flagged(sample):
    result = analyze_project(sample("web_app"))
    assert result.profile.app_type == "web"
    assert any("web app" in m for m in messages(result, "warning"))


def test_syntax_error_file_is_reported_and_does_not_stop_analysis(sample):
    result = analyze_project(sample("syntax_error"))
    assert any("main.py has syntax errors" in m for m in messages(result, "warning"))
    paths = [c.path for c in result.entry_candidates]
    assert "good.py" in paths and "main.py" in paths


def test_empty_project_reports_an_error(sample):
    result = analyze_project(sample("empty_project"))
    assert result.profile.entry_point == ""
    assert any("No Python files" in m for m in messages(result, "error"))
    assert result.findings[0].level == "error"  # errors sort first


def test_saved_profile_overrides_detection_but_detected_is_kept(sample):
    root = sample("console_app")
    save_profile(root, ProjectProfile(name="Custom", entry_point="main.py", app_type="gui"))
    result = analyze_project(root)
    assert result.from_saved
    assert result.profile.name == "Custom"
    assert result.detected_profile.name == "console_app"
    assert messages(result)[0].startswith("Loaded your saved settings")
    fresh = analyze_project(root, use_saved=False)
    assert fresh.profile.name == "console_app" and not fresh.from_saved


def test_saved_profile_with_missing_entry_point_warns(sample):
    root = sample("console_app")
    save_profile(root, ProjectProfile(name="X", entry_point="gone.py"))
    assert any("no longer exists" in m for m in messages(analyze_project(root), "warning"))


def test_not_a_folder_raises(tmp_path):
    with pytest.raises(NotADirectoryError):
        analyze_project(tmp_path / "missing")


def test_requirements_parsing_handles_options_hashes_and_cycles(tmp_path):
    (tmp_path / "a.txt").write_text("-r b.txt\nalpha==1\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("-r a.txt\nbeta[extra]>=2 \\\n", encoding="utf-8")
    text = (
        "# comment\n\n-e .\n--no-binary :all:\n"
        "gamma==3 --hash=sha256:abcdef\n"
        "delta>=1  # trailing\n"
        "-r a.txt\n"
    )
    assert parse_requirements_text(text, tmp_path) == ["gamma==3", "delta>=1", "beta[extra]>=2", "alpha==1"]


def test_normalize_name():
    assert normalize_name("Foo_Bar[extra]>=1.0; python_version>'3'") == "foo-bar"
    assert normalize_name("name @ https://example.invalid/x.whl") == "name"


def test_is_test_path():
    assert is_test_path("tests/test_a.py")
    assert is_test_path("pkg/test_b.py")
    assert is_test_path("pkg/b_test.py")
    assert is_test_path("conftest.py")
    assert not is_test_path("pkg/testing_tools.py")  # the prefix is "testing_", not "test_"
    assert not is_test_path("src/app.py")


def test_entry_scoring_prefers_main_over_app(tmp_path):
    guard = 'if __name__ == "__main__":\n    pass\n'
    (tmp_path / "main.py").write_text(guard, encoding="utf-8")
    (tmp_path / "app.py").write_text(guard, encoding="utf-8")
    scan = ProjectScan.build(tmp_path)
    ranked = find_entry_points(scan)
    assert [c.path for c in ranked] == ["main.py", "app.py"]
    assert not is_ambiguous(ranked)
