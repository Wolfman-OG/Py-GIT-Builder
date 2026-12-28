import os
import tomllib

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QThreadPool  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from py_builder.gui.main_window import MainWindow  # noqa: E402
from py_builder.gui.theme import DARK_TOKENS, LIGHT_TOKENS, ThemeManager, ThemeMode  # noqa: E402
from py_builder.storage import Settings  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app):
    settings = Settings()
    theme = ThemeManager(app, settings)
    win = MainWindow(settings, theme)
    win.show()
    yield win
    win.close()


def analyze(app, window, folder):
    window.open_folder(folder)
    QThreadPool.globalInstance().waitForDone()
    app.processEvents()


def window_color(app):
    return app.palette().window().color().name()


def test_theme_modes_change_the_whole_palette(app, window):
    theme = window._theme
    theme.set_mode(ThemeMode.DARK)
    assert theme.effective_scheme() == "dark"
    assert window_color(app) == QColor(DARK_TOKENS["bg"]).name()
    assert DARK_TOKENS["bg"] in app.styleSheet() or DARK_TOKENS["accent"] in app.styleSheet()
    theme.set_mode(ThemeMode.LIGHT)
    assert theme.effective_scheme() == "light"
    assert window_color(app) == QColor(LIGHT_TOKENS["bg"]).name()
    assert LIGHT_TOKENS["accent"] in app.styleSheet()
    theme.set_mode(ThemeMode.SYSTEM)
    assert theme.effective_scheme() in {"light", "dark"}


def test_theme_choice_is_saved_and_restored(app):
    settings = Settings()
    ThemeManager(app, settings).set_mode(ThemeMode.DARK)
    assert Settings.load().theme == "dark"
    assert ThemeManager(app, Settings.load()).mode is ThemeMode.DARK


def test_theme_combo_switches_theme(app, window):
    # Start from dark so the light step cannot pass just because the system is light.
    window.theme_box.setCurrentIndex(window.theme_box.findData("dark"))
    assert window_color(app) == QColor(DARK_TOKENS["bg"]).name()
    window.theme_box.setCurrentIndex(window.theme_box.findData("light"))
    assert window_color(app) == QColor(LIGHT_TOKENS["bg"]).name()
    window.theme_box.setCurrentIndex(window.theme_box.findData("dark"))
    assert window_color(app) == QColor(DARK_TOKENS["bg"]).name()
    assert Settings.load().theme == "dark"


def test_next_is_disabled_until_a_folder_is_analyzed(window):
    assert window.stack.currentIndex() == 0
    assert not window.next_button.isEnabled()
    assert not window.back_button.isEnabled()


def test_analyzing_a_folder_fills_the_review_page(app, window, sample):
    analyze(app, window, sample("pyside_app"))
    review = window.review_page
    assert window.stack.currentIndex() == 1
    assert review.name.text() == "pyside-notes"
    assert review.version.text() == "2.1.0"
    assert review.entry.currentText() == "src/notes/__main__.py"
    assert review.app_type.currentText() == "gui"
    assert review.deps.toPlainText().splitlines() == ["PySide6>=6.6", "markdown"]
    assert review.problems() == []
    assert review.save_button.isEnabled()
    assert window.project_page.recent.count() == 1


def test_edits_are_validated_and_block_saving(app, window, sample):
    analyze(app, window, sample("console_app"))
    review = window.review_page
    review.python.setCurrentText("3.10")
    assert not review.save_button.isEnabled()
    assert "3.10" in review.message.text()
    review.python.setCurrentText("3.15")  # a future version is accepted
    assert review.save_button.isEnabled()
    review.name.setText("")
    assert not review.save_button.isEnabled()
    review.name.setText("Console")
    assert review.save_button.isEnabled()


