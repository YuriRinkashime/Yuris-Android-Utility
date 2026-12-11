from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QTextBrowser, QVBoxLayout,
)

from core.binaries import APP_VERSION, IS_FROZEN
from core.settings import Settings
from core.updater import Release, UpdateDownloadWorker, launch_installer


class ReleaseNotes(QTextBrowser):
    def loadResource(self, _resource_type: int, _url: QUrl):
        return None


class UpdateDialog(QDialog):
    restart_requested = Signal()

    def __init__(self, settings: Settings, release: Release | None = None, parent=None, *,
                 check_error: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Software Updates")
        self.resize(650, 440 if release else 180)
        self._settings = settings
        self._release = release
        self._worker: UpdateDownloadWorker | None = None
        self._downloading = False

        layout = QVBoxLayout(self)
        heading = "Could not check for updates" if check_error else f"v{APP_VERSION} is up to date"
        title = QLabel(f"{release.tag} is available" if release else heading)
        title.setObjectName("CardTitle")
        layout.addWidget(title)

        if release:
            notes = ReleaseNotes()
            notes.setOpenLinks(False)
            notes.setMarkdown(release.notes or "No release notes were provided.")
            layout.addWidget(notes, 1)
        else:
            layout.addStretch(1)

        self._startup = QCheckBox("Check for updates on startup")
        self._startup.setChecked(settings.auto_check_updates)
        self._startup.toggled.connect(self._set_startup)
        layout.addWidget(self._startup)
        self._status = QLabel()
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        self._status.hide()
        layout.addWidget(self._status)
        if check_error:
            self._message(check_error)
        self._progress = QProgressBar()
        self._progress.hide()
        layout.addWidget(self._progress)

        row = QHBoxLayout()
        layout.addLayout(row)
        self._actions = []
        if release:
            if IS_FROZEN and os.name == "nt" and release.executable:
                install = QPushButton("Download / Install Update")
                install.setObjectName("PrimaryBtn")
                install.clicked.connect(self._download)
                self._actions.append(install)
            page = QPushButton("Open Release Page")
            page.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(release.page)))
            skip = QPushButton("Skip This Version")
            skip.clicked.connect(self._skip)
            self._actions.extend([page, skip])
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        self._actions.append(close)
        for button in self._actions:
            row.addWidget(button)

    def _message(self, message: str) -> None:
        self._status.setText(message)
        self._status.show()

    def _set_startup(self, checked: bool) -> None:
        try:
            self._settings.update(auto_check_updates=checked)
        except OSError as exc:
            self._startup.blockSignals(True)
            self._startup.setChecked(self._settings.auto_check_updates)
            self._startup.blockSignals(False)
            self._message(f"Could not save update settings. {exc}")

    def _skip(self) -> None:
        try:
            self._settings.update(skipped_version=self._release.tag)
        except OSError as exc:
            self._message(f"Could not save the skipped version. {exc}")
        else:
            self.accept()

    def _download(self) -> None:
        self._downloading = True
        for button in self._actions:
            button.setEnabled(False)
        self._progress.setValue(0)
        self._progress.show()
        self._message("Downloading the Windows executable…")
        self._worker = UpdateDownloadWorker(self._release, self)
        self._worker.progress.connect(self._progress.setValue)
        self._worker.failed.connect(self._download_failed)
        self._worker.downloaded.connect(self._install)
        self._worker.start()

    def _dispose_worker(self) -> None:
        if self._worker is not None:
            self._worker.wait()
            self._worker.deleteLater()
            self._worker = None

    def _download_failed(self, message: str) -> None:
        self._dispose_worker()
        self._downloading = False
        self._progress.hide()
        self._message(f"Update failed. {message}")
        for button in self._actions:
            button.setEnabled(True)

    def _install(self, path: Path, verified: bool) -> None:
        self._dispose_worker()
        try:
            launch_installer(path)
        except OSError as exc:
            self._download_failed(f"{exc}\nDownloaded file: {path}")
            return
        self._message("SHA-256 verified. Restarting…" if verified else "Download complete. Restarting…")
        self._downloading = False
        self.accept()
        self.restart_requested.emit()

    def reject(self) -> None:
        if not self._downloading:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._downloading:
            event.ignore()
        else:
            super().closeEvent(event)
