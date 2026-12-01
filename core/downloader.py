from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from PySide6.QtCore import QThread, Signal

from core.binaries import BIN_DIR

USER_AGENT = "YurisAndroidUtility/3.0"
PLATFORM_TOOLS_WIN_URL = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
SCRCPY_LATEST_API = "https://api.github.com/repos/Genymobile/scrcpy/releases/latest"
SCRCPY_PINNED_TAG = "v5.0.1"
SCRCPY_PINNED_URL = "https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-win64-v5.0.1.zip"
SCRCPY_PINNED_SHA256 = "b12a2c4ee8be317422451fc7dcf8ee20a71b5ea7ef9ad73ddd825a25316227a5"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _fetch_latest_scrcpy_win64() -> tuple[str, str]:
    req = urllib.request.Request(SCRCPY_LATEST_API, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    tag = str(payload.get("tag_name", "latest"))
    for asset in payload.get("assets", []):
        name = str(asset.get("name", ""))
        if name.startswith("scrcpy-win64-") and name.endswith(".zip"):
            return tag, str(asset["browser_download_url"])
    raise RuntimeError("Could not find scrcpy-win64-*.zip in latest GitHub release.")


def _safe_extract_flat(zip_path: Path, dest_dir: Path) -> None:
    """Extracts a ZIP safely into dest_dir, stripping a single top-level wrapper folder."""
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()

    with zipfile.ZipFile(zip_path, "r") as zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        top_levels = {Path(m.filename).parts[0] for m in members if Path(m.filename).parts}
        strip_prefix = len(top_levels) == 1

        for member in members:
            parts = Path(member.filename).parts
            rel_parts = parts[1:] if (strip_prefix and len(parts) > 1) else parts
            if not rel_parts:
                continue
            target = (dest_dir / Path(*rel_parts)).resolve()
            if not target.is_relative_to(dest_resolved):
                raise RuntimeError(f"Blocked unsafe ZIP entry: {member.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)


class BinaryDownloadWorker(QThread):
    status_changed = Signal(str)
    progress_changed = Signal(int)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, mode: str, install_pt: bool = True, install_scrcpy: bool = True) -> None:
        super().__init__()
        self._mode = mode  # "latest" | "pinned"
        self._install_pt = install_pt
        self._install_scrcpy = install_scrcpy

    def _stop_running_adb(self) -> None:
        adb_exe = BIN_DIR / "platform-tools" / "adb.exe"
        if adb_exe.is_file():
            try:
                subprocess.run([str(adb_exe), "kill-server"], timeout=3, creationflags=NO_WINDOW)
            except (OSError, subprocess.SubprocessError):
                pass

    def _download(self, url: str, dest: Path, label: str, base_pct: int, span_pct: int) -> None:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp, dest.open("wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = base_pct + int((downloaded / total) * span_pct)
                    self.progress_changed.emit(min(pct, 99))
                    mb_done = downloaded / (1024 * 1024)
                    mb_tot = total / (1024 * 1024)
                    self.status_changed.emit(f"Downloading {label}... {mb_done:.1f} / {mb_tot:.1f} MB")

    def _verify_sha256(self, file_path: Path, expected: str) -> None:
        h = hashlib.sha256()
        with file_path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(131072), b""):
                h.update(chunk)
        actual = h.hexdigest().lower()
        if actual != expected.lower():
            raise RuntimeError(f"SHA-256 mismatch for {file_path.name}.")

    def run(self) -> None:
        try:
            self._stop_running_adb()
            BIN_DIR.mkdir(parents=True, exist_ok=True)
            summary: list[str] = []

            with tempfile.TemporaryDirectory(prefix="yau_dl_") as tmp:
                tmp_dir = Path(tmp)

                if self._install_pt:
                    self.status_changed.emit("Downloading Google Platform-Tools (Windows)...")
                    pt_zip = tmp_dir / "platform-tools.zip"
                    self._download(PLATFORM_TOOLS_WIN_URL, pt_zip, "Platform-Tools", 0, 45)
                    self.status_changed.emit("Extracting Platform-Tools into bin/platform-tools/...")
                    _safe_extract_flat(pt_zip, BIN_DIR / "platform-tools")
                    summary.append("Platform-Tools (Official Latest)")

                if self._install_scrcpy:
                    if self._mode == "pinned":
                        tag, url, expected_sha = SCRCPY_PINNED_TAG, SCRCPY_PINNED_URL, SCRCPY_PINNED_SHA256
                    else:
                        self.status_changed.emit("Checking latest scrcpy release on GitHub...")
                        tag, url = _fetch_latest_scrcpy_win64()
                        expected_sha = ""

                    sc_zip = tmp_dir / f"scrcpy-{tag}.zip"
                    self._download(url, sc_zip, f"scrcpy {tag}", 50, 42)
                    if expected_sha:
                        self.status_changed.emit("Verifying SHA-256 checksum...")
                        self._verify_sha256(sc_zip, expected_sha)
                    self.status_changed.emit(f"Extracting scrcpy {tag} into bin/scrcpy/...")
                    _safe_extract_flat(sc_zip, BIN_DIR / "scrcpy")
                    summary.append(f"scrcpy {tag}")

            self.progress_changed.emit(100)
            self.finished_ok.emit("Installed: " + ", ".join(summary))
        except Exception as exc:
            self.failed.emit(str(exc))