def test_save_writes_packager_toml_and_reset_restores_detection(app, window, sample):
    folder = sample("console_app")
    analyze(app, window, folder)
    review = window.review_page
    review.name.setText("My Tool")
    review.hidden.setPlainText("plugins.a\n\n  plugins.b  \n")
    review._save()
    saved = tomllib.loads((folder / "packager.toml").read_text(encoding="utf-8"))["profile"]
    assert saved["name"] == "My Tool"
    assert saved["hidden_imports"] == ["plugins.a", "plugins.b"]
    review.name.setText("changed again")
    review._reset()
    assert review.name.text() == "console_app"  # detected value, not the saved one
    analyze(app, window, folder)  # analyzing again loads the saved settings
    assert review.name.text() == "My Tool"
    assert "saved settings" in review.findings._layout.itemAt(0).widget().text()


def test_a_folder_that_fails_to_analyze_shows_an_error(app, window, tmp_path):
    missing = tmp_path / "gone"
    window.open_folder(missing)
    assert "no longer exists" in window.project_page.status.text()
    assert window.stack.currentIndex() == 0


def test_empty_project_shows_error_finding_and_blocks_saving(app, window, sample):
    analyze(app, window, sample("empty_project"))
    review = window.review_page
    first = review.findings._layout.itemAt(0).widget()
    assert first.property("level") == "error"
    assert not review.save_button.isEnabled()


def test_back_returns_to_the_project_step(app, window, sample):
    analyze(app, window, sample("tkinter_app"))
    assert window.stack.currentIndex() == 1
    window.back_button.click()
    assert window.stack.currentIndex() == 0
    assert window.next_button.isEnabled()  # a result exists, so forward is allowed
    window.next_button.click()
    assert window.stack.currentIndex() == 1
    assert window.next_button.isEnabled()  # the Targets step follows Review
    window.next_button.click()
    assert window.stack.currentIndex() == 2
    window.next_button.click()
    assert window.stack.currentIndex() == 3  # Signing, optional
    assert window.next_button.isEnabled()
    window.next_button.click()
    assert window.stack.currentIndex() == 4  # Build
    assert not window.next_button.isEnabled()  # nothing comes after Build yet
    window.back_button.click()
    window.back_button.click()
    window.back_button.click()
    assert window.stack.currentIndex() == 1


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_screenshots_render_in_both_themes(app, window, sample, tmp_path, scheme):
    window._theme.set_mode(ThemeMode(scheme))
    out = os.environ.get("PY_BUILDER_SHOTS", str(tmp_path))
    os.makedirs(out, exist_ok=True)
    window.go_to(0)
    app.processEvents()
    first = window.grab()
    assert not first.isNull()
    first.save(os.path.join(out, f"project-{scheme}.png"))
    analyze(app, window, sample("dynamic_imports"))
    app.processEvents()
    second = window.grab()
    assert not second.isNull()
    second.save(os.path.join(out, f"review-{scheme}.png"))


# ---- Build page, using a fake runner so no real build happens ------------------

import threading  # noqa: E402
import time  # noqa: E402

from py_builder.jobs import BuildResult  # noqa: E402


class FakeBuild:
    """Stands in for LocalBuild: emits stages and log lines, then returns a result."""

    mode = "ok"
    release = None

    def __init__(self, root, profile, on_log, on_stage, smoke_test=True, **_):
        self.root, self.on_log, self.on_stage = root, on_log, on_stage
        self.smoke_test = smoke_test
        self._cancelled = threading.Event()

    def cancel(self):
        self._cancelled.set()

    def run(self):
        self.on_stage("Prepare", "running")
        self.on_log("hello from the fake build")
        self.on_stage("Prepare", "done")
        if FakeBuild.mode == "wait":
            while not self._cancelled.is_set():
                time.sleep(0.01)
            return BuildResult(False, "Build cancelled.", cancelled=True)
        if FakeBuild.mode == "fail":
            self.on_stage("Install", "failed")
            return BuildResult(False, "Install failed.")
        out = self.root / "dist" / "app"
        return BuildResult(True, "Build finished.", output_dir=out)


