from __future__ import annotations

import re
import subprocess
from ipaddress import IPv4Address

from PySide6.QtCore import QThread, Signal

from core.device_monitor import NO_WINDOW, DeviceInfo
from core.settings import WirelessDevice

ADB_PORT = 5555


def is_usb(device: DeviceInfo) -> bool:
    return (device.transport == "adb" and ":" not in device.serial
            and not device.serial.startswith("emulator-") and "._adb-" not in device.serial)


def _wifi_ipv4(output: str, pattern: str) -> str | None:
    for candidate in re.findall(pattern, output, flags=re.MULTILINE):
        try:
            address = IPv4Address(candidate)
        except ValueError:
            continue
        if not (address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast):
            return str(address)
    return None


class WirelessWorker(QThread):
    completed = Signal(str, object)
    failed = Signal(str)

    def __init__(self, adb: str, device: DeviceInfo | WirelessDevice, parent=None) -> None:
        super().__init__(parent)
        self._adb = adb
        self._device = device

    def _run_adb(self, *args: str) -> str:
        if self.isInterruptionRequested():
            raise ValueError("Wireless connection cancelled.")
        result = subprocess.run([self._adb, *args], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf-8", errors="replace", timeout=6, creationflags=NO_WINDOW)
        output = result.stdout.strip()
        if result.returncode:
            raise ValueError(output or f"ADB exited with code {result.returncode}.")
        return output

    def _connect(self, endpoint: str) -> None:
        output = self._run_adb("connect", endpoint)
        if not any(output.lower().startswith(prefix + endpoint)
                   for prefix in ("connected to ", "already connected to ")):
            raise ValueError(output or f"Could not connect to {endpoint}.")
        self._require_online(endpoint)

    def _require_online(self, serial: str) -> None:
        if self._run_adb("-s", serial, "get-state") != "device":
            raise ValueError(f"{serial} is not an authorized, online Android device.")

    def _handoff(self, device: DeviceInfo) -> WirelessDevice:
        selector = ("-s", device.serial)
        self._run_adb(*selector, "wait-for-usb-device")
        self._require_online(device.serial)
        try:
            addresses = self._run_adb(*selector, "shell", "ip", "-f", "inet", "addr", "show", "wlan0")
        except ValueError:
            addresses = ""
        ip = _wifi_ipv4(addresses, r"\binet\s+([\d.]+)/")
        if ip is None:
            routes = self._run_adb(*selector, "shell", "ip", "route")
            ip = _wifi_ipv4(routes, r"^[^\r\n]*\bdev\s+wlan\d+\b[^\r\n]*\bsrc\s+([\d.]+)")
        if ip is None:
            raise ValueError("Could not find a Wi-Fi IPv4 address. Connect the phone to the same Wi-Fi network.")
        saved = WirelessDevice((device.model or device.serial).replace("_", " "), ip, ADB_PORT, device.serial)
        self._run_adb(*selector, "tcpip", str(ADB_PORT))
        self.msleep(1500)
        self._connect(saved.endpoint)
        return saved

    def run(self) -> None:
        try:
            device = self._device
            if isinstance(device, WirelessDevice):
                self._connect(device.endpoint)
                self.completed.emit(device.endpoint, None)
            elif is_usb(device):
                saved = self._handoff(device)
                self.completed.emit(saved.endpoint, saved)
            else:
                self._require_online(device.serial)
                self.completed.emit(device.serial, None)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.failed.emit(str(exc))
