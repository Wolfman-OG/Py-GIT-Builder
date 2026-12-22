"""Light, dark and follow-system themes.

All colors come from two token sets. No widget hard-codes a color: widgets pick up
the palette, and the stylesheet below reads the same tokens. Switching theme rebuilds
both, so every widget changes together.
"""

from __future__ import annotations

from enum import Enum
from string import Template

from PySide6.QtCore import QObject, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QStyleFactory, QWidget

from ..storage import Settings
from ..storage.settings import config_dir


class ThemeMode(str, Enum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


LIGHT_TOKENS: dict[str, str] = {
    "bg": "#f6f7f9",
    "surface": "#ffffff",
    "surface_alt": "#eceff4",
    "text": "#1b1f27",
    "text_muted": "#566072",
    "border": "#cdd3dd",
    "accent": "#2457d6",
    "accent_text": "#ffffff",
    "warn": "#7a4f00",
    "warn_bg": "#fff1cf",
    "error": "#a3190d",
    "error_bg": "#fde6e3",
    "info": "#1b1f27",
    "info_bg": "#eceff4",
    "disabled": "#8e97a6",
}
DARK_TOKENS: dict[str, str] = {
    "bg": "#14171c",
    "surface": "#1c2027",
    "surface_alt": "#262c36",
    "text": "#e6e9ef",
    "text_muted": "#a0aaba",
    "border": "#3a4250",
    "accent": "#7aa5ff",
    "accent_text": "#0b1220",
    "warn": "#f3cd70",
    "warn_bg": "#3a2f12",
    "error": "#ff9a90",
    "error_bg": "#3d1b18",
    "info": "#e6e9ef",
    "info_bg": "#262c36",
    "disabled": "#6f7a8b",
}
SPACING = {"radius": "8px", "radius_lg": "12px", "pad": "10px"}

_QSS = Template(
    """
QWidget { color: $text; }
QToolTip { background: $surface; color: $text; border: 1px solid $border; padding: 4px; }
QScrollArea { background: transparent; border: none; }
QWidget#reviewBody { background: transparent; }

QLineEdit, QPlainTextEdit, QComboBox, QListWidget {
    background: $surface; color: $text; border: 1px solid $border;
    border-radius: $radius; padding: 6px 8px;
    selection-background-color: $accent; selection-color: $accent_text;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: $accent; }
QComboBox { padding-right: 26px; }
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 24px; border: none; background: transparent;
}
QComboBox::down-arrow { image: url("$arrow"); width: 12px; height: 8px; }
QComboBox QAbstractItemView {
    background: $surface; color: $text; border: 1px solid $border;
    selection-background-color: $accent; selection-color: $accent_text;
}
QListWidget::item { padding: 4px 6px; border-radius: 6px; }
QListWidget::item:hover { background: $surface_alt; }

QPushButton {
    background: $surface_alt; color: $text; border: 1px solid $border;
    border-radius: $radius; padding: 7px 16px;
}
QPushButton:hover { border-color: $accent; }
QPushButton:disabled { color: $disabled; }
QPushButton[primary="true"] { background: $accent; color: $accent_text; border-color: $accent; }
QPushButton[primary="true"]:disabled {
    background: $surface_alt; color: $disabled; border-color: $border;
}

QGroupBox {
    border: 1px solid $border; border-radius: $radius_lg;
    margin-top: 16px; padding: 14px 12px 10px 12px;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 12px; padding: 0 6px; color: $text_muted;
}

QFrame#dropZone {
    background: $surface; border: 2px dashed $border; border-radius: $radius_lg;
}
QFrame#dropZone[active="true"] { border-color: $accent; background: $surface_alt; }

QLabel#appTitle { font-size: 18px; font-weight: 600; }
QLabel#pageTitle { font-size: 16px; font-weight: 600; }
QLabel[muted="true"] { color: $text_muted; }
QLabel[level="info"] {
    background: $info_bg; color: $info; border-radius: 6px; padding: 6px 10px;
}
QLabel[level="warning"] {
    background: $warn_bg; color: $warn; border-radius: 6px; padding: 6px 10px;
}
QLabel[level="error"] {
    background: $error_bg; color: $error; border-radius: 6px; padding: 6px 10px;
}

QLabel[step="current"] {
    background: $accent; color: $accent_text; border-radius: 13px; padding: 4px 14px;
}
QLabel[step="done"] {
    background: $surface_alt; color: $text; border-radius: 13px; padding: 4px 14px;
}
QLabel[step="todo"] {
    color: $text; border: 1px solid $border; border-radius: 13px; padding: 3px 13px;
}
QLabel[step="locked"] {
    color: $disabled; border: 1px dashed $border; border-radius: 13px; padding: 3px 13px;
}

QLabel[stage="pending"] {
    color: $text_muted; border: 1px solid $border; border-radius: 12px; padding: 2px 12px;
}
QLabel[stage="running"] {
    background: $accent; color: $accent_text; border-radius: 12px; padding: 3px 13px;
}
QLabel[stage="done"] {
    background: $surface_alt; color: $text; border-radius: 12px; padding: 3px 13px;
}
QLabel[stage="skipped"] {
    color: $disabled; border: 1px dashed $border; border-radius: 12px; padding: 2px 12px;
}
QLabel[stage="failed"] {
    background: $error_bg; color: $error; border: 1px solid $error;
    border-radius: 12px; padding: 2px 12px;
}
QPlainTextEdit#logConsole { padding: 8px; }
QLabel#deviceCode { font-size: 28px; font-weight: 700; letter-spacing: 4px; padding: 10px; }
"""
)


def tokens_for(scheme: str) -> dict[str, str]:
    return DARK_TOKENS if scheme == "dark" else LIGHT_TOKENS


def build_palette(tokens: dict[str, str]) -> QPalette:
    palette = QPalette()
    role = QPalette.ColorRole
    group = QPalette.ColorGroup
    colors = {
        role.Window: tokens["bg"],
        role.WindowText: tokens["text"],
        role.Base: tokens["surface"],
        role.AlternateBase: tokens["surface_alt"],
        role.Text: tokens["text"],
        role.Button: tokens["surface_alt"],
        role.ButtonText: tokens["text"],
        role.ToolTipBase: tokens["surface"],
        role.ToolTipText: tokens["text"],
        role.Highlight: tokens["accent"],
        role.HighlightedText: tokens["accent_text"],
        role.PlaceholderText: tokens["text_muted"],
        role.Link: tokens["accent"],
        role.BrightText: tokens["error"],
    }
    for color_role, value in colors.items():
        palette.setColor(color_role, QColor(value))
    for color_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(group.Disabled, color_role, QColor(tokens["disabled"]))
    return palette


def write_arrow_icon(color: str, scheme: str) -> str:
    """Draw the combo box arrow in `color`, save it as a PNG and return its path.

    A stylesheet can only point at an image file, so the arrow is drawn once per
    theme. Returns an empty string when the file cannot be written.
    """
    pixmap = QPixmap(12, 8)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPolygon(QPolygonF([QPointF(1, 1.5), QPointF(11, 1.5), QPointF(6, 6.5)]))
    painter.end()
    path = config_dir() / f"arrow-{scheme}.png"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ""
    return path.as_posix() if pixmap.save(str(path), "PNG") else ""


def build_stylesheet(tokens: dict[str, str], arrow: str = "") -> str:
    return _QSS.substitute({**SPACING, **tokens, "arrow": arrow})


def set_property(widget: QWidget, name: str, value: object) -> None:
    """Set a dynamic property and re-apply the stylesheet so selectors pick it up."""
    widget.setProperty(name, value)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


class ThemeManager(QObject):
    """Applies the chosen theme to the whole application and follows the system."""

    themeChanged = Signal(str)  # the effective scheme: "light" or "dark"

    def __init__(self, app: QApplication, settings: Settings) -> None:
        super().__init__()
        self._app = app
        self._settings = settings
        self._applying = False
        try:
            self._mode = ThemeMode(settings.theme)
        except ValueError:
            self._mode = ThemeMode.SYSTEM
        # Fusion draws the same on every OS, so the tokens look the same everywhere.
        fusion = QStyleFactory.create("Fusion")
        if fusion is not None:
            app.setStyle(fusion)
        hints = app.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._on_system_scheme_changed)
        self.apply()

    @property
    def mode(self) -> ThemeMode:
        return self._mode

    def effective_scheme(self) -> str:
        if self._mode is ThemeMode.LIGHT:
            return "light"
        if self._mode is ThemeMode.DARK:
            return "dark"
        hints = self._app.styleHints()
        if hasattr(hints, "colorScheme") and hints.colorScheme() == Qt.ColorScheme.Dark:
            return "dark"
        return "light"

    def set_mode(self, mode: ThemeMode) -> None:
        self._mode = mode
        self._settings.theme = mode.value
        self._settings.save()
        self.apply()

    def apply(self) -> None:
        if self._applying:
            return
        self._applying = True
        try:
            hints = self._app.styleHints()
            if hasattr(hints, "setColorScheme"):
                forced = {
                    ThemeMode.LIGHT: Qt.ColorScheme.Light,
                    ThemeMode.DARK: Qt.ColorScheme.Dark,
                    ThemeMode.SYSTEM: Qt.ColorScheme.Unknown,  # follow the system
                }[self._mode]
                hints.setColorScheme(forced)
            scheme = self.effective_scheme()
            tokens = tokens_for(scheme)
            arrow = write_arrow_icon(tokens["text_muted"], scheme)
            self._app.setPalette(build_palette(tokens))
            self._app.setStyleSheet(build_stylesheet(tokens, arrow))
        finally:
            self._applying = False
        self.themeChanged.emit(scheme)

    def _on_system_scheme_changed(self, *_args: object) -> None:
        if self._mode is ThemeMode.SYSTEM:
            self.apply()
