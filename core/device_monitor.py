from __future__ import annotations

import re
import subprocess
import threading
from dataclasses import dataclass
from PySide6.QtCore import QThread, Signal

from core.binaries import Binaries

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MODEL_RE = re.compile(r"\bmodel:([^\s]+)")


@dataclass(frozen=True)
class DeviceInfo:
    serial: str
    transport: str  # "adb" | "fastboot"
    state: str      # "device" | "recovery" | "sideload" | "unauthorized" | "offline" | "fastboot"
    model: str = ""

    @property
    def label(self) -> str:
        suffix = f" ({self.model})" if self.model else ""
        return f"[{self.transport.upper()} · {self.state}]  {self.serial}{suffix}"


class DeviceMonitor(QThread):
    devices_updated = Signal(list)
    diagnostic_logged = Signal(str, str)  # (text, level: info|ok|warn|err)

    def __init__(self, binaries: Binaries, interval_sec: float = 1.5) -> None:
        super().__init__()
        self._bin = binaries
        self._interval = interval_sec
        self._running = True
        self._paused = False
        self._auto_enabled = True
        self._manual_once = False
        self._force_emit = False
        self._adb_server_started = False
        self._manual_diag = False
        self._wake = threading.Event()
        self._last_snapshot: list[DeviceInfo] = []

    def set_auto_enabled(self, enabled: bool) -> None:
        self._auto_enabled = enabled
        if enabled:
            self.trigger_refresh(manual=False)

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if not paused:
            self.trigger_refresh(manual=False)

    def trigger_refresh(self, manual: bool = False) -> None:
        if manual and self._paused:
            self.diagnostic_logged.emit(
                "[WARN] Device scan is paused while a foreground task is running.\n",
                "warn",
            )
            return
        if manual:
            self._manual_diag = True
            self._adb_server_started = False
        self._manual_once = True
        self._force_emit = True
        self._wake.set()

    def stop(self) -> None:
        self._running = False
        self._wake.set()

    def run(self) -> None:
        while self._running:
            should_scan = (not self._paused) and (self._auto_enabled or self._manual_once)
            if should_scan:
                self._manual_once = False
                is_manual = self._manual_diag
                self._manual_diag = False

                adb_devs, adb_err = self._poll_adb()
                if not self._running:
                    break
                fb_devs, fb_err = self._poll_fastboot()
                found = adb_devs + fb_devs

                if found != self._last_snapshot or self._force_emit:
                    self._last_snapshot = found
                    self._force_emit = False
                    self.devices_updated.emit(found)

                if is_manual:
                    if adb_err:
                        self.diagnostic_logged.emit(f"[ERROR] ADB scan: {adb_err}\n", "err")
                    if fb_err:
                        self.diagnostic_logged.emit(f"[ERROR] Fastboot scan: {fb_err}\n", "err")
                    self.diagnostic_logged.emit(
                        f"[INFO] Scan complete: {len(adb_devs)} ADB, {len(fb_devs)} Fastboot device(s).\n",
                        "ok" if found else "info",
                    )
                    if not found and not adb_err and not fb_err:
                        self.diagnostic_logged.emit(
                            "[INFO] Hint: No devices found. Check USB debugging authorization prompt on device, cable/MTP mode, or Windows Fastboot USB driver.\n",
                            "warn",
                        )

            self._wake.wait(self._interval)
            self._wake.clear()

    def _ensure_adb_server(self) -> tuple[bool, str]:
        if not self._bin.adb:
            return False, "adb binary not found (open Binaries / Setup to install)."
        try:
            proc = subprocess.run(
                [self._bin.adb, "start-server"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=NO_WINDOW,
                timeout=8.0,
            )
            if proc.returncode != 0:
                self._adb_server_started = False
                return False, f"adb start-server exited with code {proc.returncode}"
            self._adb_server_started = True
            return True, ""
        except subprocess.TimeoutExpired:
            self._adb_server_started = False
            return False, "adb start-server timed out after 8.0s"
        except (OSError, subprocess.SubprocessError) as exc:
            self._adb_server_started = False
            return False, f"adb start-server failed: {exc}"

    def _run_quick(self, cmd: list[str], timeout: float = 5.0) -> tuple[str, str | None]:
        try:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=NO_WINDOW,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
                return "", detail
            return proc.stdout, None
        except subprocess.TimeoutExpired:
            return "", f"timed out after {timeout:.1f}s"
        except (OSError, subprocess.SubprocessError) as exc:
            return "", str(exc)

    def _poll_adb(self) -> tuple[list[DeviceInfo], str | None]:
        if not self._bin.adb:
            return [], "adb binary not found"

        started_now = False
        if not self._adb_server_started:
            ok, err = self._ensure_adb_server()
            if not ok:
                return [], err
            started_now = True

        out, err = self._run_quick([self._bin.adb, "devices", "-l"], timeout=5.0)
        if err is not None and not started_now and self._running:
            self._adb_server_started = False
            ok, srv_err = self._ensure_adb_server()
            if not ok:
                return [], srv_err
            out, err = self._run_quick([self._bin.adb, "devices", "-l"], timeout=5.0)

        if err is not None:
            return [], f"adb devices -l failed: {err}"

        devices: list[DeviceInfo] = []
        for line in out.splitlines():
            line = line.strip()
            if not line or line.startswith("*") or line.startswith("List of devices"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            match = MODEL_RE.search(line)
            model = match.group(1) if match else ""
            devices.append(DeviceInfo(parts[0], "adb", parts[1], model))
        return devices, None

    def _poll_fastboot(self) -> tuple[list[DeviceInfo], str | None]:
        if not self._bin.fastboot:
            return [], "fastboot binary not found"
        out, err = self._run_quick([self._bin.fastboot, "devices"], timeout=5.0)
        if err is not None:
            return [], f"fastboot devices failed: {err}"

        devices: list[DeviceInfo] = []
        for line in out.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                devices.append(DeviceInfo(parts[0], "fastboot", parts[1]))
        return devices, None
