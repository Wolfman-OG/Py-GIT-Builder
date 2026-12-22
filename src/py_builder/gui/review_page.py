"""Step 2: review what the analyzer found and correct it."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..analyzer import AnalysisResult, Finding
from ..config import APP_TYPES, KNOWN_VERSIONS, ProjectProfile, save_profile
from .theme import set_property


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


class FindingsView(QWidget):
    """What the analyzer found, as one colored line per finding."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)

    def set_findings(self, findings: list[Finding]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for finding in findings:
            label = QLabel(finding.message)
            label.setWordWrap(True)
            label.setProperty("level", finding.level)
            self._layout.addWidget(label)


class ReviewPage(QWidget):
    profileSaved = Signal(str)  # the path of packager.toml
    validityChanged = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kept: dict[str, list[str]] = {"targets": [], "excludes": [], "exclude_files": []}
        self._result: AnalysisResult | None = None
        self._filling = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        self.heading = QLabel("Review the detected settings")
        self.heading.setObjectName("pageTitle")
        outer.addWidget(self.heading)
        self.subheading = QLabel("")
        set_property(self.subheading, "muted", True)
        self.subheading.setWordWrap(True)
        outer.addWidget(self.subheading)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        body = QWidget()
        body.setObjectName("reviewBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 8, 0)
        body_layout.setSpacing(12)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        findings_box = QGroupBox("What was found")
        findings_layout = QVBoxLayout(findings_box)
        self.findings = FindingsView()
        findings_layout.addWidget(self.findings)
        body_layout.addWidget(findings_box)

        # Application details
        app_box = QGroupBox("Application")
        app_form = QFormLayout(app_box)
        self.name = QLineEdit()
        self.version = QLineEdit()
        self.publisher = QLineEdit()
        self.icon = QLineEdit()
        self.icon.setPlaceholderText("Optional: a .png, .svg, .ico or .icns file")
        icon_row = QWidget()
        icon_layout = QHBoxLayout(icon_row)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_layout.addWidget(self.icon, 1)
        self.icon_browse = QPushButton("Browse…")
        self.icon_browse.clicked.connect(self._browse_icon)
        icon_layout.addWidget(self.icon_browse)
        app_form.addRow("Name", self.name)
        app_form.addRow("Version", self.version)
        app_form.addRow("Publisher", self.publisher)
        app_form.addRow("Icon", icon_row)
        body_layout.addWidget(app_box)

        # Build inputs
        build_box = QGroupBox("Build inputs")
        build_form = QFormLayout(build_box)
        self.entry = QComboBox()
        self.entry.setEditable(True)
        self.python = QComboBox()
        self.python.setEditable(True)
        self.python.addItems(list(KNOWN_VERSIONS))
        self.app_type = QComboBox()
        self.app_type.addItems(list(APP_TYPES))
        self.deps = self._text_box("One package per line, written like requests>=2.31")
        self.data = self._text_box("Files or folders the app reads at run time, one per line")
        self.hidden = self._text_box("Modules loaded by name at run time, one per line")
        self.extra_pip = self._text_box("Extra packages to install before building, one per line")
        build_form.addRow("Entry point", self.entry)
        build_form.addRow("Python version", self.python)
        build_form.addRow("App type", self.app_type)
        build_form.addRow("Dependencies", self.deps)
        build_form.addRow("Data files", self.data)
        build_form.addRow("Hidden imports", self.hidden)
        build_form.addRow("Extra pip packages", self.extra_pip)
        self.split_libs = QCheckBox("Linux: ship the large Qt libraries as a separate file (smaller installer, finished by a first-run setup)")
        self.split_libs.setToolTip("The installer is small. On first run a setup window asks for the libraries file, checks it and finishes the install.")
        build_form.addRow("Installer size", self.split_libs)
        body_layout.addWidget(build_box)
        body_layout.addStretch(1)

        # Footer: validation message and actions
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.hide()
        outer.addWidget(self.message)
        footer = QHBoxLayout()
        self.reset_button = QPushButton("Reset to detected")
        self.reset_button.clicked.connect(self._reset)
        self.save_button = QPushButton("Save settings")
        self.save_button.setProperty("primary", True)
        self.save_button.clicked.connect(self._save)
        footer.addWidget(self.reset_button)
        footer.addStretch(1)
        footer.addWidget(self.save_button)
        outer.addLayout(footer)

        for line_edit in (self.name, self.version, self.publisher, self.icon):
            line_edit.textChanged.connect(self._on_edited)
        for combo in (self.entry, self.python):
            combo.currentTextChanged.connect(self._on_edited)
        self.app_type.currentTextChanged.connect(self._on_edited)
        self.split_libs.toggled.connect(self._on_edited)
        for box in (self.deps, self.data, self.hidden, self.extra_pip):
            box.textChanged.connect(self._on_edited)
        self._set_enabled(False)

    @staticmethod
    def _text_box(placeholder: str) -> QPlainTextEdit:
        box = QPlainTextEdit()
        box.setPlaceholderText(placeholder)
        box.setMinimumHeight(84)
        box.setMaximumHeight(130)
        return box

    # ---- data in and out -------------------------------------------------

    def set_result(self, result: AnalysisResult) -> None:
        self._result = result
        self.subheading.setText(f"Folder: {result.root}")
        self.findings.set_findings(result.findings)
        self.entry.clear()
        self.entry.addItems([c.path for c in result.entry_candidates])
        self._fill(result.profile)
        self._set_enabled(True)
        self._on_edited()

    def get_profile(self) -> ProjectProfile:
        return ProjectProfile(
            name=self.name.text().strip(),
            version=self.version.text().strip(),
            publisher=self.publisher.text().strip(),
            icon=self.icon.text().strip(),
            entry_point=self.entry.currentText().strip(),
            python_version=self.python.currentText().strip(),
            app_type=self.app_type.currentText(),
            dependencies=_lines(self.deps.toPlainText()),
            data_files=_lines(self.data.toPlainText()),
            hidden_imports=_lines(self.hidden.toPlainText()),
            extra_pip=_lines(self.extra_pip.toPlainText()),
            split_libs=self.split_libs.isChecked(),
            # Settings with no field on this screen are kept as loaded, so saving never drops them.
            targets=list(self._kept["targets"]),
            excludes=list(self._kept["excludes"]),
            exclude_files=list(self._kept["exclude_files"]),
        )

    def problems(self) -> list[str]:
        root = self._result.root if self._result else None
        return self.get_profile().validate(root)

    def _fill(self, profile: ProjectProfile) -> None:
        self._kept = {
            "targets": profile.targets,
            "excludes": profile.excludes,
            "exclude_files": profile.exclude_files,
        }
        self._filling = True
        try:
            self.name.setText(profile.name)
            self.version.setText(profile.version)
            self.publisher.setText(profile.publisher)
            self.icon.setText(profile.icon)
            self.entry.setCurrentText(profile.entry_point)
            self.python.setCurrentText(profile.python_version)
            index = self.app_type.findText(profile.app_type)
            self.app_type.setCurrentIndex(index if index >= 0 else 1)
            self.deps.setPlainText("\n".join(profile.dependencies))
            self.data.setPlainText("\n".join(profile.data_files))
            self.hidden.setPlainText("\n".join(profile.hidden_imports))
            self.extra_pip.setPlainText("\n".join(profile.extra_pip))
            self.split_libs.setChecked(profile.split_libs)
        finally:
            self._filling = False

    def _set_enabled(self, enabled: bool) -> None:
        for widget in (
            self.name, self.version, self.publisher, self.icon, self.icon_browse, self.entry,
            self.python, self.app_type, self.deps, self.data, self.hidden, self.extra_pip, self.split_libs,
            self.reset_button,
        ):  # fmt: skip
            widget.setEnabled(enabled)
        self.save_button.setEnabled(False)

    # ---- actions ---------------------------------------------------------

    def _on_edited(self, *_args: object) -> None:
        if self._filling or self._result is None:
            return
        problems = self.problems()
        self.save_button.setEnabled(not problems)
        if problems:
            self._show_message("\n".join(problems), "error")
        else:
            self.message.hide()
        self.validityChanged.emit(not problems)

    def _show_message(self, text: str, level: str) -> None:
        self.message.setText(text)
        set_property(self.message, "level", level)
        self.message.show()

    def _reset(self) -> None:
        if self._result is not None:
            self._fill(self._result.detected_profile)
            self._on_edited()

    def _save(self) -> None:
        if self._result is None or self.problems():
            return
        try:
            path = save_profile(self._result.root, self.get_profile())
        except OSError as error:
            self._show_message(f"Could not save the settings: {error}", "error")
            return
        self._show_message(f"Saved to {path}", "info")
        self.profileSaved.emit(str(path))

    def _browse_icon(self) -> None:
        if self._result is None:
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Choose an icon",
            str(self._result.root),
            "Icons (*.png *.svg *.ico *.icns)",
        )
        if not chosen:
            return
        path = Path(chosen)
        try:
            self.icon.setText(path.relative_to(self._result.root).as_posix())
        except ValueError:
            self._show_message("Choose an icon inside the project folder.", "error")