@pytest.fixture
def build_window(app):
    FakeBuild.mode = "ok"
    settings = Settings()
    win = MainWindow(settings, ThemeManager(app, settings), build_factory=FakeBuild)
    win.show()
    yield win
    win.close()


def wait_build(app, page):
    QThreadPool.globalInstance().waitForDone()
    app.processEvents()
    assert not page.running


def open_build(app, win, sample):
    analyze(app, win, sample("tkinter_app"))
    win.next_button.click()  # Review -> Targets
    win.targets_page.local_radio.setChecked(True)
    win.next_button.click()  # Targets -> Signing
    win.next_button.click()  # Signing -> Build
    return win.build_page


def test_build_success_shows_log_stages_and_banner(app, build_window, sample):
    page = open_build(app, build_window, sample)
    assert page.build_button.isEnabled()
    page.start()
    wait_build(app, page)
    assert "hello from the fake build" in page.console.toPlainText()
    assert page._pills["Prepare"].property("stage") == "done"
    assert page.banner.property("level") == "info"
    assert page.open_button.isEnabled()
    assert (page._root / "packager.toml").exists()  # settings are saved before building


def test_build_failure_shows_error_banner(app, build_window, sample):
    FakeBuild.mode = "fail"
    page = open_build(app, build_window, sample)
    page.start()
    wait_build(app, page)
    assert page.banner.property("level") == "error"
    assert page._pills["Install"].property("stage") == "failed"
    assert not page.open_button.isEnabled()


def test_cancel_stops_the_build_and_back_is_locked_meanwhile(app, build_window, sample):
    FakeBuild.mode = "wait"
    page = open_build(app, build_window, sample)
    page.start()
    app.processEvents()
    assert page.running
    assert not build_window.back_button.isEnabled()
    assert page.cancel_button.isEnabled()
    page.cancel()
    wait_build(app, page)
    assert page.banner.property("level") == "warning"
    assert build_window.back_button.isEnabled()


def test_invalid_profile_blocks_the_build(app, build_window, sample):
    page = open_build(app, build_window, sample)
    profile_type = type(page._get_profile())
    page._get_profile = lambda: profile_type(name="")  # an empty, invalid profile
    page.start()
    assert not page.running
    assert page.banner.property("level") == "error"


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_build_page_screenshots(app, build_window, sample, tmp_path, scheme):
    build_window._theme.set_mode(ThemeMode(scheme))
    page = open_build(app, build_window, sample)
    page.start()
    wait_build(app, page)
    out = os.environ.get("PY_BUILDER_SHOTS", str(tmp_path))
    os.makedirs(out, exist_ok=True)
    shot = build_window.grab()
    assert not shot.isNull()
    shot.save(os.path.join(out, f"build-{scheme}.png"))


# ---- Targets page, GitHub sign-in and building on GitHub --------------------

from fake_github import FakeGitHub  # noqa: E402

from py_builder.github import GitHubSession  # noqa: E402
from py_builder.signing import PasswordStore  # noqa: E402


class MemoryTokens:
    persistent = True

    def __init__(self):
        self.value = None

    def load(self):
        return self.value

    def save(self, token):
        self.value = token
        return True

    def clear(self):
        self.value = None


class MemoryKeyring:
    def __init__(self):
        self.data = {}

    def get_password(self, service, key):
        return self.data.get((service, key))

    def set_password(self, service, key, value):
        self.data[(service, key)] = value

    def delete_password(self, service, key):
        self.data.pop((service, key), None)


@pytest.fixture
def gh_window(app):
    settings = Settings()
    settings.github_client_id = "cid"
    fake = FakeGitHub()
    fake.polls_until_done = 1
    for repo in ("actions/checkout", "actions/setup-python", "actions/upload-artifact"):
        fake.repos[repo] = {"full_name": repo}
    orig = fake._repo_api

    def with_tags(full, method, rest, query, p):
        if full.startswith("actions/") and rest.startswith("git/ref/tags/"):
            return fake.ok({"object": {"sha": "d" * 40, "type": "commit"}})
        return orig(full, method, rest, query, p)

    fake._repo_api = with_tags
    session = GitHubSession(settings, MemoryTokens(), fake)
    win = MainWindow(settings, ThemeManager(app, settings), github=session,
                     ci_factory=lambda *a, **k: _fast_ci(*a, **k),
                     passwords=PasswordStore(MemoryKeyring()), ask_consent=lambda: win.asked.append(1) or win.agree)
    win.asked, win.agree = [], True
    win.show()
    win.fake = fake
    yield win
    win.close()


