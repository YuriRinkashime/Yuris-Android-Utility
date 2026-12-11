from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QFileDialog, QHBoxLayout, QProgressBar, QTextBrowser

from core.binaries import APP_VERSION, IS_FROZEN
from core.settings import Settings
from core.updater import Release, UpdateDownloadWorker, launch_installer
from ui.common import Card
from ui.wizard import StepDialog, wizard_button, wizard_label


class ReleaseNotes(QTextBrowser):
    def loadResource(self, _resource_type: int, _url: QUrl):
        return None


class UpdateWizard(StepDialog):
    restart_requested = Signal()

    def __init__(self, settings: Settings, release: Release | None = None, parent=None, *,
                 check_error: str = "") -> None:
        steps = ("Available", "Safety", "Download", "Ready") if release else ()
        super().__init__("Software Updates", steps, parent)
        self.resize(690, 540 if release else 245)
        self._settings = settings
        self._release = release
        self._automatic = IS_FROZEN and os.name == "nt"
        self._worker: UpdateDownloadWorker | None = None
        self._ready_path: Path | None = None
        self._verified = False
        self._export_folder: Path | None = None
        self._handed_off = False

        heading = "Could not check for updates" if check_error else f"v{APP_VERSION} is up to date"
        available = self.page("Update available" if release else heading)
        if release:
            versions = QHBoxLayout()
            for text, upcoming in ((f"Current   v{APP_VERSION}", False), (f"New   {release.tag}", True)):
                if upcoming:
                    versions.addWidget(wizard_label("→"))
                badge = wizard_label(text, role="WizardBadge")
                badge.setProperty("next", upcoming)
                versions.addWidget(badge)
            versions.addStretch()
            available.addLayout(versions)
            date = release.published_at.partition("T")[0] or "Unavailable"
            size = f"{release.executable.size / 2**20:.1f} MB" if release.executable and release.executable.size else "Unavailable"
            available.addWidget(wizard_label(f"Published   {date}     •     Windows executable   {size}"))
            self._notes = ReleaseNotes()
            self._notes.setOpenLinks(False)
            self._notes.setMarkdown(release.notes or "No release notes were provided.")
            available.addWidget(self._notes, 1)
        else:
            available.addStretch()
        self._startup = QCheckBox("Check for updates on startup")
        self._startup.setChecked(settings.auto_check_updates)
        self._startup.toggled.connect(self._set_startup)
        available.addWidget(self._startup)
        if release:
            available.addLayout(self._actions(
                wizard_button("Skip This Version", self._skip),
                wizard_button("Open GitHub Release", self._open_release),
                wizard_button("Next", lambda: self._show_page(1), primary=True),
            ))
            self._build_release_steps()
        else:
            available.addLayout(self._actions(wizard_button("Close", self.reject, primary=True)))

        self._error = wizard_label(role="WarnBanner", selectable=True)
        self._error.hide()
        self.layout().addWidget(self._error)
        self._show_page(0)
        if check_error:
            self._message(check_error)

    @staticmethod
    def _actions(*buttons) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch()
        for button in buttons:
            row.addWidget(button)
        return row

    def _build_release_steps(self) -> None:
        safety = self.page("Confirm update path and safety")
        card = Card("Windows executable" if self._automatic else "Download a portable build")
        if self._automatic:
            target = Path(sys.executable).resolve()
            card.body.addWidget(wizard_label(f"Replace\n{target}\n\nRollback backup\n{target}.bak", selectable=True))
            checksum = ("Checksum file available. The executable must pass SHA-256 verification before installation."
                        if self._release.checksums else "No checksum file was published. Automatic installation is unavailable.")
            card.body.addWidget(wizard_label(checksum))
            card.body.addWidget(wizard_label(
                "The downloaded executable runs a headless --self-check before restart. "
                "The installer repeats that check and keeps a backup for rollback during the swap."
            ))
            start = wizard_button("Update Now", self._download, primary=True)
            start.setEnabled(bool(self._release.executable and self._release.checksums))
        else:
            card.body.addWidget(wizard_label(
                "You're running the Python source version. Automatic replacement is available in packaged Windows "
                "builds. You can save the latest .exe to a folder and launch it separately."
            ))
            start = wizard_button("Download Latest .exe to Folder...", self._choose_folder, primary=True)
            start.setEnabled(bool(self._release.executable))
        if not self._release.executable:
            card.body.addWidget(wizard_label("This release has no Windows executable asset."))
        safety.addWidget(card)
        safety.addStretch()
        safety.addLayout(self._actions(
            wizard_button("Back", lambda: self._show_page(0)),
            wizard_button("Open Release Page", self._open_release), start,
        ))

        download = self.page("Downloading and verifying")
        self._status = wizard_label()
        download.addWidget(self._status)
        self._progress = QProgressBar()
        download.addWidget(self._progress)
        checklist = Card("Verification checklist")
        self._checklist = [wizard_label() for _ in range(3)]
        for label in self._checklist:
            checklist.body.addWidget(label)
        download.addWidget(checklist)
        download.addStretch()
        self._retry = wizard_button("Retry", self._download, primary=True)
        self._download_back = wizard_button("Back", lambda: self._show_page(1))
        download.addLayout(self._actions(self._download_back, self._retry))

        ready = self.page("Ready to restart" if self._automatic else "Download complete")
        self._ready_status = wizard_label(selectable=True)
        ready.addWidget(self._ready_status)
        ready.addStretch()
        close = wizard_button("Cancel" if self._automatic else "Close", self.reject, primary=not self._automatic)
        actions = self._actions(close)
        if self._automatic:
            actions.addWidget(wizard_button("Restart / Apply Update", self._apply_update, primary=True))
        ready.addLayout(actions)

    def _show_page(self, index: int) -> None:
        self._error.hide()
        self.show_step(index)

    def _message(self, message: str) -> None:
        self._error.setText(message)
        self._error.show()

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

    def _open_release(self) -> None:
        QDesktopServices.openUrl(QUrl(self._release.page))

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Save Windows Executable to Folder")
        if folder:
            self._export_folder = Path(folder)
            self._download()

    def _set_stage(self, stage: int, message: str) -> None:
        self._status.setText(message)
        titles = ("Download new release", "Verify SHA-256 checksum", "Run headless --self-check")
        for index, (label, title) in enumerate(zip(self._checklist, titles)):
            state = "Complete" if index < stage else "In progress" if index == stage else "Pending"
            if (index == 2 and not self._automatic) or (index == 1 and not self._release.checksums):
                state = "Unavailable for this download"
            label.setText(f"{index + 1}. {title}   ·   {state}")

    def _update_progress(self, received: int, total: int) -> None:
        self._progress.setRange(0, 100 if total else 0)
        self._progress.setFormat(f"{received / 2**20:.1f} / {total / 2**20:.1f} MB" if total else "")
        if total:
            self._progress.setValue(received * 100 // total)
        else:
            self._status.setText(f"Downloading the Windows executable… {received / 2**20:.1f} MB received")

    def _download(self) -> None:
        self._show_page(2)
        self._ready_path = None
        self._retry.hide()
        self._download_back.hide()
        self._update_progress(0, self._release.executable.size)
        self._set_stage(0, "Preparing download…")
        worker = UpdateDownloadWorker(self._release, self, export_folder=self._export_folder)
        self._worker = worker
        worker.progress.connect(self._update_progress)
        worker.stage_changed.connect(self._set_stage)
        worker.failed.connect(self._download_failed)
        worker.downloaded.connect(self._downloaded)
        worker.finished.connect(self._download_finished)
        worker.start()

    def _download_failed(self, message: str) -> None:
        self._status.setText("Download or verification stopped.")
        self._message(message)

    def _downloaded(self, path: Path, verified: bool) -> None:
        self._ready_path = path
        self._verified = verified

    def _download_finished(self) -> None:
        self._worker.deleteLater()
        self._worker = None
        if self._ready_path is None:
            self._retry.show()
            self._download_back.show()
            return
        checksum = "SHA-256 verified." if self._verified else "No release SHA-256 checksum was available."
        if self._automatic:
            summary = f"{checksum} The downloaded executable passed its headless --self-check."
        else:
            summary = f"{checksum}\n\nSaved to\n{self._ready_path}"
        self._ready_status.setText(summary)
        self._set_stage(3, summary)
        self._show_page(3)

    def _apply_update(self) -> None:
        try:
            launch_installer(self._ready_path)
        except OSError as exc:
            self._message(f"Could not start the update installer. {exc}")
            return
        self._handed_off = True
        self.accept()
        self.restart_requested.emit()

    def reject(self) -> None:
        if self._worker is not None:
            return
        if self._automatic and self._ready_path and not self._handed_off:
            shutil.rmtree(self._ready_path.parent, ignore_errors=True)
        super().reject()
