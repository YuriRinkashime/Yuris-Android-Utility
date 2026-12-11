from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from PySide6.QtCore import QProcessEnvironment

APP_VERSION = "3.3.0"
IS_FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR)) if IS_FROZEN else APP_DIR
BASE_DIR = APP_DIR
BIN_DIR = BASE_DIR / "bin"
EXT = ".exe" if os.name == "nt" else ""


def format_cmd(exe_name: str, args: list[str]) -> str:
    parts = [exe_name, *args]
    if os.name == "nt":
        return subprocess.list2cmdline(parts)
    return shlex.join(parts)


def split_cli_args(raw: str) -> list[str]:
    """Splits a CLI string safely without eating Windows backslashes."""
    tokens = shlex.split(raw, posix=(os.name != "nt"))
    if os.name == "nt":
        cleaned: list[str] = []
        for tok in tokens:
            if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
                cleaned.append(tok[1:-1])
            else:
                cleaned.append(tok)
        return cleaned
    return tokens


def _resolve(rel_path: Path, fallback_cmd: str) -> str | None:
    if rel_path.is_file():
        return str(rel_path)
    fallback = shutil.which(fallback_cmd)
    return str(Path(fallback).absolute()) if fallback else None


class Binaries:
    def __init__(self, bin_dir: Path | None = None) -> None:
        if bin_dir is None:
            from core.settings import Settings

            bin_dir = Path(Settings.load().binaries_dir or BIN_DIR)
        self.adb: str | None = None
        self.fastboot: str | None = None
        self.scrcpy: str | None = None
        self.payload_dumper: str | None = None
        self.magiskboot: str | None = None
        self.set_bin_dir(bin_dir)

    def set_bin_dir(self, path: Path) -> None:
        self.bin_dir = (APP_DIR / path.expanduser()).absolute()
        self.platform_tools_dir = self.bin_dir / "platform-tools"
        self.scrcpy_dir = self.bin_dir / "scrcpy"
        self.tools_dir = self.bin_dir / "tools"
        self.refresh()

    def refresh(self) -> None:
        self.adb = _resolve(self.platform_tools_dir / f"adb{EXT}", "adb")
        self.fastboot = _resolve(self.platform_tools_dir / f"fastboot{EXT}", "fastboot")
        self.scrcpy = _resolve(self.scrcpy_dir / f"scrcpy{EXT}", "scrcpy")
        self.payload_dumper = _resolve(self.tools_dir / f"payload-dumper-go{EXT}", "payload-dumper-go")
        self.magiskboot = _resolve(self.tools_dir / f"magiskboot{EXT}", "magiskboot")

    def has_local_bundles(self) -> bool:
        return (
            (self.platform_tools_dir / f"adb{EXT}").is_file()
            and (self.platform_tools_dir / f"fastboot{EXT}").is_file()
            and (self.scrcpy_dir / f"scrcpy{EXT}").is_file()
        )

    def missing(self) -> list[str]:
        return [name for name in ("adb", "fastboot", "scrcpy") if not getattr(self, name)]

    def extra_path_entries(self) -> list[str]:
        entries: list[str] = []
        for folder in (self.platform_tools_dir, self.scrcpy_dir, self.tools_dir):
            if folder.is_dir():
                entries.append(str(folder))
        return entries

    def process_env(self) -> QProcessEnvironment:
        env = QProcessEnvironment.systemEnvironment()
        if self.adb:
            env.insert("ADB", self.adb)
        extra = self.extra_path_entries()
        if extra:
            current = env.value("PATH", "")
            env.insert("PATH", os.pathsep.join([*extra, current]))
        return env

    def terminal_env(self) -> dict[str, str]:
        env = os.environ.copy()
        if self.adb:
            env["ADB"] = self.adb
        extra = self.extra_path_entries()
        if extra:
            env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])
        return env
