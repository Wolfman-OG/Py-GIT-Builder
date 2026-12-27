import os

# Run Qt without a display. This must be set before PySide6 is imported.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from sample_projects import materialize  # noqa: E402


@pytest.fixture
def sample(tmp_path):
    """Return a function that writes a named sample project and gives its folder."""

    def make(name):
        return materialize(name, tmp_path)

    return make


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Keep tests from reading or writing the real settings file."""
    monkeypatch.setenv("PY_BUILDER_CONFIG_DIR", str(tmp_path / "config"))
