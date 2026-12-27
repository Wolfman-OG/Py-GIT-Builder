import json
import subprocess
import sys

import yaml

from py_builder.config import ProjectProfile
from py_builder.generators import TARGET_IDS, WORKFLOW_PATH, ci_files, workflow_hash, workflow_text
from py_builder.generators.workflow import ACTIONS, TARGETS, artifact_name


def profile(**kw):
    base = dict(name="Notes App", version="1.2.0", entry_point="main.py", python_version="3.13")
    base.update(kw)
    return ProjectProfile(**base)


def load(text):
    data = yaml.safe_load(text)
    data["on"] = data.pop(True)  # YAML reads a bare `on` as True
    return data


def test_workflow_is_valid_yaml_with_dispatch_inputs():
    wf = load(workflow_text(profile()))
    inputs = wf["on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"targets", "python_version", "smoke_test", "request_id"}
    assert inputs["python_version"]["default"] == "3.13"
    assert wf["permissions"] == {"contents": "read"}
    assert wf["jobs"]["build"]["needs"] == "plan"
    assert wf["jobs"]["build"]["strategy"]["fail-fast"] is False


def test_matrix_script_selects_only_chosen_targets(tmp_path):
    text = workflow_text(profile())
    script = load(text)["jobs"]["plan"]["steps"][0]["run"]
    body = script.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    out = tmp_path / "out.txt"
    env = {"TARGETS": "linux-x64, macos-x64,bogus", "GITHUB_OUTPUT": str(out)}
    subprocess.run([sys.executable, "-c", body], env=env, check=True)
    matrix = json.loads(out.read_text().split("matrix=", 1)[1])
    assert [r["target"] for r in matrix["include"]] == ["macos-x64", "linux-x64"]
    assert {r["runner"] for r in matrix["include"]} == {"macos-15-intel", "ubuntu-22.04"}


def test_matrix_script_rejects_unknown_targets(tmp_path):
    script = load(workflow_text(profile()))["jobs"]["plan"]["steps"][0]["run"]
    body = script.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    result = subprocess.run([sys.executable, "-c", body], env={"TARGETS": "nope", "GITHUB_OUTPUT": str(tmp_path / "o")},
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert "No known target" in result.stderr


def test_every_target_has_a_spec_and_runner():
    assert TARGET_IDS == ("windows-x64", "macos-arm64", "macos-x64", "linux-x64")
    assert {t.platform for t in TARGETS} == {"win32", "darwin", "linux"}
    assert len({t.runner for t in TARGETS}) == 4


def test_build_steps_use_the_generated_files():
    wf = load(workflow_text(profile()))
    steps = wf["jobs"]["build"]["steps"]
    text = json.dumps(steps)
    assert ".py-builder/requirements.txt" in text
    assert ".py-builder/${{ matrix.spec }}" in text
    upload = steps[-1]
    assert upload["with"]["name"] == "Notes-App-1.2.0-${{ matrix.target }}"
    assert upload["with"]["if-no-files-found"] == "error"
    assert artifact_name(profile(), "linux-x64") == "Notes-App-1.2.0-linux-x64"


def test_actions_are_pinned_when_pins_are_given():
    pins = {ref: ref.split("@")[0] + "@" + "a" * 40 + " # " + ref.split("@")[1] for ref in ACTIONS.values()}
    text = workflow_text(profile(), pins)
    assert "actions/checkout@" + "a" * 40 in text
    assert "actions/checkout@v4" not in text
    load(text.replace("# v4", "").replace("# v5", ""))  # comments never break the YAML
    assert "actions/checkout@v4" in workflow_text(profile())  # tags are used until pins exist


def test_workflow_hash_changes_with_the_profile():
    a, b = workflow_text(profile()), workflow_text(profile(python_version="3.14"))
    assert workflow_hash(a) != workflow_hash(b)
    assert workflow_hash(a) == workflow_hash(workflow_text(profile()))
    assert WORKFLOW_PATH == ".github/workflows/build.yml"


def test_ci_files_are_portable_and_complete(tmp_path):
    (tmp_path / "src" / "notes" / "ui").mkdir(parents=True)
    (tmp_path / "src" / "notes" / "__init__.py").write_text("")
    (tmp_path / "src" / "notes" / "__main__.py").write_text("print(1)")
    (tmp_path / "src" / "notes" / "ui" / "a.txt").write_text("x")
    p = profile(entry_point="src/notes/__main__.py", data_files=["src/notes/ui"], dependencies=["colorama"],
                extra_pip=["pywin32; sys_platform == 'win32'"])
    files, notes = ci_files(p, tmp_path)
    assert set(files) == {
        ".py-builder/windows.spec", ".py-builder/macos.spec", ".py-builder/linux.spec",
        ".py-builder/py_builder_launcher.py", ".py-builder/requirements.txt",
        ".py-builder/meta.json", ".py-builder/package.py", ".py-builder/entitlements.plist", ".py-builder/setup_libs.py",
    }
    spec = files[".py-builder/linux.spec"].decode()
    assert str(tmp_path) not in spec  # no machine-specific paths
    assert "os.path.join(ROOT, 'src', 'notes', 'ui')" in spec
    assert "os.path.join(ROOT, '.py-builder', 'py_builder_launcher.py')" in spec
    reqs = files[".py-builder/requirements.txt"].decode().split()
    assert reqs[0] == "colorama" and reqs[-1] == "pyinstaller"
    assert any("started as notes.__main__" in n for n in notes)
    compile(spec, "linux.spec", "exec")


def test_portable_spec_runs_against_fake_pyinstaller(tmp_path, monkeypatch):
    (tmp_path / "main.py").write_text("print(1)")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "x.txt").write_text("x")
    files, _ = ci_files(profile(data_files=["data"]), tmp_path)
    seen = {}

    class Fake:
        def __init__(self, *a, **k):
            seen.setdefault("calls", []).append((a, k))
            self.pure = self.scripts = self.binaries = self.datas = []

    ns = {"Analysis": Fake, "PYZ": Fake, "EXE": Fake, "COLLECT": Fake}
    monkeypatch.chdir(tmp_path)
    exec(compile(files[".py-builder/linux.spec"].decode(), "spec", "exec"), ns)
    analysis_args, analysis_kwargs = seen["calls"][0]
    assert analysis_args[0] == [str(tmp_path / "main.py")]
    assert analysis_kwargs["datas"] == [(str(tmp_path / "data"), "data")]


def test_build_steps_run_in_the_right_order_with_installer_and_smoke_test():
    steps = load(workflow_text(profile()))["jobs"]["build"]["steps"]
    names = [s.get("name") or s["uses"].split("@")[0] for s in steps]
    order = ["Prepare the icons", "Build the app", "Check that the app starts", "Make the installer (and sign it, when credentials were added)", "Archive the app"]
    assert [n for n in names if n in order] == order
    by_name = {s.get("name"): s for s in steps}
    assert by_name["Check that the app starts"]["if"] == "inputs.smoke_test == 'true'"
    assert by_name["Install Inno Setup (Windows)"]["if"] == "runner.os == 'Windows'"
    assert "package.py installer" in by_name["Make the installer (and sign it, when credentials were added)"]["run"]
    assert steps[-1]["with"]["path"] == "out/*"  # installer and app archive are both uploaded
