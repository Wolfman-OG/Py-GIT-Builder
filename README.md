# Py-GIT-Builder

Py-GIT-Builder turns a Python project folder into installers for Windows, macOS and Linux.
Builds run on GitHub Actions, because the tools that make installers cannot build for
another operating system from one machine.

This is **Phase 4 of 5**. It reads a project, lets you review and save the build settings,
and builds the app on this computer with PyInstaller (a Build screen with a live log, stage
progress, cancel, and a short launch check), or on GitHub for Windows, macOS (Apple Silicon
and Intel) and Linux at once. Each build can also make an installer: a setup `.exe` (Windows, Inno Setup), a `.dmg` (macOS), or a
`.deb` (Linux, installs on Linux Mint 21 and newer).

### Building on GitHub

1. Create a GitHub OAuth App (github.com/settings/developers, New OAuth App), tick
   **Enable Device Flow**, and copy its Client ID. The Client ID is public; no secret is used.
2. Click **Sign in to GitHub**, paste the Client ID, and approve the code it shows. The token
   is kept in your operating system's keychain, never in a settings file.
3. Pick the systems on the **Targets** screen and build. Py Builder makes one private
   repository per project (`<name>-builds`), pushes the project (without secrets files, build
   folders or virtual environments), starts the workflow, watches it and saves the results in
   `dist/github/`.

Private repositories use your GitHub plan's free minutes; macOS minutes count ten times.

| Phase | What it adds | Status |
| --- | --- | --- |
| 1 | Scaffold, themed GUI, analyzer, review screen, saved profile | Done |
| 2 | Generated PyInstaller config and a local build on the host OS | Done (tested on Linux only) |
| 3 | GitHub login, repository push, generated workflow, four-target matrix | Done (not yet run against real GitHub) |
| 4 | Windows, macOS and Linux installers with smoke tests | Done (only the Linux .deb verified so far) |
| 5 | Optional code signing, documentation, release | Next |

## Requirements

- Python 3.12 or newer. Any newer version is accepted without a code change.
- Linux, Windows or macOS for running the app.

## Install and run

```bash
cd py-builder
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

py-builder                         # opens the window
py-builder /path/to/your/project   # opens the window and analyzes that folder
```

To try it right away, write the sample projects and point the app at one:

```bash
python tests/sample_projects.py ~/py-builder-samples
py-builder ~/py-builder-samples/pyside_app
```

## What the analyzer does

Pick a project folder (browse or drag and drop) and Py Builder reports:

- **Entry point:** the file that starts the app. It ranks `main.py`, `__main__.py`, `app.py`
  and files with an `if __name__ == "__main__"` block, and uses `pyproject.toml` script targets.
  If two files look equally likely it asks you to choose.
- **Dependencies:** read from `requirements.txt` (following `-r` includes), then
  `pyproject.toml`. If neither lists any, it guesses from the imports and maps names such as
  `cv2` to `opencv-python`. Guessed lists are marked so you check them.
- **App type:** GUI, console or web, from the imports.
- **Data files and icon:** assets the app reads at run time, with folders that hold no code
  listed once as a folder.
- **Hidden imports:** modules loaded by name. A literal `importlib.import_module("x")` is added
  automatically. A computed name or a plugin scan is flagged with its file and line.
- **Ignored:** virtual environments, `build/`, `dist/`, `.git`, caches and test files.

Everything is editable on the Review screen. **Save settings** writes `packager.toml` into
the project folder, and the next analysis loads it. **Reset to detected** restores the
analyzer's values.

You can also run the analyzer alone:

```bash
python -m py_builder.analyzer /path/to/project
```

## Themes

Use the Theme box for Light, Dark or System. System follows the operating system and
updates when it changes. The choice is remembered.

## Python versions

`src/py_builder/config/versions.py` sets the rules. Any `major.minor` from 3.12 up is
accepted. When a new Python version ships, add it to `KNOWN_VERSIONS` so it shows in the
suggestions; nothing else needs to change.

## Tests

```bash
pytest
```

