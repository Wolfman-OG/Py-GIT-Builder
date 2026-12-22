"""Step 4: optional code signing for each system."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..signing import SigningChoices, SigningStore
from .theme import set_property

UNSIGNED_NOTES = {
    "windows": "Unsigned: Windows SmartScreen warns \u201cWindows protected your PC\u201d. Users click More info, then Run anyway.",
    "macos": "Not signed with a certificate: the app is signed ad hoc, and macOS asks users to right-click it and choose Open.",
    "linux": "Unsigned: installs normally. A signature only lets people check where the file came from.",
}


class _FileRow(QWidget):
    changed = Signal()

    def __init__(self, placeholder: str, filter_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._filter = filter_text
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.textChanged.connect(lambda _t: self.changed.emit())
        browse = QPushButton("Choose\u2026")
        browse.clicked.connect(self._browse)
        row.addWidget(self.edit, 1)
        row.addWidget(browse)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a file", self.edit.text(), self._filter)
        if path:
            self.edit.setText(path)

    def text(self) -> str:
        return self.edit.text().strip()


def _password() -> QLineEdit:
    edit = QLineEdit()
    edit.setEchoMode(QLineEdit.EchoMode.Password)  # masked while typing
    return edit


class SigningPage(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store: SigningStore | None = None
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        heading = QLabel("Code signing (optional)")
        heading.setObjectName("pageTitle")
        outer.addWidget(heading)
        note = QLabel(
            "Signing tells people who made the app. It is optional: builds work without it, and each "
            "system just shows the warning described below. Your certificates and passwords stay yours: "
            "passwords are kept in this computer's keychain, and they are encrypted before they are sent to "
            "your private GitHub repository, where only the signing step of the build can read them."
        )
        note.setWordWrap(True)
        set_property(note, "muted", True)
        outer.addWidget(note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # Windows
        self.win_box = self._group("Sign the Windows installer", "windows", layout)
        form = self.win_box.layout()
        self.win_cert = _FileRow("Code-signing certificate (.pfx)", "Certificates (*.pfx *.p12)")
        self.win_password = _password()
        self.win_timestamp = QLineEdit()
        self.win_timestamp.setPlaceholderText("Timestamp server (leave empty for the default)")
        form.addRow("Certificate", self.win_cert)
        form.addRow("Password", self.win_password)
        form.addRow("Timestamp", self.win_timestamp)
        form.addRow(self._help(
            "Use a .pfx certificate from a certificate authority. Cloud signing services are not supported yet."
        ))

        # macOS
        self.mac_box = self._group("Sign the macOS app", "macos", layout)
        form = self.mac_box.layout()
        self.mac_cert = _FileRow("Developer ID certificate (.p12)", "Certificates (*.p12 *.pfx)")
        self.mac_password = _password()
        self.mac_identity = QLineEdit()
        self.mac_identity.setPlaceholderText("Developer ID Application: Your Name (TEAMID)")
        self.mac_notarize = QCheckBox("Also notarize with Apple (removes the Gatekeeper warning)")
        self.mac_apple_id = QLineEdit()
        self.mac_apple_id.setPlaceholderText("Apple ID email")
        self.mac_team_id = QLineEdit()
        self.mac_team_id.setPlaceholderText("Team ID")
        self.mac_notary_password = _password()
        self.mac_notary_password.setPlaceholderText("App-specific password")
        form.addRow("Certificate", self.mac_cert)
        form.addRow("Password", self.mac_password)
        form.addRow("Identity", self.mac_identity)
        form.addRow(self.mac_notarize)
        form.addRow("Apple ID", self.mac_apple_id)
        form.addRow("Team ID", self.mac_team_id)
        form.addRow("App password", self.mac_notary_password)
        form.addRow(self._help("Needs an Apple Developer Program membership and a Developer ID Application certificate."))

        # Linux
        self.linux_box = self._group("Sign the Linux package (GPG)", "linux", layout)
        form = self.linux_box.layout()
        self.linux_key = _FileRow("Private key (.asc)", "Keys (*.asc *.gpg *.key)")
        self.linux_passphrase = _password()
        form.addRow("Private key", self.linux_key)
        form.addRow("Passphrase", self.linux_passphrase)
        form.addRow(self._help("Writes a detached signature (.asc) next to the .deb. Leave the passphrase empty if the key has none."))
        layout.addStretch(1)

        self.persistence = QLabel("")
        self.persistence.setWordWrap(True)
        set_property(self.persistence, "muted", True)
        outer.addWidget(self.persistence)

        self._enable = {"windows": self.win_box, "macos": self.mac_box, "linux": self.linux_box}
        for box in self._enable.values():
            box.toggled.connect(self._on_change)
        for edit in (self.win_password, self.win_timestamp, self.mac_password, self.mac_identity,
                     self.mac_apple_id, self.mac_team_id, self.mac_notary_password, self.linux_passphrase):
            edit.textChanged.connect(self._on_change)
        for row in (self.win_cert, self.mac_cert, self.linux_key):
            row.changed.connect(self._on_change)
        self.mac_notarize.toggled.connect(self._on_change)
        self._update_enabled()

    def _group(self, title: str, system: str, parent_layout: QVBoxLayout) -> QGroupBox:
        box = QGroupBox(title)
        box.setCheckable(True)
        box.setChecked(False)
        form = QFormLayout(box)
        form.addRow(self._help(UNSIGNED_NOTES[system]))
        parent_layout.addWidget(box)
        return box

    @staticmethod
    def _help(text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        set_property(label, "muted", True)
        return label

    # ---- state ------------------------------------------------------------

    def set_store(self, store: SigningStore) -> None:
        """Show the saved choices for a project (passwords are read back from the keychain)."""
        self._store = store
        self._loading = True
        c = store.choices()
        self.win_box.setChecked(c.windows)
        self.win_cert.edit.setText(c.win_cert_path)
        self.win_timestamp.setText(c.win_timestamp_url)
        self.win_password.setText(store.password("WIN_CERT_PASSWORD"))
        self.mac_box.setChecked(c.macos)
        self.mac_cert.edit.setText(c.mac_cert_path)
        self.mac_identity.setText(c.mac_identity)
        self.mac_notarize.setChecked(c.mac_notarize)
        self.mac_apple_id.setText(c.mac_apple_id)
        self.mac_team_id.setText(c.mac_team_id)
        self.mac_password.setText(store.password("MAC_CERT_PASSWORD"))
        self.mac_notary_password.setText(store.password("MAC_NOTARY_PASSWORD"))
        self.linux_box.setChecked(c.linux)
        self.linux_key.edit.setText(c.linux_key_path)
        self.linux_passphrase.setText(store.password("LINUX_GPG_PASSPHRASE"))
        self._loading = False
        self._update_enabled()
        self.persistence.setText(
            "" if store.passwords.persistent
            else "No keychain was found on this computer, so passwords are remembered only until you close Py Builder."
        )

    def choices(self) -> SigningChoices:
        return SigningChoices(
            windows=self.win_box.isChecked(), win_cert_path=self.win_cert.text(),
            win_timestamp_url=self.win_timestamp.text().strip(),
            macos=self.mac_box.isChecked(), mac_cert_path=self.mac_cert.text(),
            mac_identity=self.mac_identity.text().strip(), mac_notarize=self.mac_notarize.isChecked(),
            mac_apple_id=self.mac_apple_id.text().strip(), mac_team_id=self.mac_team_id.text().strip(),
            linux=self.linux_box.isChecked(), linux_key_path=self.linux_key.text(),
        )

    def passwords(self) -> dict[str, str]:
        return {
            "WIN_CERT_PASSWORD": self.win_password.text(),
            "MAC_CERT_PASSWORD": self.mac_password.text(),
            "MAC_NOTARY_PASSWORD": self.mac_notary_password.text(),
            "LINUX_GPG_PASSPHRASE": self.linux_passphrase.text(),
        }

    def save(self) -> None:
        if self._store is not None and not self._loading:
            self._store.save(self.choices(), self.passwords())

    def _on_change(self, *_args) -> None:
        if self._loading:
            return
        self._update_enabled()
        self.changed.emit()

    def _update_enabled(self) -> None:
        notarize = self.mac_notarize.isChecked()
        for widget in (self.mac_apple_id, self.mac_team_id, self.mac_notary_password):
            widget.setEnabled(notarize)
