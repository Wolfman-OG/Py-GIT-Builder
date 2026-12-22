"""Step 5: build (on this computer or on GitHub) and watch the log."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import ProjectProfile, save_profile
from ..jobs import CI_STAGES, STAGES, STAGES_WITH_INSTALLER, BuildResult, CIBuild, LocalBuild
from .theme import set_property

OS_NAMES = {"linux": "Linux", "win32": "Windows", "darwin": "macOS"}
MAX_LOG_LINES = 5000


class _Signals(QObject):
    log = Signal(str)
    stage = Signal(str, str)
    done = Signal(object)


class _BuildTask(QRunnable):
    """Runs a build off the UI thread. Progress comes back through signals."""

    def __init__(self, build, signals: _Signals) -> None:
        super().__init__()
        self.setAutoDelete(False)  # the page keeps the task, and its signals, alive
        self.build = build
        self.signals = signals

    def run(self) -> None:
        try:
            result = self.build.run()
        except Exception as error:  # never let a worker thread die silently
            result = BuildResult(False, f"Build failed unexpectedly: {error}")
        self.signals.done.emit(result)


class BuildPage(QWidget):
    runningChanged = Signal(bool)
    buildFinished = Signal(object)  # the BuildResult

    def __init__(
        self,
        build_factory: Callable | None = None,
        ci_factory: Callable | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._factory = build_factory or LocalBuild
        self._ci_factory = ci_factory or CIBuild
        # The window supplies these: (mode, targets) from the Targets page, and the GitHub client.
        self._get_plan: Callable[[], tuple[str, list[str]]] = lambda: ("local", [])
        self._get_client: Callable[[], object | None] = lambda: None
        self._get_signing: Callable[[], object | None] = lambda: None
        self._has_consent: Callable[[], bool] = lambda: True
        self._ask_consent: Callable[[], bool] = lambda: True
        self._root: Path | None = None
        self._get_profile: Callable[[], ProjectProfile] | None = None
        self._build = None
        self._task: _BuildTask | None = None
        self._signals: _Signals | None = None
        self._output_dir: Path | None = None
        self._running = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.heading = QLabel("Build on this computer")
        self.heading.setObjectName("pageTitle")
        layout.addWidget(self.heading)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        set_property(self.note, "muted", True)
        layout.addWidget(self.note)

        summary_box = QGroupBox("What will be built")
        summary_layout = QVBoxLayout(summary_box)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        summary_layout.addWidget(self.summary)
        self.check_box = QCheckBox("Launch the app briefly afterwards to check that it starts")
        self.check_box.setChecked(True)
        summary_layout.addWidget(self.check_box)
        self.installer_box = QCheckBox("Also make an installer for this system")
        self.installer_box.setChecked(False)
        self.installer_box.toggled.connect(lambda _on: self.refresh())
        summary_layout.addWidget(self.installer_box)
        layout.addWidget(summary_box)

        self._stage_row = QHBoxLayout()
        self._stage_row.setSpacing(8)
        self._pills: dict[str, QLabel] = {}
        self._stage_names: tuple[str, ...] = ()
        self._set_stages(STAGES)
        layout.addLayout(self._stage_row)

        actions = QHBoxLayout()
        self.build_button = QPushButton("Build")
        self.build_button.setProperty("primary", True)
        self.build_button.clicked.connect(self.start)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.setEnabled(False)
        self.open_button = QPushButton("Open output folder")
        self.open_button.clicked.connect(self._open_output)
        self.open_button.setEnabled(False)
        actions.addWidget(self.build_button)
        actions.addWidget(self.cancel_button)
        actions.addStretch(1)
        actions.addWidget(self.open_button)
        layout.addLayout(actions)

        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        self.banner.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.banner.hide()
        layout.addWidget(self.banner)

        self.console = QPlainTextEdit()
        self.console.setObjectName("logConsole")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(MAX_LOG_LINES)
        self.console.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.console.setPlaceholderText("The build log appears here.")
        self.console.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.console, 1)

    def _set_stages(self, names: tuple[str, ...]) -> None:
        if names == self._stage_names:
            return
        while self._stage_row.count():
            item = self._stage_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._pills = {}
        for name in names:
            pill = QLabel(name)
            set_property(pill, "stage", "pending")
            self._pills[name] = pill
            self._stage_row.addWidget(pill)
        self._stage_row.addStretch(1)
        self._stage_names = names

    def set_sources(
        self,
        get_plan: Callable[[], tuple[str, list[str]]],
        get_client: Callable[[], object | None],
    ) -> None:
        """Where the page learns the chosen mode and targets, and gets the GitHub client."""
        self._get_plan = get_plan
        self._get_client = get_client

    def set_signing(self, get_signing, has_consent, ask_consent) -> None:
        """Where the page gets the signing plan, and how it checks and asks for upload consent."""
        self._get_signing = get_signing
        self._has_consent = has_consent
        self._ask_consent = ask_consent

    # ---- project ---------------------------------------------------------

    def set_project(self, root: Path, get_profile: Callable[[], ProjectProfile]) -> None:
        """Use a new project. The profile is read from the Review screen when needed."""
        if self._running:
            return
        self._root = Path(root)
        self._get_profile = get_profile
        self._output_dir = None
        self.open_button.setEnabled(False)
        self.banner.hide()
        self.console.clear()
        self._reset_pills()
        self.refresh()

    def refresh(self) -> None:
        """Show the current settings. Called each time the page is opened."""
        if self._get_profile is None or self._root is None:
            self.summary.setText("Choose a project first.")
            self.build_button.setEnabled(False)
            return
        profile = self._get_profile()
        mode, targets = self._get_plan()
        if not self._running:
            local_stages = STAGES_WITH_INSTALLER if self.installer_box.isChecked() else STAGES
            self._set_stages(CI_STAGES if mode == "github" else local_stages)
            self.installer_box.setVisible(mode != "github")
            self.heading.setText("Build on GitHub" if mode == "github" else "Build on this computer")
        if mode == "github":
            names = ", ".join(targets) or "no systems chosen"
            self.note.setText(
                "Your project is uploaded to a private repository in your GitHub account, built there, "
                "and the results are downloaded here: an installer for each system plus a zipped app folder."
            )
            where = f"Builds for <b>{names}</b> on GitHub. Results are saved to <b>{self._root / 'dist' / 'github'}</b>"
        else:
            system = OS_NAMES.get(sys.platform, sys.platform)
            self.note.setText(f"This makes a {system} app folder from your project on this computer.")
            where = f"The app folder is written to <b>{self._root / 'dist'}</b>"
        self.summary.setText(
            f"<b>{profile.name or '(no name)'}</b> {profile.version}<br>"
            f"Starts from <b>{profile.entry_point or '(not set)'}</b> · {profile.app_type} app · "
            f"{len(profile.dependencies)} dependencies · Python {profile.python_version}<br>"
            f"{where}"
        )
        self.build_button.setEnabled(not self._running)

    @property
    def running(self) -> bool:
        return self._running

    # ---- building --------------------------------------------------------

    def start(self) -> None:
        if self._running or self._root is None or self._get_profile is None:
            return
        profile = self._get_profile()
        mode, targets = self._get_plan()
        if mode == "github":
            profile.targets = list(targets)
        problems = profile.validate(self._root)
        if problems:
            self._show_banner("Fix these on the Review screen first:\n" + "\n".join(problems), "error")
            return
        try:
            saved = save_profile(self._root, profile)
        except OSError as error:
            self._show_banner(f"Could not save the settings to the project folder: {error}", "error")
            return
        self.console.clear()
        self.banner.hide()
        self._reset_pills()
        self._output_dir = None
        self.open_button.setEnabled(False)

        signals = _Signals()
        signals.log.connect(self.console.appendPlainText)
        signals.stage.connect(self._on_stage)
        signals.done.connect(self._on_done)
        self._signals = signals
        if mode == "github":
            client = self._get_client()
            if client is None or not getattr(client, "token", None):
                self._show_banner("Sign in to GitHub first, using the button at the top of the window.", "error")
                return
            plan = self._get_signing()
            if plan is not None and plan.problems:
                self._show_banner("Fix these on the Signing screen first:\n" + "\n".join(plan.problems), "error")
                return
            if not self._has_consent() and not self._ask_consent():
                self._show_banner("Nothing was uploaded. Building for other systems needs the upload.", "error")
                return
            self._build = self._ci_factory(
                self._root, profile, client, on_log=signals.log.emit, on_stage=signals.stage.emit,
                targets=targets, smoke_test=self.check_box.isChecked(), signing=plan,
            )
        else:
            self._build = self._factory(
                self._root,
                profile,
                on_log=signals.log.emit,
                on_stage=signals.stage.emit,
                smoke_test=self.check_box.isChecked(),
                make_installer=self.installer_box.isChecked(),
            )
        self.console.appendPlainText(f"Settings saved to {saved}")
        self._set_running(True)
        self._task = _BuildTask(self._build, signals)
        QThreadPool.globalInstance().start(self._task)

    def cancel(self) -> None:
        if self._running and self._build is not None:
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText("Cancelling…")
            self._build.cancel()

    def stop_for_close(self) -> None:
        """Called when the window closes: stop any build and wait a moment for it."""
        if self._running and self._build is not None:
            self._build.cancel()
            QThreadPool.globalInstance().waitForDone(5000)

    def _on_stage(self, name: str, state: str) -> None:
        pill = self._pills.get(name)
        if pill is not None:
            set_property(pill, "stage", state)

    def _on_done(self, result: BuildResult) -> None:
        self._set_running(False)
        if result.ok:
            self._output_dir = result.output_dir
            self._show_banner(f"{result.message}\nThe app folder is {result.output_dir}", "info")
            self.open_button.setEnabled(result.output_dir is not None)
        elif result.cancelled:
            self._show_banner(result.message, "warning")
        else:
            where = f"\nThe full log is saved at {result.log_path}" if result.log_path else ""
            self._show_banner(result.message + where, "error")
        self.buildFinished.emit(result)

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.build_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        self.cancel_button.setText("Cancel")
        self.check_box.setEnabled(not running)
        self.installer_box.setEnabled(not running)
        self.runningChanged.emit(running)

    def _reset_pills(self) -> None:
        for pill in self._pills.values():
            set_property(pill, "stage", "pending")

    def _show_banner(self, text: str, level: str) -> None:
        self.banner.setText(text)
        set_property(self.banner, "level", level)
        self.banner.show()

    def _open_output(self) -> None:
        if self._output_dir is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._output_dir)))
