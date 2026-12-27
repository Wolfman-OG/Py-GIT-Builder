import base64
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from py_builder.config import ProjectProfile
from py_builder.generators import workflow_text
from py_builder.generators.package_script import SCRIPT_PATH, load_script
from py_builder.generators.workflow import SIGNING_SECRETS

pkg = load_script()
META = {"name": "Notes Demo", "exe_name": "Notes-Demo", "version": "1.2.0", "publisher": "Acme",
        "description": "x", "app_type": "gui", "icon": "", "target": "macos-arm64"}

ALL_ENV = {
    "WIN_CERT_PFX_B64": base64.b64encode(b"pfx-bytes").decode(), "WIN_CERT_PASSWORD": "winpw",
    "MAC_CERT_P12_B64": base64.b64encode(b"p12-bytes").decode(), "MAC_CERT_PASSWORD": "macpw",
    "MAC_SIGN_IDENTITY": "Developer ID Application: Acme (TEAM123)",
    "MAC_NOTARY_APPLE_ID": "dev@example.com", "MAC_NOTARY_TEAM_ID": "TEAM123", "MAC_NOTARY_PASSWORD": "abcd-efgh",
}


def fake_app(root: Path) -> Path:
    app = root / "dist" / "Notes-Demo"
    app.mkdir(parents=True)
    exe = app / "Notes-Demo"
    exe.write_text("#!/bin/sh\necho hi\n")
    exe.chmod(0o755)
    return app


# ---- what is configured ----------------------------------------------------

def test_status_needs_every_required_secret():
    assert pkg.signing_status({}) == {"windows": {"sign": False}, "macos": {"sign": False, "notarize": False},
                                      "linux": {"sign": False}}
    status = pkg.signing_status(ALL_ENV)
    assert status["windows"]["sign"] and status["macos"] == {"sign": True, "notarize": True}
    partial = {k: v for k, v in ALL_ENV.items() if k != "WIN_CERT_PASSWORD"}
    assert not pkg.signing_status(partial)["windows"]["sign"]  # a certificate without its password is not usable
    no_notary = {k: v for k, v in ALL_ENV.items() if not k.startswith("MAC_NOTARY")}
    assert pkg.signing_status(no_notary)["macos"] == {"sign": True, "notarize": False}
    assert pkg.signing_status({"WIN_CERT_PFX_B64": "  ", "WIN_CERT_PASSWORD": "x"})["windows"]["sign"] is False


def test_every_secret_the_script_reads_is_one_the_workflow_provides():
    text = SCRIPT_PATH.read_text()
    used = set(re.findall(r'"((?:WIN|MAC|LINUX)_[A-Z0-9_]+)"', text))
    assert used <= set(SIGNING_SECRETS), used - set(SIGNING_SECRETS)
    assert set(SIGNING_SECRETS) - used == set()


# ---- secrets never leak ----------------------------------------------------

def test_failures_name_the_step_but_never_show_a_secret():
    with pytest.raises(pkg.SigningError) as caught:
        pkg.run_quiet(["sh", "-c", "echo the password is s3cr3t >&2; exit 1"], ["s3cr3t"])
    message = str(caught.value)
    assert "sh failed" in message and "***" in message and "s3cr3t" not in message
    with pytest.raises(pkg.SigningError, match="was not found"):
        pkg.run_quiet(["definitely-not-a-program"], [])
    assert pkg.redact(["a", "pw", "b"], ["pw"]) == "a *** b"


# ---- Windows ---------------------------------------------------------------

