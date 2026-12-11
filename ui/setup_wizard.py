from __future__ import annotations

from os.path import abspath
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QProgressBar, QRadioButton,
)

from core.binaries import APP_VERSION, BIN_DIR, RESOURCE_DIR, Binaries
from core.downloader import SCRCPY_PINNED_TAG, BinaryDownloadWorker, check_directory_writable
from core.settings import Settings
from ui.common import Card
from ui.wizard import StepDialog, wizard_button, wizard_label


class ProfileOption(QRadioButton):
    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)


class SetupWizard(StepDialog):
    def __init__(self, settings: Settings, binaries: Binaries, parent=None) -> None:
        super().__init__("Binaries / Setup", ("Welcome", "Location", "Components", "Install", "Complete"), parent)
        self.resize(720, 595)
        self._settings = settings
        self._binaries = binaries
        self._target = binaries.bin_dir
        self._worker: BinaryDownloadWorker | None = None
        self._installed = False
        self.updated = False

        welcome = self.page(f"Yuri's Android Utility v{APP_VERSION}")
        icon = QLabel()
        icon.setPixmap(QIcon(str(RESOURCE_DIR / "assets" / "app_icon.png")).pixmap(64, 64))
        welcome.insertWidget(0, icon, alignment=Qt.AlignmentFlag.AlignLeft)
        welcome.addWidget(wizard_label(
            "Set up adb and fastboot for Android device management, scrcpy for screen mirroring, "
            "and optional payload-dumper-go for extracting OTA payload.bin files."
        ))
        detected = Card("Existing binaries")
        detected.body.addWidget(wizard_label(self._path_summary(binaries), selectable=True))
        welcome.addWidget(detected)
        welcome.addStretch()

        location = self.page("Choose an install location")
        self._location = QLineEdit(str(self._target))
        self._location.setAccessibleName("Binaries directory")
        location.addWidget(self._location)
        paths = QHBoxLayout()
        paths.addWidget(wizard_button("Browse Folder...", self._browse))
        paths.addWidget(wizard_button("Use Portable Default", lambda: self._location.setText(str(BIN_DIR))))
        paths.addStretch()
        location.addLayout(paths)
        preview = Card("Destination preview")
        self._preview = wizard_label(selectable=True)
        preview.body.addWidget(self._preview)
        location.addWidget(preview)
        self._writability = wizard_label()
        location.addWidget(self._writability)
        location.addStretch()

        components = self.page("Choose a profile and components")
        self._pinned = ProfileOption(
            f"Pinned Tested Build (Recommended)\nGoogle Platform-Tools Latest + scrcpy {SCRCPY_PINNED_TAG} · SHA-256 verified"
        )
        self._latest = ProfileOption("Latest Official\nGoogle Platform-Tools Latest + latest scrcpy from GitHub Releases")
        self._pinned.setChecked(True)
        for option in (self._pinned, self._latest):
            option.setObjectName("ProfileOption")
            option.setCursor(Qt.CursorShape.PointingHandCursor)
            components.addWidget(option)
        self._platform = QCheckBox("Android Platform-Tools (adb + fastboot)")
        self._scrcpy = QCheckBox("scrcpy")
        self._payload = QCheckBox("payload-dumper-go (Optional — OTA payload.bin extractor)")
        self._component_target = None
        for checkbox in (self._platform, self._scrcpy, self._payload):
            checkbox.toggled.connect(self._component_choices_changed)
            components.addWidget(checkbox)
        components.addStretch()

        install = self.page("Downloading and extracting")
        self._install_target = wizard_label(selectable=True)
        self._status = wizard_label()
        self._progress = QProgressBar()
        self._log = QListWidget()
        self._log.setAccessibleName("Completed installation steps")
        install.addWidget(self._install_target)
        install.addWidget(self._status)
        install.addWidget(self._progress)
        install.addWidget(self._log, 1)

        complete = self.page("Setup complete")
        results = Card("Resolved executables")
        self._summary = wizard_label(selectable=True)
        results.body.addWidget(self._summary)
        complete.addWidget(results)
        self._open_folder_button = wizard_button("Open Binaries Folder", self._open_folder)
        complete.addWidget(self._open_folder_button, alignment=Qt.AlignmentFlag.AlignLeft)
        complete.addStretch()

        self._error = wizard_label(role="WarnBanner", selectable=True)
        self._error.hide()
        self.layout().addWidget(self._error)
        footer = QHBoxLayout()
        self._back = wizard_button("Back", self._go_back)
        self._skip = wizard_button("Skip for Now", self.reject)
        self._next = wizard_button("Next", self._advance, primary=True)
        footer.addWidget(self._back)
        footer.addStretch()
        footer.addWidget(self._skip)
        footer.addWidget(self._next)
        self.layout().addLayout(footer)

        self._location_check = QTimer(self, singleShot=True, interval=250)
        self._location_check.timeout.connect(self._check_location)
        self._location.textChanged.connect(self._preview_location)
        self._show_page(0)
        self._preview_location()

    @staticmethod
    def _path_summary(binaries: Binaries) -> str:
        return "\n".join(
            f"{label}   {getattr(binaries, name) or 'Not detected'}"
            for label, name in (("adb", "adb"), ("fastboot", "fastboot"), ("scrcpy", "scrcpy"),
                                ("payload-dumper-go", "payload_dumper"))
        )

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Binaries Folder", self._location.text())
        if path:
            self._location.setText(path)

    def _preview_location(self) -> None:
        self._location_check.stop()
        self._writable = False
        raw_path = self._location.text().strip()
        try:
            path = Path(raw_path).expanduser() if raw_path else None
        except RuntimeError:
            path = None
        if path is None or not path.is_absolute():
            self._preview.clear()
            self._writability.setText("Enter a full folder path.")
        else:
            self._target = Path(abspath(path))
            self._preview.setText("\n".join(str(self._target / name) for name in ("platform-tools", "scrcpy", "tools")))
            self._writability.setText("Checking folder permissions…")
            self._location_check.start()
        if self.stack.currentIndex() == 1:
            self._next.setEnabled(False)

    def _check_location(self) -> None:
        try:
            check_directory_writable(self._target)
            for name in ("platform-tools", "scrcpy", "tools"):
                if (self._target / name).exists():
                    check_directory_writable(self._target / name)
        except OSError as exc:
            self._writability.setText(f"Cannot write to this location. Choose a writable folder. "
                                      f"Protected folders may require administrator rights.\n{exc}")
            self._writability.setObjectName("WarnBanner")
        else:
            self._writability.setText("The destination is writable.")
            self._writability.setObjectName("")
            self._writable = True
        self._writability.style().unpolish(self._writability)
        self._writability.style().polish(self._writability)
        if self.stack.currentIndex() == 1:
            self._next.setEnabled(self._writable)

    def _show_page(self, index: int) -> None:
        self._error.hide()
        self.show_step(index)
        self._back.setEnabled(index in (1, 2, 3))
        self._skip.setVisible(index != 4)
        self._skip.setEnabled(True)
        self._next.setEnabled(index != 1 or self._writable)
        self._next.setText(("Next", "Next", "Download / Install", "Retry", "Finish / Launch")[index])
        if index == 2:
            if self._target != self._component_target:
                candidate = Binaries(self._target)
                self._platform.setChecked(not (candidate.adb and candidate.fastboot))
                self._scrcpy.setChecked(not candidate.scrcpy)
                self._component_target = self._target
            self._component_choices_changed()

    def _component_choices_changed(self) -> None:
        if self.stack.currentIndex() == 2:
            self._next.setText("Download / Install" if any(self._selected()) else "Use This Location")

    def _selected(self) -> tuple[bool, bool, bool]:
        return tuple(box.isChecked() for box in (self._platform, self._scrcpy, self._payload))

    def _advance(self) -> None:
        index = self.stack.currentIndex()
        if index < 2:
            self._show_page(index + 1)
        elif index == 2 and not any(self._selected()):
            self._show_page(3)
            self._install_target.setText(str(self._target))
            self._status.setText("Using binaries already available at this location or on PATH.")
            self._progress.setValue(100)
            self._log.clear()
            self._next.setText("Next")
        elif index == 3 and not any(self._selected()):
            self._show_summary()
        elif index in (2, 3):
            self._start_download()
        else:
            self._finish()

    def _go_back(self) -> None:
        if self._worker is None:
            self._show_page(self.stack.currentIndex() - 1)

    def _start_download(self) -> None:
        self._show_page(3)
        self._back.setEnabled(False)
        self._skip.setEnabled(False)
        self._next.setEnabled(False)
        self._install_target.setText(str(self._target))
        self._status.setText("Preparing downloads…")
        self._progress.setValue(0)
        self._log.clear()
        self._installed = False
        platform, scrcpy, payload = self._selected()
        worker = BinaryDownloadWorker("pinned" if self._pinned.isChecked() else "latest", self._target,
                                      install_pt=platform, install_scrcpy=scrcpy, install_payload_dumper=payload)
        self._worker = worker
        worker.status_changed.connect(self._status.setText)
        worker.progress_changed.connect(self._progress.setValue)
        worker.step_completed.connect(self._log_step)
        worker.finished_ok.connect(self._download_succeeded)
        worker.failed.connect(self._download_failed)
        worker.finished.connect(self._download_finished)
        worker.start()

    def _log_step(self, message: str) -> None:
        self._log.addItem(message)
        self._log.scrollToBottom()

    def _download_succeeded(self, message: str) -> None:
        self._installed = True
        self._status.setText(message)

    def _download_failed(self, message: str) -> None:
        self._status.setText("Installation stopped. Retry or go back to change the selection.")
        self._error.setText(message)
        self._error.show()

    def _download_finished(self) -> None:
        self._worker.deleteLater()
        self._worker = None
        if self._installed:
            self._show_summary()
        else:
            for button in (self._back, self._skip, self._next):
                button.setEnabled(True)

    def _show_summary(self) -> None:
        self._summary.setText(self._path_summary(Binaries(self._target)))
        self._open_folder_button.setEnabled(self._target.is_dir())
        self._show_page(4)

    def _open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._target)))

    def _finish(self) -> None:
        try:
            self._settings.update(
                binaries_dir="" if self._target == BIN_DIR else str(self._target),
                setup_completed=True,
            )
        except OSError as exc:
            self._error.setText(f"Could not save the setup settings. {exc}")
            self._error.show()
            return
        self._binaries.set_bin_dir(self._target)
        self.updated = True
        self.accept()

    def reject(self) -> None:
        if self._worker is None:
            super().reject()
