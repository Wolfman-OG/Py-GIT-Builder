"""Small sample projects used by the tests and for trying the GUI by hand.

Write them all to a folder with:

    python tests/sample_projects.py /path/to/samples
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

# A valid 1x1 PNG, so icon and data file detection have a real file to find.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

SAMPLES: dict[str, dict[str, str | bytes]] = {
    # Console app with a pinned requirements file and a comment.
    "console_app": {
        "main.py": (
            "import argparse\n"
            "import requests\n"
            "from rich import print\n\n"
            "def main():\n"
            "    parser = argparse.ArgumentParser()\n"
            "    parser.parse_args()\n"
            "    print(requests.__version__)\n\n"
            'if __name__ == "__main__":\n'
            "    main()\n"
        ),
        "requirements.txt": "# runtime\nrequests>=2.31  # http\nrich\n-r extra.txt\n--index-url https://example.invalid/simple\n",
        "extra.txt": "colorama==0.4.6\n",
    },
    # Tkinter GUI with an assets folder and an icon, and no dependency files.
    "tkinter_app": {
        "app.py": (
            "import tkinter as tk\n\n"
            "def main():\n"
            "    root = tk.Tk()\n"
            "    root.mainloop()\n\n"
            'if __name__ == "__main__":\n'
            "    main()\n"
        ),
        "assets/icon.png": PNG,
        "assets/logo.png": PNG,
    },
    # PySide6 app in a src layout with pyproject metadata, a script target and a UI file.
    "pyside_app": {
        "pyproject.toml": (
            "[project]\n"
            'name = "pyside-notes"\n'
            'version = "2.1.0"\n'
            'requires-python = ">=3.12"\n'
            'authors = [{ name = "Ada Lovelace", email = "ada@example.invalid" }]\n'
            'dependencies = ["PySide6>=6.6", "markdown"]\n\n'
            "[project.scripts]\n"
            'notes = "notes.__main__:main"\n'
        ),
        "src/notes/__init__.py": '__version__ = "2.1.0"\n',
        "src/notes/__main__.py": (
            "from PySide6.QtWidgets import QApplication\n\n"
            "def main():\n"
            "    app = QApplication([])\n"
            "    app.exec()\n\n"
            'if __name__ == "__main__":\n'
            "    main()\n"
        ),
        "src/notes/ui/main.ui": "<ui version='4.0'/>\n",
    },
    # No requirements anywhere: dependencies must be guessed from imports.
    "no_requirements": {
        "main.py": (
            "import os\n"
            "import json\n"
            "import cv2\n"
            "import yaml\n"
            "import numpy as np\n"
            "from PIL import Image\n"
            "from helpers import load\n"
            "from . import sibling\n\n"
            'if __name__ == "__main__":\n'
            "    load()\n"
        ),
        "helpers.py": "def load():\n    return None\n",
    },
    # Two scripts that both look like entry points.
    "ambiguous_entry": {
        "server.py": 'def serve():\n    pass\n\nif __name__ == "__main__":\n    serve()\n',
        "worker.py": 'def work():\n    pass\n\nif __name__ == "__main__":\n    work()\n',
    },
    # Plugins loaded by name: one literal import, one computed.
    "dynamic_imports": {
        "main.py": (
            "import importlib\n"
            "import pkgutil\n\n"
            "def run(name):\n"
            '    importlib.import_module("plugins.csv_export")\n'
            "    importlib.import_module(name)\n"
            "    list(pkgutil.iter_modules())\n\n"
            'if __name__ == "__main__":\n'
            '    run("x")\n'
        ),
        "plugins/__init__.py": "",
        "plugins/csv_export.py": "VALUE = 1\n",
    },
    # Folders that must be ignored: a virtual environment, build output and tests.
    "noisy_project": {
        "main.py": 'import requests\n\nif __name__ == "__main__":\n    print(requests)\n',
        "tests/test_main.py": "import pytest\n\ndef test_x():\n    assert True\n",
        "build/main.py": 'import ghostpkg\n\nif __name__ == "__main__":\n    pass\n',
        "myenv/pyvenv.cfg": "home = /usr/bin\n",
        "myenv/lib/site.py": 'import evilpkg\n\nif __name__ == "__main__":\n    pass\n',
    },
    # A web app.
    "web_app": {
        "app.py": (
            "from flask import Flask\n\n"
            "app = Flask(__name__)\n\n"
            'if __name__ == "__main__":\n'
            "    app.run()\n"
        ),
    },
    # One broken file next to a working one.
    "syntax_error": {
        "main.py": "def broken(:\n    pass\n",
        "good.py": 'import json\n\nif __name__ == "__main__":\n    print(json)\n',
    },
    # Nothing to package.
    "empty_project": {
        "notes.txt": "nothing here\n",
    },
}


def materialize(name: str, dest: Path) -> Path:
    """Write one sample project into `dest/name` and return that folder."""
    root = Path(dest) / name
    for rel, content in SAMPLES[name].items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    root.mkdir(parents=True, exist_ok=True)
    return root


def materialize_all(dest: Path) -> list[Path]:
    return [materialize(name, dest) for name in SAMPLES]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python tests/sample_projects.py <destination folder>")
    for folder in materialize_all(Path(sys.argv[1])):
        print(folder)
