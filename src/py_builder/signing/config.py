"""What the user chose to sign, and the secrets that follow from it."""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ..generators.workflow import SIGNING_SECRETS
from .passwords import PasswordStore

# Which repository secrets belong to which system, so turning a system off removes its secrets.
SECRETS_BY_SYSTEM = {
    "windows": ["WIN_CERT_PFX_B64", "WIN_CERT_PASSWORD", "WIN_TIMESTAMP_URL"],
    "macos": [
        "MAC_CERT_P12_B64", "MAC_CERT_PASSWORD", "MAC_SIGN_IDENTITY",
        "MAC_NOTARY_APPLE_ID", "MAC_NOTARY_TEAM_ID", "MAC_NOTARY_PASSWORD",
    ],
    "linux": ["LINUX_GPG_KEY_B64", "LINUX_GPG_PASSPHRASE"],
}
ALL_SECRET_NAMES = tuple(n for names in SECRETS_BY_SYSTEM.values() for n in names)
assert set(ALL_SECRET_NAMES) == set(SIGNING_SECRETS)

# The passwords held in the keychain, by the secret name they will be uploaded under.
PASSWORD_NAMES = ("WIN_CERT_PASSWORD", "MAC_CERT_PASSWORD", "MAC_NOTARY_PASSWORD", "LINUX_GPG_PASSPHRASE")


@dataclass
class SigningChoices:
    """Everything except passwords. Saved in the app's settings, never pushed to GitHub."""

    windows: bool = False
    win_cert_path: str = ""
    win_timestamp_url: str = ""
    macos: bool = False
    mac_cert_path: str = ""
    mac_identity: str = ""
    mac_notarize: bool = False
    mac_apple_id: str = ""
    mac_team_id: str = ""
    linux: bool = False
    linux_key_path: str = ""

    def enabled_systems(self) -> list[str]:
        return [name for name in ("windows", "macos", "linux") if getattr(self, name)]


def load_choices(saved: dict, project: str) -> SigningChoices:
    data = saved.get(project) if isinstance(saved, dict) else None
    names = {f.name for f in fields(SigningChoices)}
    if not isinstance(data, dict):
        return SigningChoices()
    return SigningChoices(**{k: v for k, v in data.items() if k in names})


def save_choices(saved: dict, project: str, choices: SigningChoices) -> None:
    saved[project] = asdict(choices)


@dataclass
class SigningPlan:
    secrets: dict[str, str] = field(default_factory=dict)  # to upload
    clear: list[str] = field(default_factory=list)  # to remove from the repository
    problems: list[str] = field(default_factory=list)

    @property
    def systems_signed(self) -> list[str]:
        return [s for s, names in SECRETS_BY_SYSTEM.items() if all(n in self.secrets for n in names[:2])]


def _read_b64(path: str, label: str, problems: list[str]) -> str:
    if not path.strip():
        problems.append(f"Choose the {label} file.")
        return ""
    file = Path(path).expanduser()
    if not file.is_file():
        problems.append(f"The {label} file was not found: {path}")
        return ""
    return base64.b64encode(file.read_bytes()).decode("ascii")


class SigningStore:
    """Ties the saved choices to the keychain passwords for one project."""

    def __init__(self, saved: dict, passwords: PasswordStore, project: str) -> None:
        self.saved, self.passwords, self.project = saved, passwords, str(project)

    def choices(self) -> SigningChoices:
        return load_choices(self.saved, self.project)

    def save(self, choices: SigningChoices, passwords: dict[str, str]) -> None:
        save_choices(self.saved, self.project, choices)
        for name in PASSWORD_NAMES:
            if name in passwords:
                self.passwords.set(self.project, name, passwords[name])

    def password(self, name: str) -> str:
        return self.passwords.get(self.project, name)

    def plan(self) -> SigningPlan:
        return build_plan(self.choices(), self.password)


def build_plan(choices: SigningChoices, password) -> SigningPlan:
    """Turn the choices into secrets to upload, secrets to clear, and anything missing."""
    plan = SigningPlan()
    secrets = plan.secrets
    if choices.windows:
        secrets["WIN_CERT_PFX_B64"] = _read_b64(choices.win_cert_path, "Windows certificate (.pfx)", plan.problems)
        secrets["WIN_CERT_PASSWORD"] = password("WIN_CERT_PASSWORD")
        if not secrets["WIN_CERT_PASSWORD"]:
            plan.problems.append("Enter the Windows certificate password.")
        if choices.win_timestamp_url.strip():
            secrets["WIN_TIMESTAMP_URL"] = choices.win_timestamp_url.strip()
    if choices.macos:
        secrets["MAC_CERT_P12_B64"] = _read_b64(choices.mac_cert_path, "macOS certificate (.p12)", plan.problems)
        secrets["MAC_CERT_PASSWORD"] = password("MAC_CERT_PASSWORD")
        secrets["MAC_SIGN_IDENTITY"] = choices.mac_identity.strip()
        if not secrets["MAC_CERT_PASSWORD"]:
            plan.problems.append("Enter the macOS certificate password.")
        if not secrets["MAC_SIGN_IDENTITY"]:
            plan.problems.append("Enter the macOS signing identity (for example Developer ID Application: Your Name (TEAMID)).")
        if choices.mac_notarize:
            secrets["MAC_NOTARY_APPLE_ID"] = choices.mac_apple_id.strip()
            secrets["MAC_NOTARY_TEAM_ID"] = choices.mac_team_id.strip()
            secrets["MAC_NOTARY_PASSWORD"] = password("MAC_NOTARY_PASSWORD")
            if not all(secrets[k] for k in ("MAC_NOTARY_APPLE_ID", "MAC_NOTARY_TEAM_ID", "MAC_NOTARY_PASSWORD")):
                plan.problems.append("Notarization needs the Apple ID, the team ID and an app-specific password.")
    if choices.linux:
        secrets["LINUX_GPG_KEY_B64"] = _read_b64(choices.linux_key_path, "GPG private key (.asc)", plan.problems)
        passphrase = password("LINUX_GPG_PASSPHRASE")
        if passphrase:
            secrets["LINUX_GPG_PASSPHRASE"] = passphrase
    if plan.problems:
        plan.secrets = {}
        return plan
    plan.secrets = {k: v for k, v in secrets.items() if v}
    # Secrets of systems that are turned off, or optional ones left empty, must not linger in the repository.
    plan.clear = [n for n in ALL_SECRET_NAMES if n not in plan.secrets]
    return plan
