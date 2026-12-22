"""The packaging script that is pushed to build machines, and a way to use it here too.

The script lives in `assets/package.py`, a real file so it can be tested and read. It is
found next to this module, also inside a packaged Py Builder (where it is bundled as data).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

SCRIPT_PATH = Path(__file__).resolve().parent / "assets" / "package.py"


def script_text() -> str:
    return SCRIPT_PATH.read_text(encoding="utf-8")


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("py_builder_package_script", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
