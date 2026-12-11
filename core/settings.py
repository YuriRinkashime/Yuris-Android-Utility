from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, replace
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import NamedTemporaryFile

from core.binaries import APP_DIR

SETTINGS_PATH = APP_DIR / "settings.json"


@dataclass(frozen=True)
class WirelessDevice:
    name: str
    ip: str
    port: int
    serial: str

    @property
    def endpoint(self) -> str:
        return f"{self.ip}:{self.port}"

    @classmethod
    def from_json(cls, data: object) -> WirelessDevice | None:
        if not isinstance(data, dict):
            return None
        name, ip, port, serial = (data.get(key) for key in ("name", "ip", "port", "serial"))
        if not all(isinstance(value, str) and value.strip() for value in (name, ip, serial)):
            return None
        if type(port) is not int or not 1 <= port <= 65535:
            return None
        try:
            return cls(name, str(IPv4Address(ip)), port, serial)
        except ValueError:
            return None


@dataclass
class Settings:
    auto_check_updates: bool = True
    skipped_version: str = ""
    console_collapsed: bool = False
    wireless_devices: list[WirelessDevice] = field(default_factory=list)
    auto_scrcpy_enabled: bool = False
    scrcpy_last_preset: str = "balanced"
    binaries_dir: str = ""
    setup_completed: bool = False
    _path: Path = field(default=SETTINGS_PATH, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.wireless_devices = self._unique_devices(self.wireless_devices)

    @staticmethod
    def _unique_devices(devices) -> list[WirelessDevice]:
        return list({device.serial: device for device in devices}.values())

    @classmethod
    def load(cls, path: Path = SETTINGS_PATH) -> Settings:
        settings = cls(_path=path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return settings
        if not isinstance(data, dict):
            return settings
        for key in ("auto_check_updates", "skipped_version", "console_collapsed",
                    "auto_scrcpy_enabled", "scrcpy_last_preset", "binaries_dir", "setup_completed"):
            value = data.get(key)
            if type(value) is type(getattr(settings, key)):
                setattr(settings, key, value)
        if isinstance(data.get("wireless_devices"), list):
            devices = (WirelessDevice.from_json(item) for item in data["wireless_devices"])
            settings.wireless_devices = cls._unique_devices(item for item in devices if item is not None)
        return settings

    def remember_wireless(self, device: WirelessDevice) -> None:
        by_serial = {
            saved.serial: saved for saved in self.wireless_devices
            if saved.serial == device.serial or saved.endpoint != device.endpoint
        }
        by_serial[device.serial] = device
        self.update(wireless_devices=list(by_serial.values()))

    def update(self, **changes: object) -> None:
        updated = replace(self, **changes)
        updated.save()
        for key in changes:
            setattr(self, key, getattr(updated, key))

    def save(self) -> None:
        data = asdict(self)
        del data["_path"]
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self._path.parent,
                                    prefix=".settings-", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
            os.replace(temporary, self._path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
