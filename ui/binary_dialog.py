from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from core.binaries import Binaries
from core.downloader import BinaryDownloadWorker, SCRCPY_PINNED_TAG
from ui.common import Card


class BinaryManagerDialog(QDialog):
    def __init__(self, binaries: Binaries, first_launch: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bin = binaries
        self._worker: BinaryDownloadWorker | None = None
        self.updated = False

        self.setWindowTitle("Binary Manager — Yuri's Android Utility")
        self.setMinimumWidth(540)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        intro = QLabel(
            f"Required binaries (adb, fastboot, scrcpy) were not all found in {self._bin.bin_dir}.\n"
            "Select a version profile to download and extract automatically:"
            if first_launch
            else f"Download or update local binaries in {self._bin.bin_dir}:"
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        # Profile Selection
        prof_card = Card("Version Profile")
        self._rb_latest = QRadioButton("Latest Official (Google Platform-Tools Latest + Latest scrcpy from GitHub)")
        self._rb_pinned = QRadioButton(
            f"Pinned Tested Build (Google Platform-Tools Latest + scrcpy {SCRCPY_PINNED_TAG} with SHA-256 verification)"
        )
        self._rb_pinned.setChecked(True)
        prof_card.body.addWidget(self._rb_latest)
        prof_card.body.addWidget(self._rb_pinned)

        note = QLabel(
            "Note: Google hosts a rolling latest Platform-Tools URL; payload-dumper-go fetches the latest GitHub release."
        )
        note.setObjectName("MutedLabel")
        note.setWordWrap(True)
        prof_card.body.addWidget(note)
        root.addWidget(prof_card)

        # Component Checkboxes
        comp_card = Card("Components")
        self._chk_pt = QCheckBox("Android Platform-Tools (adb.exe + fastboot.exe)")
        self._chk_pt.setChecked(True)
        self._chk_sc = QCheckBox("scrcpy (Win64 screen mirror + audio + virtual display)")
        self._chk_sc.setChecked(True)
        self._chk_payload = QCheckBox("payload-dumper-go (Optional — OTA payload.bin extractor for ROM Tools)")
        self._chk_payload.setChecked(False)
        comp_card.body.addWidget(self._chk_pt)
        comp_card.body.addWidget(self._chk_sc)
        comp_card.body.addWidget(self._chk_payload)
        root.addWidget(comp_card)

        self._status = QLabel("Ready.")
        self._status.setObjectName("MutedLabel")
        self._progress = QProgressBar()
        self._progress.setValue(0)
        root.addWidget(self._status)
        root.addWidget(self._progress)

        btns = QHBoxLayout()
        self._btn_dl = QPushButton("Download / Install")
        self._btn_dl.setObjectName("PrimaryBtn")
        self._btn_dl.clicked.connect(self._start_download)

        self._btn_close = QPushButton("Skip for Now" if first_launch else "Close")
        self._btn_close.clicked.connect(self.reject)

        btns.addStretch(1)
        btns.addWidget(self._btn_close)
        btns.addWidget(self._btn_dl)
        root.addLayout(btns)

    def _start_download(self) -> None:
        if not (self._chk_pt.isChecked() or self._chk_sc.isChecked() or self._chk_payload.isChecked()):
            QMessageBox.information(self, "Nothing Selected", "Select at least one component.")
            return

        mode = "latest" if self._rb_latest.isChecked() else "pinned"
        self._btn_dl.setEnabled(False)
        self._btn_close.setEnabled(False)
        self._progress.setValue(0)

        self._worker = BinaryDownloadWorker(
            mode,
            self._bin.bin_dir,
            install_pt=self._chk_pt.isChecked(),
            install_scrcpy=self._chk_sc.isChecked(),
            install_payload_dumper=self._chk_payload.isChecked(),
        )
        self._worker.status_changed.connect(self._status.setText)
        self._worker.progress_changed.connect(self._progress.setValue)
        self._worker.finished_ok.connect(self._on_ok)
        self._worker.failed.connect(self._on_fail)
        self._worker.start()

    def _on_ok(self, msg: str) -> None:
        self._bin.refresh()
        self.updated = True
        self._status.setText(msg)
        self._btn_dl.setEnabled(True)
        self._btn_close.setEnabled(True)
        QMessageBox.information(self, "Download Complete", msg)
        self.accept()

    def _on_fail(self, err: str) -> None:
        self._status.setText(f"Failed: {err}")
        self._btn_dl.setEnabled(True)
        self._btn_close.setEnabled(True)
        QMessageBox.critical(self, "Download Failed", f"Could not download binaries:\n\n{err}")
