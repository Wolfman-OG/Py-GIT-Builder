"""Turn a reviewed project profile into the files PyInstaller needs.

Two files are written into the build folder:

* a `.spec` file with the entry script, data files, hidden imports and window mode;
* a small launcher script, only when the entry point lives inside a package. Running
  such a file directly breaks its relative imports, so the launcher starts it the way
  `python -m package.module` would.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..config import ProjectProfile
from .package_script import SCRIPT_PATH, load_script, script_text

LAUNCHER_NAME = "py_builder_launcher.py"
SPEC_SUFFIX = ".spec"


@dataclass
class GeneratedFiles:
    spec_path: Path
    launcher_path: Path | None
    exe_name: str
    notes: list[str] = field(default_factory=list)


def safe_name(name: str) -> str:
    """A name that is safe as a file name on every system."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()).strip("-.")
    return cleaned or "app"


def import_roots(root: Path) -> list[Path]:
    """Folders Python imports project code from: `src` first when it exists, then the root."""
    src = root / "src"
    return [src, root] if src.is_dir() else [root]


def entry_module(root: Path, entry: str) -> str | None:
    """Return the dotted module name when the entry file is inside a package, else None.

    `src/notes/__main__.py` gives `notes.__main__`. A plain script such as `main.py`
    gives None.
    """
    path = (root / entry).resolve()
    if not path.parent.joinpath("__init__.py").is_file():
        return None
    parts = [path.stem]
    folder = path.parent
    while folder.joinpath("__init__.py").is_file() and folder != folder.parent:
        parts.append(folder.name)
        folder = folder.parent
    return ".".join(reversed(parts))