def _fast_ci(root, profile, client, **kw):
    from py_builder.jobs import CIBuild

    return CIBuild(root, profile, client, poll_seconds=0, sleep=lambda _s: None, **kw)


def test_targets_page_defaults_and_validation(app, gh_window, sample):
    analyze(app, gh_window, sample("tkinter_app"))
    gh_window.next_button.click()
    page = gh_window.targets_page
    assert page.mode() == "github" and len(page.targets()) == 4
    assert "ten times" in page.estimate.text() or "billable" in page.estimate.text()
    page.set_targets([])
    app.processEvents()
    assert not gh_window.next_button.isEnabled() and "at least one" in gh_window.hint.text()
    page.boxes["linux-x64"].setChecked(True)
    assert gh_window.next_button.isEnabled()
    page.local_radio.setChecked(True)
    assert page.mode() == "local" and not page.boxes["linux-x64"].isEnabled()


def test_signed_out_user_is_told_to_sign_in_before_a_github_build(app, gh_window, sample):
    analyze(app, gh_window, sample("tkinter_app"))
    gh_window.next_button.click()
    gh_window.next_button.click()
    page = gh_window.build_page
    assert page.heading.text() == "Build on GitHub"
    assert list(page._pills) == ["Prepare", "Upload", "Build", "Download"]
    page.start()
    assert not page.running and "Sign in to GitHub" in page.banner.text()


def test_sign_in_dialog_stores_the_token_and_updates_the_window(app, gh_window):
    from py_builder.gui.github_dialog import GitHubSignInDialog

    assert gh_window.github_button.text() == "Sign in to GitHub"
    dialog = GitHubSignInDialog(gh_window._github, gh_window, open_browser=False)
    dialog.signedIn.connect(lambda _l: gh_window._refresh_github())
    dialog.show()
    dialog.start()
    for _ in range(200):
        app.processEvents()
        QThreadPool.globalInstance().waitForDone(50)
        if not dialog.isVisible():
            break
    assert not dialog.isVisible()
    assert gh_window._github.signed_in and gh_window.github_label.text() == "GitHub: octo"
    assert gh_window.github_button.text() == "Sign out"
    assert gh_window._github.tokens.value == "tok123"  # in the keychain stand-in, not settings.json
    assert "tok123" not in open(Settings.path()).read()
    gh_window.github_button.click()
    assert not gh_window._github.signed_in and gh_window._github.tokens.value is None


def test_sign_in_failure_is_shown_in_the_dialog(app, gh_window):
    from py_builder.gui.github_dialog import GitHubSignInDialog

    gh_window.fake.device_replies = [{"error": "access_denied"}]
    dialog = GitHubSignInDialog(gh_window._github, gh_window, open_browser=False)
    dialog.show()
    dialog.start()
    for _ in range(200):
        app.processEvents()
        QThreadPool.globalInstance().waitForDone(50)
        if "declined" in dialog.status.text():
            break
    assert "declined" in dialog.status.text() and dialog.start_button.isEnabled()
    dialog.reject()


