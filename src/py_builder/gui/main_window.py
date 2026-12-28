"""The main window: a five-step wizard.

Project, Review, Targets, Signing (optional) and Build.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..analyzer import AnalysisResult, analyze_project
from ..github import GitHubSession
from ..signing import PasswordStore, SigningStore
from ..storage import Settings
from .build_page import BuildPage
from .github_dialog import GitHubSignInDialog
from .help_dialog import HelpDialog
from .project_page import ProjectPage
from .review_page import ReviewPage
from .signing_page import SigningPage
from .targets_page import TargetsPage
from .theme import ThemeManager, ThemeMode, set_property

STEPS = ("Project", "Review", "Targets", "Signing", "Build")
BUILT_STEPS = (0, 1, 2, 3, 4)  # every step works now
BUILD_STEP = 4


class _TaskSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _AnalyzeTask(QRunnable):
    """Runs the analyzer off the UI thread so the window stays responsive."""

    def __init__(self, folder: str) -> None:
        super().__init__()
        self.setAutoDelete(False)  # the window keeps the task, and its signals, alive
        self.folder = folder
        self.signals = _TaskSignals()

    def run(self) -> None:
        try:
            result = analyze_project(self.folder)
        except Exception as error:  # report any failure to the UI instead of crashing
            self.signals.failed.emit(f"Could not analyze this folder: {error}")
        else:
            self.signals.finished.emit(result)


class StepBar(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._labels: list[QLabel] = []
        for index, name in enumerate(STEPS):
            label = QLabel(f"{index + 1}  {name}")
            if index not in BUILT_STEPS:
                label.setToolTip("Coming in a later phase")
            self._labels.append(label)
            layout.addWidget(label)
        layout.addStretch(1)
        self.set_current(0)

    def set_current(self, current: int) -> None:
        for index, label in enumerate(self._labels):
            if index not in BUILT_STEPS:
                state = "locked"
            elif index == current:
                state = "current"
            elif index < current:
                state = "done"
            else:
                state = "todo"
            set_property(label, "step", state)


class MainWindow(QMainWindow):
    def __init__(
        self,
        settings: Settings,
        theme: ThemeManager,
        build_factory: Callable | None = None,
        github: GitHubSession | None = None,
        ci_factory: Callable | None = None,
        passwords: PasswordStore | None = None,
        ask_consent: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Py Builder")
        self.resize(960, 780)
        self._settings = settings
        self._theme = theme
        self._result: AnalysisResult | None = None
        self._task: _AnalyzeTask | None = None
        self._step = 0
        self._github = github or GitHubSession(settings)
        self._passwords = passwords or PasswordStore()
        self._ask = ask_consent or self._ask_consent
        self._signing_store: SigningStore | None = None

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        # Top bar: title, GitHub status (a later phase), theme switch
        top = QHBoxLayout()
        title = QLabel("Py Builder")
        title.setObjectName("appTitle")
        top.addWidget(title)
        top.addStretch(1)
        self.github_label = QLabel("")
        set_property(self.github_label, "muted", True)
        top.addWidget(self.github_label)
        self.github_button = QPushButton("")
        self.github_button.clicked.connect(self._on_github_clicked)
        top.addWidget(self.github_button)
        self.help_button = QPushButton("Help")
        self.help_button.setShortcut("F1")
        self.help_button.clicked.connect(self.show_help)
        top.addWidget(self.help_button)
        theme_label = QLabel("Theme")
        set_property(theme_label, "muted", True)
        top.addWidget(theme_label)
        self.theme_box = QComboBox()
        for mode in ThemeMode:
            # Store the plain string: Qt turns enum item data into a str anyway.
            self.theme_box.addItem(mode.value.capitalize(), mode.value)
        self.theme_box.setCurrentIndex(self.theme_box.findData(theme.mode.value))
        self.theme_box.currentIndexChanged.connect(self._on_theme_chosen)
        top.addWidget(self.theme_box)
        root.addLayout(top)

        self.steps = StepBar()
        root.addWidget(self.steps)

        # One page per working step, in the order of BUILT_STEPS.
        self.stack = QStackedWidget()
        self.project_page = ProjectPage(settings.recent_folders)
        self.review_page = ReviewPage()
        self.targets_page = TargetsPage()
        self.signing_page = SigningPage()
        self.build_page = BuildPage(build_factory, ci_factory)
        self.build_page.set_sources(
            lambda: (self.targets_page.mode(), self.targets_page.targets()),
            self._github.client,
        )
        self.build_page.set_signing(self._signing_plan, self._consent, self._request_consent)
        for page in (self.project_page, self.review_page, self.targets_page, self.signing_page, self.build_page):
            self.stack.addWidget(page)
        root.addWidget(self.stack, 1)

        nav = QHBoxLayout()
        self.back_button = QPushButton("Back")
        self.hint = QLabel("")
        set_property(self.hint, "muted", True)
        self.next_button = QPushButton("Next")
        self.next_button.setProperty("primary", True)
        nav.addWidget(self.back_button)
        nav.addStretch(1)
        nav.addWidget(self.hint)
        nav.addWidget(self.next_button)
        root.addLayout(nav)

        self.project_page.folderSelected.connect(self.open_folder)
        self.review_page.profileSaved.connect(self._on_saved)
        self.review_page.validityChanged.connect(lambda _valid: self._update_nav())
        self.targets_page.changed.connect(self._update_nav)
        self.signing_page.changed.connect(self.signing_page.save)
        self.build_page.runningChanged.connect(lambda _running: self._update_nav())
        self.back_button.clicked.connect(lambda: self._move(-1))
        self.next_button.clicked.connect(lambda: self._move(1))
        self._refresh_github()
        self.go_to(0)

    # ---- GitHub account ---------------------------------------------------

    def _refresh_github(self) -> None:
        if self._github.signed_in:
            self.github_label.setText(f"GitHub: {self._github.login or 'signed in'}")
            self.github_button.setText("Sign out")
        else:
            self.github_label.setText("GitHub: not signed in")
            self.github_button.setText("Sign in to GitHub")
        self.targets_page.set_account(self._github.signed_in, self._github.login)

    def _on_github_clicked(self) -> None:
        if self.build_page.running:
            return
        if self._github.signed_in:
            self._github.sign_out()
            self._refresh_github()
            return
        dialog = GitHubSignInDialog(self._github, self)
        dialog.signedIn.connect(lambda _login: self._refresh_github())
        dialog.exec()

    def show_help(self) -> None:
        HelpDialog(self).exec()

    # ---- navigation ------------------------------------------------------

    def go_to(self, step: int) -> None:
        if step not in BUILT_STEPS:
            return
        self._step = step
        self.stack.setCurrentIndex(BUILT_STEPS.index(step))
        self.steps.set_current(step)
        if step == 2:
            self._refresh_github()
        if step == BUILD_STEP:
            self.signing_page.save()
            self.build_page.refresh()
        self._update_nav()

    def _move(self, direction: int) -> None:
        position = BUILT_STEPS.index(self._step) + direction
        if 0 <= position < len(BUILT_STEPS):
            self.go_to(BUILT_STEPS[position])

    def _update_nav(self) -> None:
        position = BUILT_STEPS.index(self._step)
        self.back_button.setEnabled(position > 0 and not self.build_page.running)
        if self._step == 0:
            self.next_button.setEnabled(self._result is not None)
            self.hint.setText("")
        elif self._step == 1:
            self.next_button.setEnabled(not self.review_page.problems())
            self.hint.setText("")
        elif self._step == 2:
            problem = self.targets_page.problem()
            self.next_button.setEnabled(not problem)
            self.hint.setText(problem)
        elif self._step == 3:
            self.next_button.setEnabled(True)
            self.hint.setText("Signing is optional. Skip it to build unsigned.")
        else:
            self.next_button.setEnabled(False)
            self.hint.setText("")

    # ---- signing and consent ----------------------------------------------

    def _signing_plan(self):
        if self._signing_store is None:
            return None
        self.signing_page.save()
        return self._signing_store.plan()

    def _consent(self) -> bool:
        return self._settings.upload_consent

    def _ask_consent(self) -> bool:
        """First-run question: is it fine to send the source to the user's own private repository?"""
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(self)
        box.setWindowTitle("Send your project to GitHub?")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText("Building for other systems happens on GitHub.")
        box.setInformativeText(
            "Your project files will be uploaded to a private repository in your own GitHub account. "
            "Files such as .env, keys and certificates inside the project are not uploaded. "
            "Nothing is shared with anyone else, and nothing is uploaded until you press Build."
        )
        box.setStandardButtons(QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok)
        box.button(QMessageBox.StandardButton.Ok).setText("Upload and build")
        return box.exec() == QMessageBox.StandardButton.Ok

    def _request_consent(self) -> bool:
        agreed = bool(self._ask())
        if agreed:
            self._settings.upload_consent = True
            self._settings.save()
        return agreed

    # ---- analysis --------------------------------------------------------

    def open_folder(self, folder: str | Path) -> None:
        folder = str(folder)
        if not Path(folder).is_dir():
            self.project_page.show_status(f"That folder no longer exists: {folder}", "error")
            return
        if self.build_page.running:
            return
        self.go_to(0)
        self.project_page.set_busy(True, folder)
        task = _AnalyzeTask(folder)
        task.signals.finished.connect(self._on_analyzed)
        task.signals.failed.connect(self._on_failed)
        self._task = task  # keep the task alive until it reports back
        QThreadPool.globalInstance().start(task)

    def _on_analyzed(self, result: AnalysisResult) -> None:
        self._result = result
        self.project_page.set_busy(False)
        self._settings.add_recent(result.root)
        self.project_page.set_recent(self._settings.recent_folders)
        self.review_page.set_result(result)
        self.build_page.set_project(result.root, self.review_page.get_profile)
        self.targets_page.set_targets(self.review_page.get_profile().targets)
        self._signing_store = SigningStore(self._settings.signing, self._passwords, str(result.root))
        self.signing_page.set_store(self._signing_store)
        self.go_to(1)

    def _on_failed(self, message: str) -> None:
        self.project_page.set_busy(False)
        self.project_page.show_status(message, "error")

    def _on_saved(self, path: str) -> None:
        self.hint.setText("Settings saved.")

    # ---- theme and closing -----------------------------------------------

    def _on_theme_chosen(self, _index: int) -> None:
        try:
            mode = ThemeMode(self.theme_box.currentData())
        except ValueError:
            return
        self._theme.set_mode(mode)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt name)
        self.build_page.stop_for_close()
        super().closeEvent(event)