def data_mapping(root: Path, data_files: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """Map the profile's data files to (source, folder inside the bundle) pairs.

    The folder inside the bundle is relative to the import root that holds the file.
    That keeps `Path(__file__).parent / "ui"` working in the built app: a file in
    `src/notes/ui` lands in `notes/ui`, beside the code that reads it.
    """
    root = root.resolve()
    pairs: list[tuple[str, str]] = []
    notes: list[str] = []
    for rel in data_files:
        path = (root / rel).resolve()
        if not path.is_relative_to(root):
            notes.append(f"Skipped data file outside the project: {rel}")
            continue
        if not path.exists():
            notes.append(f"Skipped data file that does not exist: {rel}")
            continue
        base = next((r.resolve() for r in import_roots(root) if path.is_relative_to(r.resolve())), root)
        relative = path.relative_to(base)
        if path.is_dir():
            pairs.append((str(path), relative.as_posix()))
        else:
            pairs.append((str(path), relative.parent.as_posix() or "."))
    return pairs, notes


def icon_for(profile: ProjectProfile, root: Path, platform: str) -> tuple[str | None, list[str]]:
    """Pick the icon argument for this system, or explain why it is left out.

    Windows executables need .ico and macOS apps need .icns. Linux executables carry
    no icon here. Converting a PNG or SVG is part of the installer work in Phase 4.
    """
    if not profile.icon.strip():
        return None, []
    path = root / profile.icon
    if not path.is_file():
        return None, [f"Icon file not found, building without it: {profile.icon}"]
    wanted = {"win32": ".ico", "darwin": ".icns"}.get(platform)
    if wanted is None:
        return None, []
    if path.suffix.lower() != wanted:
        return None, [
            f"The icon {profile.icon} was not used. This system needs a {wanted} file; "
            "automatic icon conversion arrives with the installers."
        ]
    return str(path), []


class _RootPath(str):
    """A path written into a spec as `os.path.join(ROOT, ...)`, so the spec works on any machine."""

    def __repr__(self) -> str:
        parts = ", ".join(repr(part) for part in str(self).split("/") if part and part != ".")
        return f"os.path.join(ROOT, {parts})" if parts else "ROOT"


def _under_root(path: str, root: Path) -> _RootPath:
    return _RootPath(Path(path).resolve().relative_to(root).as_posix())


def bundle_id(profile: ProjectProfile) -> str:
    """A reverse-domain style identifier for the macOS app. Built from the publisher when given."""
    publisher = re.sub(r"[^a-z0-9]+", "", profile.publisher.lower()) or "pybuilder"
    return f"com.{publisher}.{re.sub(r'[^a-z0-9]+', '', profile.name.lower()) or 'app'}"


# Qt modules that are large and rarely needed. They are left out unless the project's own
# code imports them, so a small widgets app does not ship QML, PDF or web engines.
OPTIONAL_QT = (
    "QtQml", "QtQuick", "QtQuickWidgets", "QtQuickControls2", "QtQuick3D", "QtPdf", "QtPdfWidgets",
    "QtWebEngineCore", "QtWebEngineWidgets", "QtWebEngineQuick", "QtWebChannel", "QtWebSockets",
    "Qt3DCore", "Qt3DRender", "Qt3DInput", "Qt3DLogic", "Qt3DAnimation", "Qt3DExtras",
    "QtMultimedia", "QtMultimediaWidgets", "QtCharts", "QtDataVisualization", "QtVirtualKeyboard",
    "QtSql", "QtTest", "QtDesigner", "QtHelp", "QtBluetooth", "QtNfc", "QtSensors", "QtSerialPort",
    "QtPositioning", "QtLocation", "QtRemoteObjects", "QtScxml", "QtStateMachine", "QtNetworkAuth",
    "QtTextToSpeech", "QtSpatialAudio", "QtGraphs", "QtHttpServer",
)
_QT_BINDINGS = ("PySide6", "PyQt6", "PySide2", "PyQt5")


def _qt_imports(tree: ast.AST) -> set[str]:
    """Qt module names (QtQml, ...) that a parsed file really imports."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if parts[0] in _QT_BINDINGS:
                if len(parts) > 1:
                    found.add(parts[1])
                else:
                    found.update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] in _QT_BINDINGS and len(parts) > 1:
                    found.add(parts[1])
    return {name for name in found if name.startswith("Qt")}


def used_qt_modules(root: Path) -> set[str]:
    """Qt modules the project's own Python files import."""
    found: set[str] = set()
    skip = {"venv", ".venv", "build", "dist", "__pycache__", "node_modules", ".git"}
    for path in root.rglob("*.py"):
        if skip & set(path.relative_to(root).parts):
            continue
        try:
            found |= _qt_imports(ast.parse(path.read_text(encoding="utf-8", errors="ignore")))
        except (OSError, SyntaxError, ValueError):
            # A file that cannot be parsed: be safe and keep any Qt module it names.
            try:
                found.update(re.findall(r"\b(Qt[A-Z0-9][A-Za-z0-9]*)\b", path.read_text(errors="ignore")))
            except OSError:
                pass
    return found


def auto_excludes(profile: ProjectProfile, root: Path) -> list[str]:
    """Modules to leave out: the profile's own list, plus unused Qt modules for PySide6 apps."""
    items = list(profile.excludes)
    if any(d.lower().replace("_", "-").startswith("pyside6") for d in profile.dependencies):
        used = used_qt_modules(root)
        items += [f"PySide6.{name}" for name in OPTIONAL_QT if name not in used]
    return _unique(items)


def drop_patterns(profile: ProjectProfile, excludes: list[str]) -> list[str]:
    """File patterns to remove from the bundle.

    PyInstaller's `excludes` leave out Python modules but still copy the Qt libraries they
    sit on, so the libraries of every excluded Qt module are removed here too, together with
    Qt's embedded-device display backends, which desktop apps never use.
    """
    patterns: list[str] = []
    for name in excludes:
        if name.startswith("PySide6.Qt"):
            short = name.split(".", 1)[1][2:]  # QtQuick -> Quick
            patterns += [f"*Qt6{short}*", f"*libqt{short.lower()}*"]
    if any(name.startswith("PySide6.") for name in excludes):
        patterns += ["*Qt6EglFS*", "*Qt6EglFs*", "*libqeglfs*"]
    patterns += profile.exclude_files
    return _unique(patterns)


def _py_list(items: list, indent: str = "    ") -> str:
    if not items:
        return "[]"
    inner = "".join(f"{indent}    {item!r},\n" for item in items)
    return f"[\n{inner}{indent}]"


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


def spec_text(
    profile: ProjectProfile,
    root: Path,
    script: Path,
    hidden_imports: list[str],
    platform: str = sys.platform,
    portable: bool = False,
) -> tuple[str, list[str]]:
    """Return the text of the spec file and notes about anything that was left out.

    With `portable=True` every path is written relative to the folder PyInstaller is run
    from, so the same spec file works on a GitHub runner.
    """
    root = root.resolve()
    exe_name = safe_name(profile.name)
    datas, notes = data_mapping(root, profile.data_files)
    icon, icon_notes = icon_for(profile, root, platform)
    notes.extend(icon_notes)
    console = profile.app_type != "gui"
    pathex = [str(p) for p in import_roots(root)]
    excludes = auto_excludes(profile, root)
    drops = drop_patterns(profile, excludes)
    strip = platform != "win32"  # smaller libraries on Linux and macOS; Windows has no strip tool
    script_arg: object = str(script)
    if portable:
        script_arg = _under_root(str(script), root)
        pathex = [_under_root(p, root) for p in pathex]
        datas = [(_under_root(src, root), dest) for src, dest in datas]
        icon = _under_root(icon, root) if icon else None
    icon_line = f"    icon={icon!r},\n" if icon else ""
    drop_code = ""
    if drops:
        drop_code = (
            f"DROP = {_py_list(drops, '')}\n\n\n"
            "def _wanted(entry):\n"
            "    path = entry[0].replace('\\\\', '/').lower()\n"
            "    name = path.rsplit('/', 1)[-1]\n"
            "    return not any(fnmatch.fnmatch(path, p.lower()) or fnmatch.fnmatch(name, p.lower()) for p in DROP)\n\n\n"
            "a.binaries = [e for e in a.binaries if _wanted(e)]\n"
            "a.datas = [e for e in a.datas if _wanted(e)]\n"
        )
    header = "import os\n\nROOT = os.path.abspath(os.getcwd())\n\n" if portable else ""
    if portable and platform in ("win32", "darwin"):
        # The icon is made on the build machine from the project's PNG, so it may not exist.
        ext = "ico" if platform == "win32" else "icns"
        header += f"ICON = os.path.join(ROOT, '.py-builder', 'icons', 'app.{ext}')\n\n"
        icon_line = "    icon=ICON if os.path.isfile(ICON) else None,\n"
    if drops:
        header = "import fnmatch\n" + ("" if header else "\n") + header
    text = f"""# Generated by Py Builder. It is rewritten on every build, so change the
# settings in packager.toml (or on the Review screen) instead of editing this file.
{header}a = Analysis(
    [{script_arg!r}],
    pathex={_py_list(pathex)},
    binaries=[],
    datas={_py_list(datas)},
    hiddenimports={_py_list(_unique(hidden_imports))},
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes={_py_list(excludes)},
    noarchive=False,
)
{drop_code}pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name={exe_name!r},
    debug=False,
    bootloader_ignore_signals=False,
    strip={strip!r},
    upx=False,
    console={console!r},
{icon_line})
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip={strip!r},
    upx=False,
    name={exe_name!r},
)
"""
    if platform == "darwin" and not console:
        bundle_icon = "    icon=ICON if os.path.isfile(ICON) else None,\n" if portable else (
            f"    icon={icon!r},\n" if icon else ""
        )
        text += f"""app = BUNDLE(
    coll,
    name={exe_name + ".app"!r},
{bundle_icon}    bundle_identifier={bundle_id(profile)!r},
    info_plist={{
        'CFBundleShortVersionString': {profile.version.strip() or "0.0.0"!r},
        'NSHighResolutionCapable': True,
    }},
)
"""
    return text, notes


def write_build_files(
    profile: ProjectProfile,
    root: Path,
    work_dir: Path,
    platform: str = sys.platform,
) -> GeneratedFiles:
    """Write the spec file (and a launcher when needed) into `work_dir`."""
    root = Path(root).resolve()
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    hidden = list(profile.hidden_imports)
    launcher_path: Path | None = None
    module = entry_module(root, profile.entry_point)
    if module:
        launcher_path = work_dir / LAUNCHER_NAME
        launcher_path.write_text(
            '"""Starts the app the way `python -m {m}` would. Generated by Py Builder."""\n'
            "import runpy\n\n"
            'runpy.run_module("{m}", run_name="__main__", alter_sys=True)\n'.format(m=module),
            encoding="utf-8",
        )
        hidden.append(module)
        script = launcher_path
    else:
        script = root / profile.entry_point

    exe_name = safe_name(profile.name)
    text, notes = spec_text(profile, root, script, hidden, platform)
    if module:
        notes.insert(0, f"The entry point is inside a package, so it is started as {module}.")
    spec_path = work_dir / f"{exe_name}{SPEC_SUFFIX}"
    spec_path.write_text(text, encoding="utf-8")
    return GeneratedFiles(spec_path, launcher_path, exe_name, notes)


CI_DIR = ".py-builder"
CI_SPEC_NAMES = {"win32": "windows.spec", "darwin": "macos.spec", "linux": "linux.spec"}


# System libraries Qt loads at run time. They are not inside the bundle, so the .deb declares them
# and the build machine installs them for the launch check. Names are the same on Ubuntu 22.04 and 24.04.
QT_SYSTEM_LIBS = (
    "libegl1", "libgl1", "libxkbcommon-x11-0", "libxcb-cursor0", "libxcb-icccm4", "libxcb-keysyms1",
    "libxcb-shape0", "libxcb-xinerama0", "libxcb-image0", "libxcb-render-util0", "libxcb-xkb1",
)


def deb_depends(profile: ProjectProfile) -> list[str]:
    """System packages the app needs on Debian, Ubuntu and Mint (Qt apps need the xcb and EGL libraries)."""
    names = [d.lower().replace("_", "-") for d in profile.dependencies]
    return list(QT_SYSTEM_LIBS) if any(n.startswith(("pyside6", "pyqt6")) for n in names) else []


def installer_meta(profile: ProjectProfile) -> dict:
    """What the packaging script needs to know about the app."""
    return {
        "deb_depends": deb_depends(profile),
        "name": profile.name.strip(),
        "exe_name": safe_name(profile.name),
        "version": profile.version.strip() or "0.0.0",
        "publisher": profile.publisher.strip(),
        "description": profile.name.strip(),
        "app_type": profile.app_type,
        "icon": profile.icon.strip(),
        "split_libs": bool(profile.split_libs),
    }


def ci_files(profile: ProjectProfile, root: Path) -> tuple[dict[str, bytes], list[str]]:
    """The files a GitHub runner needs, as {path inside the repository: content}.

    One spec per operating system (they differ only in the icon), the launcher when the
    entry point is inside a package, and the list of packages to install. Paths inside
    the specs are relative, so they work wherever the repository is checked out.
    """
    root = Path(root).resolve()
    files: dict[str, bytes] = {}
    notes: list[str] = []
    hidden = list(profile.hidden_imports)
    module = entry_module(root, profile.entry_point)
    if module:
        launcher = f"{CI_DIR}/{LAUNCHER_NAME}"
        files[launcher] = (
            '"""Starts the app the way `python -m {m}` would. Generated by Py Builder."""\n'
            "import runpy\n\n"
            'runpy.run_module("{m}", run_name="__main__", alter_sys=True)\n'.format(m=module)
        ).encode()
        hidden.append(module)
        script = root / launcher
        notes.append(f"The entry point is inside a package, so it is started as {module}.")
    else:
        script = root / profile.entry_point
    for platform, name in CI_SPEC_NAMES.items():
        text, spec_notes = spec_text(profile, root, script, hidden, platform, portable=True)
        files[f"{CI_DIR}/{name}"] = text.encode()
        for note in spec_notes:
            if note not in notes:
                notes.append(note)
    requirements = list(dict.fromkeys([*profile.dependencies, *profile.extra_pip, "pyinstaller"]))
    files[f"{CI_DIR}/requirements.txt"] = ("\n".join(requirements) + "\n").encode()
    files[f"{CI_DIR}/meta.json"] = (json.dumps(installer_meta(profile), indent=2) + "\n").encode()
    files[f"{CI_DIR}/package.py"] = script_text().encode()
    files[f"{CI_DIR}/setup_libs.py"] = (SCRIPT_PATH.parent / "setup_libs.py").read_bytes()
    files[f"{CI_DIR}/entitlements.plist"] = load_script().ENTITLEMENTS.encode()
    return files, notes
