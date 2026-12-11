from __future__ import annotations

import hashlib
import io
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication, QAbstractButton, QCheckBox, QRadioButton, QTabWidget

from core import downloader, updater
from core.binaries import Binaries
from core.settings import Settings
from main import MainWindow
from ui import update_dialog
from ui.common import DARK_QSS
from ui.setup_wizard import SetupWizard


class Response(io.BytesIO):
    def __init__(self, payload: bytes) -> None:
        super().__init__(payload)
        self.headers = {"Content-Length": str(len(payload))}


def archive(*entries: str) -> bytes:
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as zipped:
        for entry in entries:
            zipped.writestr(entry, b"test fixture")
    return payload.getvalue()


class WizardSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(DARK_QSS)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = Settings.load(self.root / "settings.json")

    def wait_until(self, predicate) -> None:
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Qt state did not reach the expected condition.")

    def assert_labels(self, widget) -> None:
        for button in widget.findChildren(QAbstractButton):
            self.assertNotIn("&", button.text())
        for tabs in widget.findChildren(QTabWidget):
            for index in range(tabs.count()):
                self.assertNotIn("&", tabs.tabText(index))

    def test_setup_installs_to_custom_folder_and_reloads(self) -> None:
        target = self.root / "Custom Android tools"
        tools = target / "tools"
        tools.mkdir(parents=True)
        magiskboot = tools / "magiskboot.exe"
        magiskboot.touch()
        bins = Binaries(self.root / "original")
        wizard = SetupWizard(self.settings, bins)
        self.addCleanup(wizard.close)
        wizard.show()
        self.assert_labels(wizard)
        self.assertEqual(wizard.stack.currentIndex(), 0)
        wizard._next.click()
        self.assertEqual(wizard.stack.currentIndex(), 1)
        wizard._location.setText(str(target))
        self.wait_until(wizard._next.isEnabled)
        self.assertIn(str(tools), wizard._preview.text())
        wizard._next.click()
        self.assertEqual(wizard.stack.currentIndex(), 2)
        wizard._back.click()
        self.assertEqual(wizard.stack.currentIndex(), 1)
        wizard._next.click()
        for checkbox in (wizard._platform, wizard._scrcpy, wizard._payload):
            checkbox.setChecked(True)
        scrcpy = archive("scrcpy/scrcpy.exe", "scrcpy/scrcpy-server")
        responses = {
            downloader.PLATFORM_TOOLS_WIN_URL: archive("platform-tools/adb.exe", "platform-tools/fastboot.exe"),
            downloader.SCRCPY_PINNED_URL: scrcpy,
            "https://example.invalid/payload.zip": archive("payload-dumper-go.exe"),
        }
        with (
            patch.object(downloader, "SCRCPY_PINNED_SHA256", hashlib.sha256(scrcpy).hexdigest()),
            patch.object(downloader, "_fetch_latest_payload_dumper_win64",
                         return_value=("v1.0.0", "payload.zip", "https://example.invalid/payload.zip")),
            patch.object(downloader.urllib.request, "urlopen",
                         side_effect=lambda request, **_: Response(responses[request.full_url])),
        ):
            wizard._next.click()
            self.assertEqual(wizard.stack.currentIndex(), 3)
            self.assertFalse(wizard._back.isEnabled())
            self.assertFalse(wizard._skip.isEnabled())
            wizard.reject()
            self.assertTrue(wizard.isVisible())
            self.wait_until(lambda: wizard._worker is None)
        self.assertEqual(wizard.stack.currentIndex(), 4, wizard._error.text())
        self.assertEqual(wizard._log.count(), 9)
        self.assertIn(str(target / "platform-tools" / "adb.exe"), wizard._summary.text())
        self.assertTrue(magiskboot.is_file())
        wizard._next.click()
        saved = Settings.load(self.root / "settings.json")
        self.assertTrue(saved.setup_completed)
        self.assertEqual(saved.binaries_dir, str(target))
        self.assertEqual(bins.bin_dir, target)
        with patch.object(Settings, "load", return_value=saved):
            reloaded = Binaries()
        self.assertFalse(reloaded.missing())
        self.assertEqual(reloaded.scrcpy, str(target / "scrcpy" / "scrcpy.exe"))

    def test_setup_detects_unwritable_file_and_skip_does_not_persist(self) -> None:
        blocker = self.root / "file"
        blocker.touch()
        wizard = SetupWizard(self.settings, Binaries(self.root / "bin"))
        self.addCleanup(wizard.close)
        wizard.show()
        wizard._next.click()
        wizard._location.setText(str(blocker / "subfolder"))
        self.wait_until(lambda: "Cannot write" in wizard._writability.text())
        self.assertFalse(wizard._next.isEnabled())
        wizard._skip.click()
        self.assertFalse(self.settings.setup_completed)
        self.assertFalse((self.root / "settings.json").exists())

    def test_updater_source_and_frozen(self) -> None:
        payload = b"test executable"
        asset = updater.Asset("test-win64.exe", "asset", len(payload))
        checksum = f"{hashlib.sha256(payload).hexdigest()}  {asset.name}\n".encode()
        sums = updater.Asset("SHA256SUMS.txt", "checksum", len(checksum))
        release = updater.Release("v3.4.0", "https://example.invalid", "# Heading\n\n**Bold**", asset, sums,
                                  "2026-12-11T03:00:00Z")
        for frozen in (False, True):
            with (
                self.subTest(frozen=frozen),
                patch.object(update_dialog, "IS_FROZEN", frozen),
                patch.object(updater, "IS_FROZEN", frozen),
                patch.object(updater, "_request", side_effect=lambda url: Response(payload if url == "asset" else checksum)),
                patch.object(updater, "_run_self_check") as self_check,
                patch.object(update_dialog, "launch_installer") as launch,
                patch.object(update_dialog.QFileDialog, "getExistingDirectory", return_value=str(self.root)),
            ):
                wizard = update_dialog.UpdateWizard(self.settings, release)
                self.addCleanup(wizard.close)
                wizard.show()
                self.assert_labels(wizard)
                self.assertEqual(wizard.stack.currentIndex(), 0)
                self.assertEqual(wizard._notes.toPlainText(), "Heading\nBold")
                self.assertIn("font-weight:700", wizard._notes.toHtml())
                next(button for button in wizard.findChildren(QAbstractButton) if button.text() == "Next").click()
                self.assertEqual(wizard.stack.currentIndex(), 1)
                action = "Update Now" if frozen else "Download Latest .exe to Folder..."
                next(button for button in wizard.findChildren(QAbstractButton) if button.text() == action).click()
                self.assertEqual(wizard.stack.currentIndex(), 2)
                self.wait_until(lambda: wizard._worker is None)
                self.assertEqual(wizard.stack.currentIndex(), 3, wizard._error.text())
                self.assertIn("SHA-256 verified", wizard._ready_status.text())
                if frozen:
                    self_check.assert_called_once_with(wizard._ready_path)
                    wizard._apply_update()
                    launch.assert_called_once_with(wizard._ready_path)
                    wizard._ready_path.unlink()
                    wizard._ready_path.parent.rmdir()
                else:
                    self.assertEqual((self.root / asset.name).read_bytes(), payload)
                    self_check.assert_not_called()
                    launch.assert_not_called()
                    wizard.reject()

    def test_dark_indicators_change_pixels_and_show_light_mark(self) -> None:
        for widget_type in (QRadioButton, QCheckBox):
            with self.subTest(widget=widget_type.__name__):
                button = widget_type("Indicator")
                button.setAutoExclusive(False)
                button.resize(150, 32)
                button.show()
                self.app.processEvents()
                unchecked = button.grab().toImage().copy(0, 0, 20, 32)
                button.setChecked(True)
                self.app.processEvents()
                checked = button.grab().toImage().copy(0, 0, 20, 32)
                self.assertNotEqual(unchecked, checked)

                def light_pixels(image) -> int:
                    return sum(min(image.pixelColor(x, y).getRgb()[:3]) > 205
                               for y in range(image.height()) for x in range(2, 16))

                self.assertGreater(light_pixels(checked), light_pixels(unchecked) + 10)
                button.close()

    def test_main_window_launch(self) -> None:
        window = MainWindow(start_background_tasks=False)
        self.addCleanup(window.close)
        window.show()
        self.app.processEvents()
        self.assertTrue(window.isVisible())
        self.assertIn("v3.3.0", window.windowTitle())
        self.assert_labels(window)


if __name__ == "__main__":
    unittest.main()