def test_full_github_build_from_the_window(app, gh_window, sample, tmp_path):
    session = gh_window._github
    session.sign_in("tok123", "octo")
    gh_window._refresh_github()
    analyze(app, gh_window, sample("tkinter_app"))
    gh_window.next_button.click()
    gh_window.targets_page.set_targets(["linux-x64", "windows-x64"])
    gh_window.next_button.click()
    gh_window.next_button.click()  # skip Signing
    page = gh_window.build_page
    page.start()
    for _ in range(400):
        QThreadPool.globalInstance().waitForDone(50)
        app.processEvents()
        if not page.running:
            break
    assert page.banner.property("level") == "info", page.banner.text()
    assert "Built 2 target(s)" in page.banner.text()
    assert page._pills["Download"].property("stage") == "done"
    assert page.open_button.isEnabled()
    from py_builder.config import load_profile

    assert load_profile(page._root).targets == ["windows-x64", "linux-x64"]  # choice is saved with the project


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_targets_and_sign_in_screenshots(app, gh_window, sample, tmp_path, scheme):
    from py_builder.gui.github_dialog import GitHubSignInDialog

    gh_window._theme.set_mode(ThemeMode(scheme))
    out = os.environ.get("PY_BUILDER_SHOTS", str(tmp_path))
    os.makedirs(out, exist_ok=True)
    analyze(app, gh_window, sample("tkinter_app"))
    gh_window.next_button.click()
    app.processEvents()
    gh_window.grab().save(os.path.join(out, f"targets-{scheme}.png"))
    dialog = GitHubSignInDialog(gh_window._github, gh_window, open_browser=False)
    dialog.show()
    dialog.start()
    for _ in range(100):
        app.processEvents()
        QThreadPool.globalInstance().waitForDone(20)
        if dialog.code_label.isVisible():
            break
    app.processEvents()
    dialog.grab().save(os.path.join(out, f"signin-{scheme}.png"))
    dialog.reject()


def test_installer_checkbox_adds_a_stage_and_is_passed_to_the_build(app, build_window, sample):
    page = open_build(app, build_window, sample)
    assert list(page._pills) == ["Prepare", "Environment", "Install", "Package", "Check"]
    assert not page.installer_box.isChecked()
    page.installer_box.setChecked(True)
    assert list(page._pills)[-1] == "Installer"
    seen = {}
    page._factory = lambda root, profile, **kw: seen.update(kw) or FakeBuild(root, profile, **kw)
    page.start()
    wait_build(app, page)
    assert seen["make_installer"] is True


def _run_build(app, window):
    page = window.build_page
    page.start()
    for _ in range(400):
        QThreadPool.globalInstance().waitForDone(50)
        app.processEvents()
        if not page.running:
            break
    return page


def _github_ready(app, win, sample):
    win._github.sign_in("tok123", "octo")
    win._refresh_github()
    analyze(app, win, sample("tkinter_app"))
    win.targets_page.set_targets(["linux-x64"])


def test_signing_screen_saves_choices_and_keeps_passwords_out_of_settings(app, gh_window, sample, tmp_path):
    _github_ready(app, gh_window, sample)
    page = gh_window.signing_page
    key = tmp_path / "k.asc"
    key.write_text("fake key")
    page.linux_box.setChecked(True)
    page.linux_key.edit.setText(str(key))
    page.linux_passphrase.setText("hunter2")
    assert page.linux_passphrase.echoMode().name == "Password"  # masked
    saved = repr(gh_window._settings.signing)
    assert repr(str(key))[1:-1] in saved and "hunter2" not in saved
    assert gh_window._signing_store.password("LINUX_GPG_PASSPHRASE") == "hunter2"
    # coming back to the project shows the saved choice
    page.set_store(gh_window._signing_store)
    assert page.linux_box.isChecked() and page.linux_passphrase.text() == "hunter2"


def test_signing_secrets_are_uploaded_encrypted_before_the_build(app, gh_window, sample, tmp_path):
    _github_ready(app, gh_window, sample)
    key = tmp_path / "k.asc"
    key.write_text("fake key")
    page = gh_window.signing_page
    page.linux_box.setChecked(True)
    page.linux_key.edit.setText(str(key))
    page.linux_passphrase.setText("hunter2")
    gh_window.go_to(4)
    build = _run_build(app, gh_window)
    assert build.banner.property("level") == "info", build.banner.text()
    assert gh_window.fake.secret_value("LINUX_GPG_PASSPHRASE") == "hunter2"
    assert set(gh_window.fake.secrets) == {"LINUX_GPG_KEY_B64", "LINUX_GPG_PASSPHRASE"}
    assert "hunter2" not in build.console.toPlainText()


