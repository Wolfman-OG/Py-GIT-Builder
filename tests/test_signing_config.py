import base64

from py_builder.signing import PasswordStore, SigningChoices, SigningStore, build_plan, load_choices, save_choices
from py_builder.generators.workflow import SIGNING_SECRETS


class Ring:
    def __init__(self):
        self.d = {}

    def get_password(self, s, k):
        return self.d.get((s, k))

    def set_password(self, s, k, v):
        self.d[(s, k)] = v

    def delete_password(self, s, k):
        self.d.pop((s, k), None)


def test_choices_round_trip_per_project():
    saved = {}
    save_choices(saved, "/a", SigningChoices(linux=True, linux_key_path="/k.asc"))
    assert load_choices(saved, "/a").linux and not load_choices(saved, "/b").linux


def test_plan_reads_files_and_clears_everything_else(tmp_path):
    key = tmp_path / "k.asc"
    key.write_bytes(b"KEY")
    plan = build_plan(SigningChoices(linux=True, linux_key_path=str(key)), lambda n: "")
    assert not plan.problems
    assert base64.b64decode(plan.secrets["LINUX_GPG_KEY_B64"]) == b"KEY"
    assert set(plan.secrets) | set(plan.clear) == set(SIGNING_SECRETS)
    assert not set(plan.secrets) & set(plan.clear)


def test_nothing_chosen_means_clear_all_and_no_problems():
    plan = build_plan(SigningChoices(), lambda n: "")
    assert plan.secrets == {} and not plan.problems and set(plan.clear) == set(SIGNING_SECRETS)


def test_missing_pieces_are_reported(tmp_path):
    plan = build_plan(SigningChoices(macos=True, mac_notarize=True, mac_cert_path=str(tmp_path / "none.p12")), lambda n: "")
    text = " ".join(plan.problems)
    assert "macOS" in text and "Notarization" in text


def test_passwords_go_to_the_keychain_not_the_saved_choices():
    ring = Ring()
    saved = {}
    store = SigningStore(saved, PasswordStore(ring), "/p")
    store.save(SigningChoices(windows=True), {"WIN_CERT_PASSWORD": "pw"})
    assert store.password("WIN_CERT_PASSWORD") == "pw" and "pw" not in repr(saved)
    assert any("pw" == v for v in ring.d.values())


def test_without_a_keychain_passwords_live_in_memory_only():
    store = PasswordStore(None)
    store.set("/p", "X", "v")
    assert store.get("/p", "X") == "v"
