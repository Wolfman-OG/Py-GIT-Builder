"""Decide whether a project is a GUI, console or web app from its imports."""

from __future__ import annotations

from .dependencies import collect_imported_modules
from .scan import ProjectScan

GUI_MODULES = frozenset(
    {
        "tkinter",
        "customtkinter",
        "ttkbootstrap",
        "PySide6",
        "PySide2",
        "PyQt5",
        "PyQt6",
        "wx",
        "kivy",
        "pygame",
        "flet",
        "toga",
        "dearpygui",
        "pyglet",
        "arcade",
        "gi",
    }
)
WEB_MODULES = frozenset(
    {"flask", "django", "fastapi", "streamlit", "uvicorn", "gunicorn", "starlette", "aiohttp", "tornado", "bottle"}
)


def detect_app_type(scan: ProjectScan) -> tuple[str, str]:
    """Return (app type, evidence). The evidence is the import that decided it, or "".

    GUI wins over web because a desktop window is what the user sees, and a GUI app
    that also uses an HTTP library is still a GUI app.
    """
    tops = sorted({module.split(".")[0] for module in collect_imported_modules(scan)})
    for module in tops:
        if module in GUI_MODULES:
            return "gui", module
    for module in tops:
        if module in WEB_MODULES:
            return "web", module
    return "console", ""
