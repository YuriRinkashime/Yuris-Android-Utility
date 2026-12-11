from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from ipaddress import IPv4Address

from PySide6.QtCore import QThread, Signal

from core.device_monitor import NO_WINDOW, DeviceInfo
from core.settings import WirelessDevice

ADB_PORT = 5555
TLS_SERVICE = "_adb-tls-connect._tcp"
WIFI_ROUTE = r"\bdev\s+(?:s?wlan|wifi|wlp)[\w.-]*\s+[^\r\n]*?\bsrc\s+([\d.]+)"


@dataclass(frozen=True)
class MdnsDevice:
    instance: str
    ip: str
    port: int

    @property
    def endpoint(self) -> str:
        return f"{self.ip}:{self.port}"

    @property
    def selector(self) -> str:
        return f"{self.instance}.{TLS_SERVICE}"


def parse_mdns_services(output: str) -> list[MdnsDevice]:
    devices = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) != 3 or fields[1].rstrip(".") != TLS_SERVICE:
            continue
        instance, _, address = fields
        ip, _, port = address.rpartition(":")
        try:
            ip = str(IPv4Address(ip))
            number = int(port)
        except ValueError:
            continue
        if 1 <= number <= 65535:
            device = MdnsDevice(instance, ip, number)
            devices[device.endpoint] = device
    return list(devices.values())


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
    discovered = Signal(list)
    failed = Signal(str)

    def __init__(self, adb: str, device: DeviceInfo | WirelessDevice | MdnsDevice | None, parent=None) -> None:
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

    def _wifi_address(self, selector: tuple[str, str]) -> str:
        for args, pattern in (
            (("ip", "-f", "inet", "addr", "show", "wlan0"), r"\binet\s+([\d.]+)/"),
            (("ip", "route", "get", "1.1.1.1"), WIFI_ROUTE),
            (("ip", "route"), WIFI_ROUTE),
        ):
            try:
                output = self._run_adb(*selector, "shell", *args)
            except ValueError:
                continue
            if address := _wifi_ipv4(output, pattern):
                return address
        raise ValueError("Could not find a Wi-Fi IPv4 address. Connect the phone to the same Wi-Fi network.")

    def _handoff(self, device: DeviceInfo) -> WirelessDevice:
        selector = ("-s", device.serial)
        self._run_adb(*selector, "wait-for-usb-device")
        self._require_online(device.serial)
        ip = self._wifi_address(selector)
        saved = WirelessDevice((device.model or device.serial).replace("_", " "), ip, ADB_PORT, device.serial)
        self._run_adb(*selector, "tcpip", str(ADB_PORT))
        self.msleep(1500)
        self._connect(saved.endpoint)
        return saved

    def _connect_mdns(self, device: MdnsDevice) -> None:
        selector = device.selector
        try:
            # ADB may have already connected to a paired device by its service name.
            self._require_online(selector)
        except ValueError:
            selector = device.endpoint
            self._connect(selector)
        serial = self._run_adb("-s", selector, "shell", "getprop", "ro.serialno")
        model = self._run_adb("-s", selector, "shell", "getprop", "ro.product.model")
        self.completed.emit(selector, WirelessDevice(
            model or device.instance, device.ip, device.port, serial or device.instance,
        ))

    def run(self) -> None:
        try:
            device = self._device
            if device is None:
                self.discovered.emit(parse_mdns_services(self._run_adb("mdns", "services")))
            elif isinstance(device, MdnsDevice):
                self._connect_mdns(device)
            elif isinstance(device, WirelessDevice):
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
