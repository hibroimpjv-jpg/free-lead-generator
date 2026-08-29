"""Build LeadForge.exe - run:  python build_exe.py"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
DIST = ROOT / "dist"


def main() -> int:
    for folder in (ROOT / "build", DIST):
        shutil.rmtree(folder, ignore_errors=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--onefile",              # one downloadable file, no installer
        "--windowed",             # no console window behind the GUI
        "--name", "LeadForge",
        "--collect-all", "customtkinter",
        "--hidden-import", "PIL._tkinter_finder",
        "--exclude-module", "pandas",
        "--exclude-module", "numpy",
        "--exclude-module", "matplotlib",
        "--exclude-module", "playwright",
        "--exclude-module", "selenium",
        "--exclude-module", "pytest",
    ]
    icon = ROOT / "leadforge.ico"
    if icon.exists():
        cmd += ["--icon", str(icon)]
    cmd.append(str(ROOT / "main.py"))

    print(" ".join(cmd), flush=True)
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        return result.returncode

    exe = DIST / "LeadForge.exe"
    if exe.exists():
        print(f"\nBuilt: {exe}  ({exe.stat().st_size / 1_048_576:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
