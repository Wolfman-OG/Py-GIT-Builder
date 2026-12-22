"""Find a Python interpreter that can run a build.

Py Builder cannot always use its own interpreter: once it is installed as a packaged
app, `sys.executable` is the Py Builder program itself, not Python. So the build looks
for a real Python 3.12 or newer on the computer.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

from ..config import MIN_PYTHON

_PROBE = "import sys, venv, ensurepip; print(sys.version_info[0], sys.version_info[1])"


@dataclass(frozen=True)
class PythonInfo:
    command: tuple[str, ...]
    version: tuple[int, int]

    @property
    def label(self) -> str:
        return f"{self.version[0]}.{self.version[1]}"


def _candidates(prefer: str) -> list[list[str]]:
    commands: list[list[str]] = []
    if not getattr(sys, "frozen", False) and sys.executable:
        commands.append([sys.executable])
    names = [f"python{prefer}"] if prefer else []
    names += [f"python3.{minor}" for minor in range(20, MIN_PYTHON[1] - 1, -1)]
    names += ["python3", "python"]
    for name in names:
        found = shutil.which(name)
        if found:
            commands.append([found])
    if sys.platform == "win32" and shutil.which("py"):
        if prefer:
            commands.append(["py", f"-{prefer}"])
        commands.append(["py", "-3"])
    return commands


def _probe(command: list[str]) -> tuple[tuple[int, int] | None, bool]:
    """Return (version, can_make_venvs). The version is None if this is not a usable Python."""
    try:
        done = subprocess.run(
            [*command, "-c", _PROBE],
            capture_output=True,
            text=True,
            timeout=20,
            env={k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}},
        )
    except (OSError, subprocess.SubprocessError):
        return None, False
    if done.returncode == 0:
        try:
            major, minor = (int(part) for part in done.stdout.split()[:2])
        except ValueError:
            return None, False
        return (major, minor), True
    # The import failed. Ask again for just the version to tell "no venv" from "no Python".
    try:
        version_only = subprocess.run(
            [*command, "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        major, minor = (int(part) for part in version_only.stdout.split()[:2])
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, False
    return (major, minor), False


def find_python(prefer: str = "") -> tuple[PythonInfo | None, str]:
    """Return the best interpreter and an empty hint, or None and a message to show the user.

    An interpreter whose version matches `prefer` (for example "3.13") wins. Otherwise
    the newest one at or above the minimum is used.
    """
    seen: set[str] = set()
    usable: list[PythonInfo] = []
    without_venv = False
    too_old = False
    for command in _candidates(prefer):
        key = os.path.realpath(command[0]) + " ".join(command[1:])
        if key in seen:
            continue
        seen.add(key)
        version, venv_ok = _probe(command)
        if version is None:
            continue
        if version < MIN_PYTHON:
            too_old = True
        elif not venv_ok:
            without_venv = True
        else:
            usable.append(PythonInfo(tuple(command), version))
    if usable:
        wanted = [info for info in usable if info.label == prefer]
        return (wanted or sorted(usable, key=lambda i: i.version, reverse=True))[0], ""
    minimum = f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}"
    if without_venv:
        return None, (
            f"Python was found but it cannot create virtual environments. On Linux Mint, "
            f"install the python3-venv package, then try again."
        )
    if too_old:
        return None, f"Only a Python older than {minimum} was found. Install Python {minimum} or newer."
    return None, (
        f"Python {minimum} or newer was not found on this computer. Install it to build here, "
        "or use GitHub builds, which bring their own Python."
    )
