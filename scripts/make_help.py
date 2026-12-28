"""Take the screenshots for the user guide and copy the guide into the app.

    python scripts/make_help.py

Run it again whenever a screen changes. It writes docs/images/*.png, then copies
docs/USER_GUIDE.md and the images to src/py_builder/gui/help/ so the Help window shows them.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

WIDTH = 700  # screenshots are scaled to fit the Help window


def main() -> int:
    from PySide6.QtCore import Qt, QThreadPool
    from PySide6.QtWidgets import QApplication

    from py_builder.gui.github_dialog import GitHubSignInDialog
    from py_builder.gui.main_window import MainWindow
    from py_builder.gui.theme import ThemeManager
    from py_builder.storage import Settings
    from sample_projects import materialize

    work = Path(tempfile.mkdtemp(prefix="pbh-"))
    os.environ["PY_BUILDER_CONFIG_DIR"] = str(work / "config")
    app = QApplication.instance() or QApplication([])
    settings = Settings()
    theme = ThemeManager(app, settings)
    window = MainWindow(settings, theme)
    window.resize(960, 780)
    window.show()

    images = ROOT / "docs" / "images"
    images.mkdir(parents=True, exist_ok=True)

    def shot(widget, name: str) -> None:
        app.processEvents()
        pixmap = widget.grab().scaledToWidth(WIDTH, Qt.TransformationMode.SmoothTransformation)
        pixmap.save(str(images / name))

    shot(window, "01-project.png")
    sample = materialize("tkinter_app", work)
    friendly = work / "Projects" / "notes_app"  # a tidy path for the screenshots
    friendly.parent.mkdir()
    sample.rename(friendly)
    window.open_folder(friendly)
    QThreadPool.globalInstance().waitForDone()
    app.processEvents()
    for step, name in ((1, "02-review.png"), (2, "03-targets.png"), (3, "04-signing.png"), (4, "05-build.png")):
        window.go_to(step)
        shot(window, name)
    from py_builder.gui.theme import ThemeMode

    window.go_to(1)
    window.theme_box.setCurrentIndex(window.theme_box.findData(ThemeMode.DARK.value))  # also applies it
    shot(window, "07-dark.png")
    window.theme_box.setCurrentIndex(window.theme_box.findData(ThemeMode.LIGHT.value))
    dialog = GitHubSignInDialog(window._github, window)
    dialog.show()
    shot(dialog, "06-github.png")
    dialog.close()
    window.close()

    help_dir = ROOT / "src" / "py_builder" / "gui" / "help"
    if help_dir.exists():
        shutil.rmtree(help_dir)
    (help_dir / "images").mkdir(parents=True)
    guide = (ROOT / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    # The in-app copy cannot open files from the project, so name the guide instead of linking it.
    guide = guide.replace("[SIGNING.md](../SIGNING.md)", "SIGNING.md in the Py Builder project on GitHub")
    (help_dir / "guide.md").write_text(guide, encoding="utf-8")
    for png in sorted(images.glob("*.png")):
        shutil.copyfile(png, help_dir / "images" / png.name)
    shutil.rmtree(work, ignore_errors=True)
    print(f"{len(list(images.glob('*.png')))} screenshots written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
