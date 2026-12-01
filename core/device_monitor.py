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

    def __init__(self, binaries: Binaries, interval_sec: float = 1.5) -> None:
        super().__init__()
        self._bin = binaries
        self._interval = interval_sec
        self._running = True
        self._paused = False
        self._auto_enabled = True
        self._manual_once = False
        self._force_emit = False
        self._wake = threading.Event()
        self._last_snapshot: list[DeviceInfo] = []

    def set_auto_enabled(self, enabled: bool) -> None:
        self._auto_enabled = enabled
        if enabled:
            self.trigger_refresh()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if not paused and self._auto_enabled:
            self.trigger_refresh()

    def trigger_refresh(self) -> None:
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
                found = self._poll_adb() + self._poll_fastboot()
                if found != self._last_snapshot or self._force_emit:
                    self._last_snapshot = found
                    self._force_emit = False
                    self.devices_updated.emit(found)
            self._wake.wait(self._interval)
            self._wake.clear()

    def _run_quick(self, cmd: list[str]) -> str:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=3.0,
                creationflags=NO_WINDOW,
            )
            return proc.stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def _poll_adb(self) -> list[DeviceInfo]:
        if not self._bin.adb:
            return []
        out = self._run_quick([self._bin.adb, "devices", "-l"])
        devices: list[DeviceInfo] = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            match = MODEL_RE.search(line)
            model = match.group(1) if match else ""
            devices.append(DeviceInfo(parts[0], "adb", parts[1], model))
        return devices

    def _poll_fastboot(self) -> list[DeviceInfo]:
        if not self._bin.fastboot:
            return []
        out = self._run_quick([self._bin.fastboot, "devices"])
        devices: list[DeviceInfo] = []
        for line in out.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                devices.append(DeviceInfo(parts[0], "fastboot", parts[1]))
        return devices