def test_unticking_signing_removes_old_secrets(app, gh_window, sample):
    _github_ready(app, gh_window, sample)
    gh_window.fake.secrets["WIN_CERT_PASSWORD"] = b"old"
    gh_window.go_to(4)
    build = _run_build(app, gh_window)
    assert build.banner.property("level") == "info", build.banner.text()
    assert "WIN_CERT_PASSWORD" not in gh_window.fake.secrets


def test_incomplete_signing_blocks_the_build_with_a_clear_message(app, gh_window, sample):
    _github_ready(app, gh_window, sample)
    gh_window.signing_page.win_box.setChecked(True)
    gh_window.go_to(4)
    gh_window.build_page.start()
    banner = gh_window.build_page.banner
    assert banner.property("level") == "error"
    assert "Windows certificate" in banner.text() and not gh_window.build_page.running
    assert not gh_window.fake.repos.get("octo/tkinter-app")  # nothing was uploaded


def test_upload_consent_is_asked_once_and_remembered(app, gh_window, sample):
    _github_ready(app, gh_window, sample)
    gh_window.go_to(4)
    assert _run_build(app, gh_window).banner.property("level") == "info"
    assert gh_window.asked == [1] and gh_window._settings.upload_consent
    _run_build(app, gh_window)
    assert gh_window.asked == [1]  # not asked again


def test_declining_consent_uploads_nothing(app, gh_window, sample):
    _github_ready(app, gh_window, sample)
    gh_window.agree = False
    gh_window.go_to(4)
    page = gh_window.build_page
    page.start()
    assert page.banner.property("level") == "error" and "Nothing was uploaded" in page.banner.text()
    assert not gh_window._settings.upload_consent and not page.running


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_signing_screenshot(app, gh_window, sample, tmp_path, scheme):
    gh_window._theme.set_mode(ThemeMode(scheme))
    _github_ready(app, gh_window, sample)
    gh_window.go_to(3)
    gh_window.signing_page.mac_box.setChecked(True)
    gh_window.signing_page.mac_notarize.setChecked(True)
    app.processEvents()
    out = os.environ.get("PY_BUILDER_SHOTS", str(tmp_path))
    os.makedirs(out, exist_ok=True)
    assert gh_window.grab().save(os.path.join(out, f"signing-{scheme}.png"))


# ---- help ----------------------------------------------------------------------

def test_help_button_opens_the_guide_with_screenshots(app, window):
    import re

    from py_builder.gui.help_dialog import GUIDE, HELP_DIR, HelpDialog

    assert window.help_button.text() == "Help"
    dialog = HelpDialog(window)
    text = dialog.browser.toPlainText()
    assert "five steps" in text and "Building on GitHub" in text
    images = re.findall(r"\]\((images/[^)]+)\)", GUIDE.read_text(encoding="utf-8"))
    assert len(images) >= 6
    for name in images:
        assert (HELP_DIR / name).is_file(), name
    assert (HELP_DIR / "images" / images[0].split("/")[1]).stat().st_size > 2000  # a real picture


def test_in_app_guide_matches_the_repository_guide():
    from pathlib import Path

    from py_builder.gui.help_dialog import GUIDE, HELP_DIR, in_app_version

    root = Path(__file__).resolve().parent.parent
    repo = (root / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    inside = GUIDE.read_text(encoding="utf-8")
    assert inside == in_app_version(repo), "run python scripts/make_help.py"
    assert "](BUILD_" not in inside and "](../" not in inside  # no links that go nowhere in the app
    for png in (root / "docs" / "images").glob("*.png"):
        assert (HELP_DIR / "images" / png.name).read_bytes() == png.read_bytes()