def test_windows_signs_the_app_and_the_installer_with_a_timestamp(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(pkg, "find_signtool", lambda: "signtool.exe")

    def fake_run(command, secrets, **kw):
        pfx = Path(command[command.index("/f") + 1])
        calls.append((command, pfx.read_bytes(), pfx))

    monkeypatch.setattr(pkg, "run_quiet", fake_run)
    notes = pkg.sign_windows([tmp_path / "a.exe", tmp_path / "setup.exe"], ALL_ENV)
    assert notes == ["Signed a.exe", "Signed setup.exe"]
    cmd, pfx_bytes, pfx_path = calls[0]
    assert cmd[:2] == ["signtool.exe", "sign"] and "/fd" in cmd and "sha256" in cmd and pkg.DEFAULT_TIMESTAMP in cmd
    assert pfx_bytes == b"pfx-bytes"
    assert not pfx_path.exists()  # the certificate file is removed afterwards


def test_windows_without_signtool_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(pkg, "find_signtool", lambda: None)
    with pytest.raises(pkg.SigningError, match="signtool.exe was not found"):
        pkg.sign_windows([tmp_path / "a.exe"], ALL_ENV)


def test_windows_build_signs_before_and_after_the_installer(tmp_path, monkeypatch):
    app = fake_app(tmp_path)
    order, logs = [], []
    monkeypatch.setattr(pkg, "build_inno", lambda *a: order.append("installer") or tmp_path / "setup.exe")
    monkeypatch.setattr(pkg, "sign_windows", lambda files, env: order.append("sign " + files[0].name) or ["ok"])
    pkg.build_installer(tmp_path, META, tmp_path / "out", "win32", ALL_ENV, logs.append)
    assert order == ["sign Notes-Demo.exe", "installer", "sign setup.exe"]
    order.clear()
    pkg.build_installer(tmp_path, META, tmp_path / "out", "win32", {}, logs.append)
    assert order == ["installer"] and any("SmartScreen" in line for line in logs)


# ---- macOS -----------------------------------------------------------------

def test_mac_commands_use_a_temporary_keychain_hardened_runtime_and_notarytool():
    cmds = pkg.keychain_commands("k.keychain-db", "kpw", "c.p12", "macpw")
    assert [c[1] for c in cmds] == ["create-keychain", "set-keychain-settings", "unlock-keychain", "import",
                                    "set-key-partition-list", "list-keychains"]
    sign = pkg.codesign_command("ID", "My.app", "k", "ent.plist")
    assert sign[:3] == ["codesign", "--force", "--timestamp"] and "runtime" in sign and sign[-1] == "My.app"
    assert "--entitlements" in sign and "runtime" not in pkg.codesign_command("ID", "x.dmg", "k", None, runtime=False)
    submit, staple = pkg.notarize_commands("a.dmg", "dev@example.com", "TEAM123", "abcd-efgh")
    assert submit[:3] == ["xcrun", "notarytool", "submit"] and "--wait" in submit
    assert staple == ["xcrun", "stapler", "staple", "a.dmg"]


def test_dmg_plan_skips_ad_hoc_signing_when_a_real_identity_is_used(tmp_path):
    dist = tmp_path / "dist"
    (dist / "Notes-Demo.app").mkdir(parents=True)
    adhoc = pkg.dmg_plan(META, dist, tmp_path / "s", tmp_path / "o")
    real = pkg.dmg_plan(META, dist, tmp_path / "s", tmp_path / "o", identity="Developer ID Application: X")
    assert [c[0] for c in adhoc] == ["ditto", "codesign", "hdiutil"]
    assert [c[0] for c in real] == ["ditto", "hdiutil"]


def test_mac_build_signs_notarizes_and_always_removes_the_keychain(tmp_path, monkeypatch):
    fake_app(tmp_path)
    (tmp_path / "dist" / "Notes-Demo.app").mkdir()
    ran, logs = [], []
    monkeypatch.setattr(pkg, "run_quiet", lambda command, secrets, **kw: ran.append(command))
    monkeypatch.setattr(pkg, "sign_app_bundle", lambda bundle, env, keychain: ran.append(["bundle", bundle.name]))
    monkeypatch.setattr(pkg, "build_dmg", lambda *a, **k: tmp_path / "out" / "Notes-Demo.dmg")
    real_run = subprocess.run
    monkeypatch.setattr(pkg.subprocess, "run", lambda cmd, **kw: ran.append(cmd) or real_run(["true"]))
    path = pkg.build_installer(tmp_path, META, tmp_path / "out", "darwin", ALL_ENV, logs.append)
    names = [c[0] if c[0] == "codesign" else (c[1] if c[0] in ("security", "xcrun") else c[0]) for c in ran]
    assert names.index("create-keychain") < names.index("bundle") < names.index("codesign") < names.index("notarytool")
    assert "stapler" in names and names[-1] == "delete-keychain"
    assert path.name == "Notes-Demo.dmg" and any("Notarized" in line for line in logs)
    # a failure part-way must not leave the keychain behind
    ran.clear()
    monkeypatch.setattr(pkg, "sign_app_bundle", lambda *a: (_ for _ in ()).throw(pkg.SigningError("boom")))
    with pytest.raises(pkg.SigningError):
        pkg.build_installer(tmp_path, META, tmp_path / "out", "darwin", ALL_ENV, logs.append)
    assert any(c[:2] == ["security", "delete-keychain"] for c in ran)


def test_mac_without_a_certificate_stays_ad_hoc(tmp_path, monkeypatch):
    fake_app(tmp_path)
    called, logs = [], []
    monkeypatch.setattr(pkg, "build_dmg", lambda *a, **k: called.append(k) or tmp_path / "a.dmg")
    pkg.build_installer(tmp_path, META, tmp_path / "out", "darwin", {}, logs.append)
    assert called == [{}] and any("right-click" in line for line in logs)


# ---- Linux: a real GPG signature --------------------------------------------

gpg_missing = shutil.which("gpg") is None


def make_key(home: Path, passphrase: str) -> tuple[str, str]:
    env = dict(os.environ, GNUPGHOME=str(home))
    home.mkdir(mode=0o700, exist_ok=True)
    base = ["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase", passphrase]
    made = subprocess.run(base + ["--quick-gen-key", "Acme Test <test@example.invalid>", "ed25519", "sign", "never"],
                          env=env, capture_output=True, text=True)
    if made.returncode != 0:  # some CI images ship a gpg that cannot make keys here (long temp paths, old version)
        pytest.skip("this gpg cannot create a test key: " + made.stderr.strip()[:200])
    secret = subprocess.run(base + ["--armor", "--export-secret-keys"], env=env, check=True, capture_output=True).stdout
    public = subprocess.run(["gpg", "--armor", "--export"], env=env, check=True, capture_output=True).stdout
    return base64.b64encode(secret).decode(), base64.b64encode(public).decode()


def verify(signature: Path, target: Path, public_b64: str, tmp: Path) -> subprocess.CompletedProcess:
    home = tmp / "verify-home"
    home.mkdir(mode=0o700, exist_ok=True)
    env = dict(os.environ, GNUPGHOME=str(home))
    key = tmp / "pub.asc"
    key.write_bytes(base64.b64decode(public_b64))
    subprocess.run(["gpg", "--batch", "--import", str(key)], env=env, check=True, capture_output=True)
    return subprocess.run(["gpg", "--verify", str(signature), str(target)], env=env, capture_output=True, text=True)


@pytest.mark.skipif(gpg_missing, reason="needs gpg")
@pytest.mark.parametrize("passphrase", ["", "correct horse"])
def test_gpg_signature_verifies_with_the_public_key(tmp_path, passphrase):
    secret_b64, public_b64 = make_key(tmp_path / "home", passphrase)
    target = tmp_path / "app.deb"
    target.write_bytes(b"package-bytes")
    signature = pkg.gpg_sign(target, {"LINUX_GPG_KEY_B64": secret_b64, "LINUX_GPG_PASSPHRASE": passphrase})
    assert signature.name == "app.deb.asc"
    assert verify(signature, target, public_b64, tmp_path).returncode == 0
    target.write_bytes(b"tampered")
    assert verify(signature, target, public_b64, tmp_path).returncode != 0  # a changed file no longer verifies
    assert not list(Path(os.environ.get("TMPDIR", "/tmp")).glob("gnupg-*"))  # the temporary key ring is removed


@pytest.mark.skipif(gpg_missing or shutil.which("dpkg-deb") is None, reason="needs gpg and dpkg-deb")
def test_linux_build_signs_the_deb_and_fails_loudly_on_a_bad_key(tmp_path):
    fake_app(tmp_path)
    secret_b64, public_b64 = make_key(tmp_path / "home", "")
    logs = []
    path = pkg.build_installer(tmp_path, {**META, "target": "linux-x64"}, tmp_path / "out", "linux",
                               {"LINUX_GPG_KEY_B64": secret_b64}, logs.append)
    assert verify(path.with_name(path.name + ".asc"), path, public_b64, tmp_path).returncode == 0
    assert any("Signed" in line for line in logs)
    garbage = base64.b64encode(b"not a key").decode()
    with pytest.raises(pkg.SigningError):  # signing was asked for, so an unsigned file is never produced silently
        pkg.build_installer(tmp_path, {**META, "target": "linux-x64"}, tmp_path / "out2", "linux",
                            {"LINUX_GPG_KEY_B64": garbage}, logs.append)
    unsigned = pkg.build_installer(tmp_path, {**META, "target": "linux-x64"}, tmp_path / "out3", "linux", {}, logs.append)
    assert not unsigned.with_name(unsigned.name + ".asc").exists() and any("Not signed" in l for l in logs)


# ---- the workflow only shows secrets to the signing step -------------------------

def test_workflow_gives_secrets_to_the_installer_step_only():
    wf = yaml.safe_load(workflow_text(ProjectProfile(name="a", entry_point="m.py")))
    steps = wf["jobs"]["build"]["steps"]
    holders = [s for s in steps if "secrets." in str(s)]
    assert len(holders) == 1 and holders[0]["name"].startswith("Make the installer")
    assert set(holders[0]["env"]) == set(SIGNING_SECRETS)
    assert all(v == "${{ secrets." + k + " }}" for k, v in holders[0]["env"].items())
    assert "secrets." not in str(wf["jobs"]["plan"]) and wf["permissions"] == {"contents": "read"}
