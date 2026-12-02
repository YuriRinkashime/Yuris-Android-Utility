from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from PySide6.QtCore import QThread, Signal

from core.binaries import BIN_DIR

USER_AGENT = "YurisAndroidUtility/3.1"
PLATFORM_TOOLS_WIN_URL = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
SCRCPY_LATEST_API = "https://api.github.com/repos/Genymobile/scrcpy/releases/latest"
SCRCPY_PINNED_TAG = "v5.0.1"
SCRCPY_PINNED_URL = "https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-win64-v5.0.1.zip"
SCRCPY_PINNED_SHA256 = "b12a2c4ee8be317422451fc7dcf8ee20a71b5ea7ef9ad73ddd825a25316227a5"
PAYLOAD_DUMPER_LATEST_API = "https://api.github.com/repos/ssut/payload-dumper-go/releases/latest"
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


def _fetch_latest_payload_dumper_win64() -> tuple[str, str, str]:
    req = urllib.request.Request(PAYLOAD_DUMPER_LATEST_API, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    tag = str(payload.get("tag_name", "latest"))
    assets = payload.get("assets", [])

    # Prefer baseline windows_amd64 archive over avx2 for broad CPU compatibility
    for allow_avx2 in (False, True):
        for asset in assets:
            name = str(asset.get("name", ""))
            low = name.lower()
            if "windows_amd64" in low and low.endswith((".tar.gz", ".zip")):
                if not allow_avx2 and "avx2" in low:
                    continue
                return tag, name, str(asset["browser_download_url"])
    raise RuntimeError("Could not find a Windows x64 asset in latest payload-dumper-go GitHub release.")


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


def _safe_extract_tool_binary(archive_path: Path, dest_dir: Path, exe_name: str) -> Path:
    """Extracts a single executable into dest_dir without deleting sibling tools."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()
    target = (dest_dir / exe_name).resolve()
    if not target.is_relative_to(dest_resolved):
        raise RuntimeError(f"Blocked unsafe target path: {target}")

    low_name = archive_path.name.lower()
    if low_name.endswith(".tar.gz") or low_name.endswith(".tgz"):
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                if Path(member.name).name.lower() == exe_name.lower():
                    src = tf.extractfile(member)
                    if src is None:
                        continue
                    with src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                    return target
    elif low_name.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                if Path(member.filename).name.lower() == exe_name.lower():
                    with zf.open(member, "r") as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                    return target
    else:
        raise RuntimeError(f"Unsupported archive format: {archive_path.name}")

    raise RuntimeError(f"Could not find {exe_name} inside {archive_path.name}.")


class BinaryDownloadWorker(QThread):
    status_changed = Signal(str)
    progress_changed = Signal(int)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        mode: str,
        install_pt: bool = True,
        install_scrcpy: bool = True,
        install_payload_dumper: bool = False,
    ) -> None:
        super().__init__()
        self._mode = mode  # "latest" | "pinned"
        self._install_pt = install_pt
        self._install_scrcpy = install_scrcpy
        self._install_payload_dumper = install_payload_dumper

    def _stop_running_adb(self) -> None:
        adb_exe = BIN_DIR / "platform-tools" / "adb.exe"
        if adb_exe.is_file():
            try:
                subprocess.run(
                    [str(adb_exe), "kill-server"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                    creationflags=NO_WINDOW,
                )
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
            if self._install_pt:
                self._stop_running_adb()
            BIN_DIR.mkdir(parents=True, exist_ok=True)
            summary: list[str] = []

            steps = sum((self._install_pt, self._install_scrcpy, self._install_payload_dumper))
            span = max(1, 95 // max(1, steps))
            pct_cursor = 0

            with tempfile.TemporaryDirectory(prefix="yau_dl_") as tmp:
                tmp_dir = Path(tmp)

                if self._install_pt:
                    self.status_changed.emit("Downloading Google Platform-Tools (Windows)...")
                    pt_zip = tmp_dir / "platform-tools.zip"
                    self._download(PLATFORM_TOOLS_WIN_URL, pt_zip, "Platform-Tools", pct_cursor, span)
                    self.status_changed.emit("Extracting Platform-Tools into bin/platform-tools/...")
                    _safe_extract_flat(pt_zip, BIN_DIR / "platform-tools")
                    summary.append("Platform-Tools (Official Latest)")
                    pct_cursor += span

                if self._install_scrcpy:
                    if self._mode == "pinned":
                        tag, url, expected_sha = SCRCPY_PINNED_TAG, SCRCPY_PINNED_URL, SCRCPY_PINNED_SHA256
                    else:
                        self.status_changed.emit("Checking latest scrcpy release on GitHub...")
                        tag, url = _fetch_latest_scrcpy_win64()
                        expected_sha = ""

                    sc_zip = tmp_dir / f"scrcpy-{tag}.zip"
                    self._download(url, sc_zip, f"scrcpy {tag}", pct_cursor, span)
                    if expected_sha:
                        self.status_changed.emit("Verifying SHA-256 checksum...")
                        self._verify_sha256(sc_zip, expected_sha)
                    self.status_changed.emit(f"Extracting scrcpy {tag} into bin/scrcpy/...")
                    _safe_extract_flat(sc_zip, BIN_DIR / "scrcpy")
                    summary.append(f"scrcpy {tag}")
                    pct_cursor += span

                if self._install_payload_dumper:
                    self.status_changed.emit("Checking latest payload-dumper-go release on GitHub...")
                    tag, asset_name, url = _fetch_latest_payload_dumper_win64()
                    pd_archive = tmp_dir / asset_name
                    self._download(url, pd_archive, f"payload-dumper-go {tag}", pct_cursor, span)
                    self.status_changed.emit(f"Extracting payload-dumper-go {tag} into bin/tools/...")
                    _safe_extract_tool_binary(pd_archive, BIN_DIR / "tools", "payload-dumper-go.exe")
                    summary.append(f"payload-dumper-go {tag}")

            self.progress_changed.emit(100)
            self.finished_ok.emit("Installed: " + ", ".join(summary))
        except Exception as exc:
            self.failed.emit(str(exc))
