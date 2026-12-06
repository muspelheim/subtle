# PyInstaller: the core as one folder (subtle-core/ with subtle-core[.exe] and
# _internal/), which the shell ships as a resource and starts. Built by
# packaging/build_core.py on each OS for that OS.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

ROOT = Path(SPECPATH).parent

datas, binaries, hidden = [(str(ROOT / "subtle" / "web"), "subtle/web")], [], []
# transcribe.cpp finds its native library through its provider's entry point
# (package metadata) and loads the ggml backends from that library's folder.
for package in ("transcribe_cpp", "transcribe_cpp_native"):
    d, b, h = collect_all(package)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
datas += copy_metadata("transcribe-cpp") + copy_metadata("transcribe-cpp-native")
# pynput imports its backend by name at run time.
backend = {"win32": "_win32", "darwin": "_darwin"}.get(sys.platform, "_xorg")
hidden += [f"pynput.keyboard.{backend}", f"pynput.mouse.{backend}"]

a = Analysis(
    [str(ROOT / "packaging" / "subtle_core.py")],
    pathex=[str(ROOT)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["webview", "pystray", "tkinter"],  # the shell has the window and the tray
    # pynput is LGPL: kept as its .py files in _internal/pynput, which anyone may change or
    # replace in their copy, rather than compiled into the archive.
    module_collection_mode={"pynput": "py"},
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="subtle-core", console=True,
          icon=None, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="subtle-core", upx=False)

# The licences of all of the above, for the installer's THIRD-PARTY-NOTICES.txt (build-windows.sh).
sys.path.insert(0, SPECPATH)
import python_notices

python_notices.write(a, Path(DISTPATH) / "subtle-core" / "THIRD-PARTY-PYTHON.txt")
