"""Start Py Builder: `py-builder` or `python -m py_builder [project folder]`."""

from __future__ import annotations

import sys

from . import __version__


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in {"--version", "-V"}:
        print(f"Py Builder {__version__}")
        return 0

    # Qt is imported here so `--version` and the analyzer work without a display.
    from PySide6.QtWidgets import QApplication

    from .gui.main_window import MainWindow
    from .gui.theme import ThemeManager
    from .storage import Settings

    app = QApplication([sys.argv[0], *args])
    app.setApplicationName("Py Builder")
    app.setApplicationVersion(__version__)
    settings = Settings.load()
    theme = ThemeManager(app, settings)
    window = MainWindow(settings, theme)
    window.show()
    if args and not args[0].startswith("-"):
        window.open_folder(args[0])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
