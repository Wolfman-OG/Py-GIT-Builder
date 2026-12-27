import pytest

from py_builder.config import (
    DEFAULT_VERSION,
    ProjectProfile,
    is_supported,
    load_profile,
    normalize_version,
    pick_from_requires,
    save_profile,
)


@pytest.mark.parametrize(
    "text, ok",
    [("3.12", True), ("3.13", True), ("3.14.1", True), ("3.99", True), ("4.0", True),
     ("3.11", False), ("3.9", False), ("2.7", False), ("3", False), ("abc", False), ("", False)],
)  # fmt: skip
def test_is_supported_accepts_any_version_from_3_12(text, ok):
    assert is_supported(text) is ok


def test_normalize_version():
    assert normalize_version("3.13.2") == "3.13"
    assert normalize_version("3.12") == "3.12"
    assert normalize_version("nope") == "nope"


@pytest.mark.parametrize(
    "spec, expected",
    [(None, DEFAULT_VERSION), ("", DEFAULT_VERSION), (">=3.12", DEFAULT_VERSION),
     (">=3.14", "3.14"), ("<3.13", "3.12"), ("==3.12.*", "3.12"), ("garbage", DEFAULT_VERSION),
     (">=3.20", DEFAULT_VERSION)],
)  # fmt: skip
def test_pick_from_requires(spec, expected):
    assert pick_from_requires(spec) == expected


def test_profile_round_trip(tmp_path):
    profile = ProjectProfile(
        name="Demo",
        version="1.2.3",
        publisher="Me",
        entry_point="main.py",
        python_version="3.13.1",
        app_type="gui",
        dependencies=["requests>=2", "rich"],
        data_files=["assets"],
        hidden_imports=["plugins.a"],
        extra_pip=["wheel"],
    )
    path = save_profile(tmp_path, profile)
    assert path.name == "packager.toml"
    loaded = load_profile(tmp_path)
    assert loaded is not None
    assert loaded.python_version == "3.13"  # normalized on save
    loaded.python_version = profile.python_version
    assert loaded == profile


def test_load_profile_missing_or_broken(tmp_path):
    assert load_profile(tmp_path) is None
    (tmp_path / "packager.toml").write_text("this is [not toml", encoding="utf-8")
    assert load_profile(tmp_path) is None


def test_from_dict_ignores_unknown_keys_and_bad_types():
    profile = ProjectProfile.from_dict(
        {"name": "x", "dependencies": "not a list", "surprise": 1, "app_type": 5}
    )
    assert profile.name == "x"
    assert profile.dependencies == []
    assert profile.app_type == "console"


def test_validate_reports_each_problem(tmp_path):
    (tmp_path / "main.py").write_text("", encoding="utf-8")
    good = ProjectProfile(name="a", entry_point="main.py")
    assert good.validate(tmp_path) == []
    bad = ProjectProfile(name="", entry_point="missing.py", python_version="3.10", app_type="x")
    problems = bad.validate(tmp_path)
    assert len(problems) == 4
    assert any("name" in p for p in problems)
    assert any("missing.py" in p for p in problems)
    assert any("3.10" in p for p in problems)
    assert any("app type" in p for p in problems)
    assert ProjectProfile(name="a", entry_point="notes.txt").validate()[0].startswith("The entry")
    icon_problem = ProjectProfile(name="a", entry_point="main.py", icon="no.png").validate(tmp_path)
    assert any("Icon" in p for p in icon_problem)
