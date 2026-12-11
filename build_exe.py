from __future__ import annotations

import argparse
import hashlib
import platform
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from core.binaries import APP_VERSION

ROOT = Path(__file__).resolve().parent
EXCLUDED_QT_MODULES = (
    "QtWebEngine", "QtWebEngineCore", "QtWebEngineQuick", "QtWebEngineWidgets",
    "Qt3DAnimation", "Qt3DCore", "Qt3DExtras", "Qt3DInput", "Qt3DLogic", "Qt3DRender",
    "QtQuick", "QtQuick3D", "QtQuickControls2", "QtQuickTest", "QtQuickWidgets",
    "QtQml", "QtQmlIntegration", "QtMultimedia", "QtMultimediaWidgets",
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a portable Windows x64 executable.")
    parser.add_argument("--portable", action="store_true", help="Also package the executable and license as a ZIP.")
    options = parser.parse_args()
    if sys.platform != "win32" or platform.machine().upper() not in ("AMD64", "X86_64") or sys.maxsize <= 2**32:
        parser.error("Build with 64-bit x86 Python on Windows.")

    dist = ROOT / "dist"
    work = ROOT / "build"
    name = f"YurisAndroidUtility-v{APP_VERSION}-win64"
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", name, "--icon", str(ROOT / "assets" / "app_icon.ico"),
        "--add-data", f"{ROOT / 'assets' / 'app_icon.png'}:assets",
        "--add-data", f"{ROOT / 'assets' / 'checkbox-check.png'}:assets",
        "--distpath", str(dist), "--workpath", str(work), "--specpath", str(work),
    ]
    for module in EXCLUDED_QT_MODULES:
        command.extend(["--exclude-module", f"PySide6.{module}"])
    subprocess.run([*command, "main.py"], cwd=ROOT, check=True)
    executable = dist / f"{name}.exe"
    artifacts = [executable]
    if options.portable:
        archive = dist / f"{name}-portable.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
            package.write(executable, executable.name)
            package.write(ROOT / "LICENSE", "LICENSE")
        artifacts.append(archive)
    checksums = []
    for artifact in artifacts:
        with artifact.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        checksums.append(f"{digest}  {artifact.name}\n")
    (dist / "SHA256SUMS.txt").write_text("".join(checksums), encoding="ascii", newline="\n")


if __name__ == "__main__":
    main()