The tests cover the analyzer on ten sample projects, the config rules, and the GUI
(run without a display) including theme switching and the analyze-then-review flow.

## Project layout

```text
src/py_builder/
  analyzer/    scan, entry point, dependencies, app type, data files, hidden imports
  config/      project profile (packager.toml) and Python version rules
  gui/         theme manager, main window, project page, review page
  storage/     settings file (theme, recent folders)
tests/
  sample_projects.py   sample projects, also usable by hand
```

## Licence

MIT. See `LICENSE`. Py Builder uses PySide6, which is available under the LGPL. If you
distribute a build that bundles PySide6, include its licence notices.


## Installers

* **Linux Mint / Ubuntu:** tick "Also make an installer for this system" on the Build screen. The
  `.deb` is saved in `dist/installers/`. Double-click it in the file manager to install; no
  terminal is needed. It adds a menu entry and an uninstall entry through the software manager.
* **Windows and macOS:** build on GitHub from the Targets screen. Each system's result contains
  the installer and a zipped app folder. Apps are unsigned (macOS builds are ad-hoc signed);
  Windows shows a SmartScreen warning and macOS asks you to right-click and choose Open.
* **Step-by-step guides:** [Windows](docs/BUILD_WINDOWS.md) and [macOS](docs/BUILD_MACOS.md) cover running the GitHub builds, installing the results and signing.
* **Icons:** give a square PNG (512 x 512 or larger). It is converted to `.ico`, `.icns` and a
  Linux icon on the build machine. SVG is not converted yet.
* **Launch check:** the built app is started for a few seconds before the installer is made. Turn
  it off on the Build screen if your app cannot start on a build machine.
* Py Builder's own `packager.toml` is included, so Py Builder can package itself.

## Making apps smaller

Builds are slimmed automatically:

* Debug symbols are stripped on Linux and macOS.
* For PySide6 apps, Qt modules your code does not import (QML, PDF, web engine, 3D, multimedia
  and others) are left out, together with their libraries. Only the project's own imports are
  checked, so if a third-party package needs one of these modules, remove it from `excludes`.
* The `.deb` is compressed with xz.

Two settings in `packager.toml` fine-tune this:

```toml
excludes = ["tkinter"]                       # Python modules to leave out
exclude_files = ["PySide6/Qt/translations/*"] # file patterns to remove from the app folder
```

Py Builder's own `.deb` went from 62 MB to about 42 MB this way. The `.deb` for a Qt app also
declares `libxcb-cursor0`, which Qt 6.5 and newer need on Linux; the software manager installs it
automatically.

## Signing, documents and releases

* [User guide](docs/USER_GUIDE.md): the five steps and building on GitHub
* [Signing](SIGNING.md): Windows, macOS (with notarization) and Linux GPG; how credentials are handled
* [Terms](TERMS.md), [Security](SECURITY.md), [Contributing](CONTRIBUTING.md), [Releasing](RELEASING.md)
* [Third-party notices](THIRD_PARTY_NOTICES.md), made with `python scripts/notices.py`

## Smaller installers: libraries in a separate file (Linux)

Tick **Installer size** on the Review screen (or set `split_libs = true` in `packager.toml`) and the `.deb` is made in two files:

* `name_1.0_amd64.deb`: the small installer. Double-click it to install.
* `name-libs_1.0.tar.xz`: the large libraries (Qt and any other big folder). Save it in your Downloads folder.

The first time the app starts, a setup window opens. It reads its built-in instructions file (`needs.json`), finds the libraries file (Downloads, Desktop, Documents, or the file you choose), checks its checksum, and builds a complete copy of the app in your own folder (`~/.local/share/<name>/`), so no administrator password is needed. Then the app starts. Later starts go straight to the app.

* Needs a Python with tkinter on the build machine (GitHub's Python has it; on Mint: `sudo apt install python3-tk`).
* Uninstalling the `.deb` leaves the per-user copy; delete `~/.local/share/<name>/` to remove it.
* Windows and macOS installers are not split yet.
