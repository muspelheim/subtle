"""Build the core for this OS: build/core/subtle-core/ (PyInstaller, one folder).

    python packaging/build_core.py

Run it with the Python to bundle (3.12): it makes build/venv from it, installs
requirements.txt and PyInstaller there, and builds with packaging/subtle-core.spec.
"""

from __future__ import annotations

import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
PYINSTALLER = "pyinstaller==6.22.3"


def run(*args) -> None:
    print("+", " ".join(map(str, args)), flush=True)
    subprocess.run([str(a) for a in args], check=True)


def main() -> int:
    env = BUILD / "venv"
    if not env.exists():
        venv.create(env, with_pip=True)
    python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    run(python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
        "-r", ROOT / "requirements.txt", PYINSTALLER)
    run(python, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
        "--distpath", BUILD / "core", "--workpath", BUILD / "pyinstaller", ROOT / "packaging" / "subtle-core.spec")
    print(BUILD / "core" / "subtle-core")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
