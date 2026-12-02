from __future__ import annotations

import gzip
import shutil
import struct
import subprocess
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.binaries import BASE_DIR, Binaries
from core.boot_inspector import inspect_boot_image
from ui.common import Card, make_file_picker, make_folder_picker, make_scroll_page

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
QUICK_PAYLOAD_PARTITIONS = [
    "boot",
    "init_boot",
    "vendor_boot",
    "dtbo",
    "vbmeta",
    "vbmeta_system",
    "recovery",
]


class _PayloadListWorker(QThread):
    loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, exe: str, src: str) -> None:
        super().__init__()
        self._exe = exe
        self._src = src

    def run(self) -> None:
        try:
            proc = subprocess.run(
                [self._exe, "-l", self._src],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=NO_WINDOW,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
                self.failed.emit(detail)
                return

            parts: list[str] = []
            seen: set[str] = set()
            for line in (proc.stdout + "\n" + proc.stderr).splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                low = stripped.lower()
                if low.startswith(("found ", "payload", "opening ", "partition", "please ", "---")):
                    continue
                # payload-dumper-go -l prints "name (size)" or comma-separated tokens
                for chunk in stripped.split(","):
                    tok = chunk.strip().split("(")[0].strip().split()[0] if chunk.strip() else ""
                    if tok and tok not in seen and all(ch.isalnum() or ch in ("_", "-") for ch in tok):
                        seen.add(tok)
                        parts.append(tok)
            self.loaded.emit(parts)
        except (OSError, subprocess.SubprocessError) as exc:
            self.failed.emit(str(exc))


class _GzipSizeWorker(QThread):
    measured = Signal(int)
    failed = Signal(str)

    def __init__(self, gz_path: Path) -> None:
        super().__init__()
        self._gz = gz_path

    def run(self) -> None:
        try:
            total = 0
            with gzip.open(self._gz, "rb") as fh:
                while chunk := fh.read(1024 * 1024):
                    total += len(chunk)
            self.measured.emit(total)
        except OSError as exc:
            self.failed.emit(str(exc))


class _GzipCompressWorker(QThread):
    progress_changed = Signal(int, str)
    finished_ok = Signal(str, int)
    failed = Signal(str)

    def __init__(self, src_img: Path, dest_gz: Path) -> None:
        super().__init__()
        self._src = src_img
        self._dest = dest_gz

    def run(self) -> None:
        try:
            self._dest.parent.mkdir(parents=True, exist_ok=True)
            total_bytes = self._src.stat().st_size
            done = 0
            with self._src.open("rb") as src_fh, gzip.open(self._dest, "wb", compresslevel=6) as gz_fh:
                while chunk := src_fh.read(1024 * 1024):
                    if self.isInterruptionRequested():
                        raise RuntimeError("Compression cancelled.")
                    gz_fh.write(chunk)
                    done += len(chunk)
                    pct = int((done / total_bytes) * 100) if total_bytes > 0 else 100
                    mb_done = done / (1024 * 1024)
                    mb_tot = total_bytes / (1024 * 1024)
                    self.progress_changed.emit(min(pct, 99), f"Compressing GSI... {mb_done:.1f} / {mb_tot:.1f} MB")
            self.progress_changed.emit(100, f"Compressed to {self._dest.name}")
            self.finished_ok.emit(str(self._dest), total_bytes)
        except Exception as exc:
            self._dest.unlink(missing_ok=True)
            self.failed.emit(str(exc))


class RomToolsTab(QWidget):
    def __init__(
        self,
        binaries: Binaries,
        run_cmd: Callable[[str | None, list[str], Path | None, str], None],
        run_adb: Callable[[list[str]], None],
        run_adb_queue: Callable[[list[list[str]]], None],
        open_binary_manager: Callable[[], None],
        log_to_main: Callable[[str, str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._bin = binaries
        self._run_cmd = run_cmd
        self._run_adb = run_adb
        self._run_adb_queue = run_adb_queue
        self._open_binary_manager = open_binary_manager
        self._log_to_main = log_to_main

        self._pd_worker: _PayloadListWorker | None = None
        self._gz_size_worker: _GzipSizeWorker | None = None
        self._gz_compress_worker: _GzipCompressWorker | None = None
        self._pending_dsu_userdata = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 6)
        root.setSpacing(8)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_payload_tab(), "Payload Dumper")
        self._tabs.addTab(self._build_boot_tab(), "Boot / Recovery Image")
        self._tabs.addTab(self._build_dsu_tab(), "DSU / GSI Launcher")
        root.addWidget(self._tabs)

    def current_subtab_index(self) -> int:
        return self._tabs.currentIndex()

    def refresh_binary_paths(self) -> None:
        if self._bin.payload_dumper and not self._pd_bin_edit.text().strip():
            self._pd_bin_edit.setText(self._bin.payload_dumper)
        elif self._bin.payload_dumper:
            self._pd_bin_edit.setText(self._bin.payload_dumper)
        if self._bin.magiskboot and not self._mb_bin_edit.text().strip():
            self._mb_bin_edit.setText(self._bin.magiskboot)

    def load_dropped_payload(self, path: str) -> None:
        self._tabs.setCurrentIndex(0)
        self._pd_src_edit.setText(path)

    def load_dropped_boot_image(self, path: str) -> None:
        self._tabs.setCurrentIndex(1)
        self._boot_img_edit.setText(path)
        self._inspect_boot()

    def load_dropped_dsu(self, path: str) -> None:
        self._tabs.setCurrentIndex(2)
        self._dsu_img_edit.setText(path)

    # Sub-tab A: Payload Dumper
    def _build_payload_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        tool_card = Card("payload-dumper-go Binary / Source")
        t_row = QHBoxLayout()
        t_row.addWidget(QLabel("Tool:"))
        pd_row, self._pd_bin_edit = make_file_picker(
            self,
            "bin/tools/payload-dumper-go.exe (or click Download via Binary Manager)",
            "Executables (*.exe);;All Files (*)",
        )
        if self._bin.payload_dumper:
            self._pd_bin_edit.setText(self._bin.payload_dumper)
        btn_dl = QPushButton("Download via Binary Manager")
        btn_dl.setObjectName("AccentBtn")
        btn_dl.clicked.connect(self._open_binary_manager)
        t_row.addLayout(pd_row, 1)
        t_row.addWidget(btn_dl)
        tool_card.body.addLayout(t_row)

        s_row = QHBoxLayout()
        s_row.addWidget(QLabel("Source:"))
        src_row, self._pd_src_edit = make_file_picker(
            self,
            "Drop OTA .zip or payload.bin anywhere or Browse...",
            "OTA / Payload (*.zip *.bin);;All Files (*)",
        )
        s_row.addLayout(src_row, 1)
        tool_card.body.addLayout(s_row)

        o_row = QHBoxLayout()
        o_row.addWidget(QLabel("Output:"))
        out_row, self._pd_out_edit = make_folder_picker(self, BASE_DIR / "pulls" / "payload_out")
        btn_open_out = QPushButton("Open Output Folder")
        btn_open_out.clicked.connect(lambda _=False: self._open_folder(Path(self._pd_out_edit.text().strip() or (BASE_DIR / "pulls" / "payload_out"))))
        o_row.addLayout(out_row, 1)
        o_row.addWidget(btn_open_out)
        tool_card.body.addLayout(o_row)
        layout.addWidget(tool_card)

        part_card = Card("Partition Selection")
        qgrid = QGridLayout()
        qgrid.setSpacing(8)
        self._pd_quick_checks: dict[str, QCheckBox] = {}
        for idx, name in enumerate(QUICK_PAYLOAD_PARTITIONS):
            chk = QCheckBox(name)
            if name in ("boot", "init_boot", "vendor_boot", "vbmeta"):
                chk.setChecked(True)
            self._pd_quick_checks[name] = chk
            qgrid.addWidget(chk, idx // 4, idx % 4)

        self._pd_chk_all = QCheckBox("All Partitions")
        self._pd_chk_all.toggled.connect(self._on_payload_all_toggled)
        qgrid.addWidget(self._pd_chk_all, len(QUICK_PAYLOAD_PARTITIONS) // 4, len(QUICK_PAYLOAD_PARTITIONS) % 4)
        part_card.body.addLayout(qgrid)

        act_row = QHBoxLayout()
        btn_list = QPushButton("List Partitions (-l)")
        btn_list.clicked.connect(self._list_payload_partitions)

        btn_extract = QPushButton("Extract Selected")
        btn_extract.setObjectName("PrimaryBtn")
        btn_extract.clicked.connect(self._extract_payload)

        act_row.addWidget(btn_list)
        act_row.addWidget(btn_extract)
        act_row.addStretch(1)
        part_card.body.addLayout(act_row)

        self._pd_part_list = QListWidget()
        self._pd_part_list.setObjectName("PkgList")
        self._pd_part_list.setMaximumHeight(160)
        part_card.body.addWidget(self._pd_part_list)
        layout.addWidget(part_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _on_payload_all_toggled(self, checked: bool) -> None:
        for chk in self._pd_quick_checks.values():
            chk.setEnabled(not checked)
        self._pd_part_list.setEnabled(not checked)

    def _resolve_payload_exe(self) -> str | None:
        entered = self._pd_bin_edit.text().strip()
        if entered and Path(entered).is_file():
            return entered
        if self._bin.payload_dumper:
            return self._bin.payload_dumper
        return None

    def _list_payload_partitions(self) -> None:
        exe = self._resolve_payload_exe()
        if not exe:
            QMessageBox.information(
                self,
                "Missing payload-dumper-go",
                "payload-dumper-go.exe was not found.\nClick 'Download via Binary Manager' to install it into bin/tools/.",
            )
            return
        src = self._pd_src_edit.text().strip()
        if not src or not Path(src).is_file():
            QMessageBox.information(self, "Missing Source", "Select a valid OTA .zip or payload.bin file first.")
            return

        self._pd_part_list.clear()
        self._pd_part_list.addItem("Scanning payload partitions...")
        self._pd_worker = _PayloadListWorker(exe, src)
        self._pd_worker.loaded.connect(self._on_payload_parts_loaded)
        self._pd_worker.failed.connect(self._on_payload_parts_failed)
        self._pd_worker.start()

    def _on_payload_parts_loaded(self, parts: list[str]) -> None:
        self._pd_part_list.clear()
        if not parts:
            self._pd_part_list.addItem("No partition names detected.")
            return
        for p in parts:
            item = QListWidgetItem(p)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self._pd_part_list.addItem(item)
        self._log_to_main(f"[OK] Listed {len(parts)} partition(s) from payload.\n", "ok")

    def _on_payload_parts_failed(self, err: str) -> None:
        self._pd_part_list.clear()
        self._pd_part_list.addItem(f"[ERROR] {err}")
        self._log_to_main(f"[ERROR] payload-dumper-go -l failed: {err}\n", "err")

    def _extract_payload(self) -> None:
        exe = self._resolve_payload_exe()
        if not exe:
            QMessageBox.information(
                self,
                "Missing payload-dumper-go",
                "payload-dumper-go.exe was not found.\nClick 'Download via Binary Manager' to install it into bin/tools/.",
            )
            return
        src = self._pd_src_edit.text().strip()
        if not src or not Path(src).is_file():
            QMessageBox.information(self, "Missing Source", "Select a valid OTA .zip or payload.bin file first.")
            return

        out_dir = Path(self._pd_out_edit.text().strip() or (BASE_DIR / "pulls" / "payload_out"))
        out_dir.mkdir(parents=True, exist_ok=True)

        args = ["-o", str(out_dir)]
        if not self._pd_chk_all.isChecked():
            selected: list[str] = []
            seen: set[str] = set()
            for name, chk in self._pd_quick_checks.items():
                if chk.isChecked() and name not in seen:
                    seen.add(name)
                    selected.append(name)
            for idx in range(self._pd_part_list.count()):
                item = self._pd_part_list.item(idx)
                if item.checkState() == Qt.CheckState.Checked:
                    name = item.text().strip()
                    if name and name not in seen:
                        seen.add(name)
                        selected.append(name)
            if not selected:
                QMessageBox.information(
                    self,
                    "No Partitions Selected",
                    "Check one or more partitions (or check 'All Partitions') before extracting.",
                )
                return
            args.extend(["-p", ",".join(selected)])

        args.append(src)
        self._run_cmd(exe, args, out_dir, "")

    # Sub-tab B: Boot / Recovery Image Tool
    def _build_boot_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        insp_card = Card("Pure-Python Boot / Recovery Header Inspector (v0 - v4)")
        img_row, self._boot_img_edit = make_file_picker(
            self,
            "Select boot.img, init_boot.img, vendor_boot.img, or recovery.img...",
            "Boot Images (*.img *.bin);;All Files (*)",
        )
        self._boot_img_edit.textChanged.connect(self._auto_inspect_boot)
        btn_inspect = QPushButton("Inspect Header")
        btn_inspect.setObjectName("PrimaryBtn")
        btn_inspect.clicked.connect(self._inspect_boot)
        img_row.addWidget(btn_inspect)
        insp_card.body.addLayout(img_row)

        self._boot_report = QPlainTextEdit()
        self._boot_report.setObjectName("Console")
        self._boot_report.setReadOnly(True)
        self._boot_report.setAcceptDrops(False)
        self._boot_report.setMinimumHeight(185)
        self._boot_report.setPlaceholderText("Select a boot/recovery image to inspect ANDROID! header fields (zero external dependencies)...")
        insp_card.body.addWidget(self._boot_report)
        layout.addWidget(insp_card)

        mb_card = Card("magiskboot Unpack / Repack / Ramdisk Inspector")
        warn_lbl = QLabel(
            "Safety: Always keep an untouched copy of your stock boot/init_boot image. "
            "Unpack automatically creates a .bak backup in the workspace before modifying files."
        )
        warn_lbl.setObjectName("WarnBanner")
        warn_lbl.setWordWrap(True)
        mb_card.body.addWidget(warn_lbl)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Execution Mode:"))
        self._mb_mode = QComboBox()
        self._mb_mode.addItems([
            "Local Binary (bin/tools/magiskboot.exe)",
            "On-Device Root via ADB (/data/adb/magisk/magiskboot)",
        ])
        self._mb_mode.currentIndexChanged.connect(self._on_mb_mode_changed)
        mode_row.addWidget(self._mb_mode, 1)
        mb_card.body.addLayout(mode_row)

        mb_bin_row = QHBoxLayout()
        mb_bin_row.addWidget(QLabel("Local Binary:"))
        picker_row, self._mb_bin_edit = make_file_picker(
            self,
            "bin/tools/magiskboot.exe (optional if using ADB root mode)",
            "Executables (*.exe);;All Files (*)",
        )
        if self._bin.magiskboot:
            self._mb_bin_edit.setText(self._bin.magiskboot)
        mb_bin_row.addLayout(picker_row, 1)
        mb_card.body.addLayout(mb_bin_row)

        work_row = QHBoxLayout()
        work_row.addWidget(QLabel("Workspace:"))
        wk_picker, self._boot_work_edit = make_folder_picker(self, BASE_DIR / "pulls" / "boot_work")
        btn_open_wk = QPushButton("Open Workspace")
        btn_open_wk.clicked.connect(
            lambda _=False: self._open_folder(Path(self._boot_work_edit.text().strip() or (BASE_DIR / "pulls" / "boot_work")))
        )
        work_row.addLayout(wk_picker, 1)
        work_row.addWidget(btn_open_wk)
        mb_card.body.addLayout(work_row)

        act_row = QHBoxLayout()
        btn_unpack = QPushButton("Unpack Image")
        btn_unpack.setObjectName("PrimaryBtn")
        btn_unpack.clicked.connect(self._magiskboot_unpack)

        btn_cpio = QPushButton("Inspect Ramdisk (cpio ls)")
        btn_cpio.setObjectName("AccentBtn")
        btn_cpio.clicked.connect(self._magiskboot_inspect_ramdisk)

        btn_repack = QPushButton("Repack Image")
        btn_repack.setObjectName("DangerBtn")
        btn_repack.clicked.connect(self._magiskboot_repack)

        act_row.addWidget(btn_unpack)
        act_row.addWidget(btn_cpio)
        act_row.addWidget(btn_repack)
        act_row.addStretch(1)
        mb_card.body.addLayout(act_row)
        layout.addWidget(mb_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _auto_inspect_boot(self, path_str: str) -> None:
        if path_str.strip() and Path(path_str.strip()).is_file():
            self._inspect_boot()

    def _inspect_boot(self) -> None:
        raw = self._boot_img_edit.text().strip()
        if not raw:
            return
        try:
            info = inspect_boot_image(raw)
            self._boot_report.setPlainText(info.format_report())
        except Exception as exc:
            self._boot_report.setPlainText(f"[ERROR] {exc}")

    def _on_mb_mode_changed(self, idx: int) -> None:
        self._mb_bin_edit.setEnabled(idx == 0)

    def _resolve_magiskboot_local(self) -> str | None:
        entered = self._mb_bin_edit.text().strip()
        if entered and Path(entered).is_file():
            return entered
        if self._bin.magiskboot:
            return self._bin.magiskboot
        return None

    def _backup_and_stage_image(self, src: Path, work_dir: Path) -> tuple[Path, Path]:
        work_dir.mkdir(parents=True, exist_ok=True)
        bak_path = work_dir / f"{src.name}.bak"
        if bak_path.exists():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            bak_path = work_dir / f"{src.stem}_{ts}{src.suffix}.bak"
        shutil.copy2(src, bak_path)

        staged = work_dir / src.name
        if src.resolve() != staged.resolve():
            shutil.copy2(src, staged)
        return staged, bak_path

    def _magiskboot_unpack(self) -> None:
        raw = self._boot_img_edit.text().strip()
        if not raw or not Path(raw).is_file():
            QMessageBox.information(self, "Missing Image", "Select a valid boot or recovery image first.")
            return

        src = Path(raw)
        work_dir = Path(self._boot_work_edit.text().strip() or (BASE_DIR / "pulls" / "boot_work"))
        use_adb = self._mb_mode.currentIndex() == 1

        if not use_adb:
            exe = self._resolve_magiskboot_local()
            if not exe:
                QMessageBox.information(
                    self,
                    "Missing magiskboot.exe",
                    "Local magiskboot.exe was not found in bin/tools/.\n"
                    "Place magiskboot.exe in bin/tools/, browse to it, or switch to 'On-Device Root via ADB' mode.",
                )
                return

        reply = QMessageBox.warning(
            self,
            "Confirm Boot Image Unpack",
            f"Unpack '{src.name}' into workspace:\n{work_dir}\n\n"
            "An untouched .bak copy will be created first. Make sure you also keep a verified stock image backup.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        staged, bak_path = self._backup_and_stage_image(src, work_dir)
        self._log_to_main(f"[OK] Backed up untouched image to {bak_path}\n", "ok")

        if not use_adb:
            exe = self._resolve_magiskboot_local()
            assert exe is not None
            self._run_cmd(exe, ["unpack", "-h", staged.name], work_dir, "")
        else:
            remote_dir = "/data/local/tmp/yau_boot"
            self._run_adb_queue([
                ["shell", "rm", "-rf", remote_dir],
                ["shell", "mkdir", "-p", remote_dir],
                ["push", str(staged), f"{remote_dir}/{staged.name}"],
                ["shell", "su", "-c", f"cd {remote_dir} && /data/adb/magisk/magiskboot unpack -h {staged.name} && chmod -R 644 {remote_dir}"],
                ["pull", f"{remote_dir}/.", str(work_dir)],
            ])

    def _magiskboot_inspect_ramdisk(self) -> None:
        work_dir = Path(self._boot_work_edit.text().strip() or (BASE_DIR / "pulls" / "boot_work"))
        use_adb = self._mb_mode.currentIndex() == 1
        if not use_adb:
            exe = self._resolve_magiskboot_local()
            if not exe:
                QMessageBox.information(self, "Missing magiskboot.exe", "Local magiskboot.exe was not found.")
                return
            ramdisk = work_dir / "ramdisk.cpio"
            if not ramdisk.is_file():
                QMessageBox.information(
                    self,
                    "Missing ramdisk.cpio",
                    f"No unpacked ramdisk.cpio found in:\n{work_dir}\n\nUnpack the boot image first.",
                )
                return
            self._run_cmd(exe, ["cpio", "ramdisk.cpio", "ls"], work_dir, "")
        else:
            self._run_adb([
                "shell",
                "su",
                "-c",
                "cd /data/local/tmp/yau_boot && /data/adb/magisk/magiskboot cpio ramdisk.cpio ls",
            ])

    def _magiskboot_repack(self) -> None:
        raw = self._boot_img_edit.text().strip()
        if not raw or not Path(raw).is_file():
            QMessageBox.information(self, "Missing Original Image", "Select the original boot image used for unpacking.")
            return
        src = Path(raw)
        work_dir = Path(self._boot_work_edit.text().strip() or (BASE_DIR / "pulls" / "boot_work"))
        use_adb = self._mb_mode.currentIndex() == 1

        if not use_adb:
            exe = self._resolve_magiskboot_local()
            if not exe:
                QMessageBox.information(self, "Missing magiskboot.exe", "Local magiskboot.exe was not found.")
                return
            staged = work_dir / src.name
            if not staged.is_file():
                QMessageBox.information(
                    self,
                    "Workspace Not Unpacked",
                    f"Expected staged image '{staged.name}' in:\n{work_dir}\n\nUnpack the image first.",
                )
                return

        reply = QMessageBox.warning(
            self,
            "Confirm Boot Image Repack",
            f"Repack modified components in '{work_dir}' into 'new-boot.img'?\n\n"
            "Keep your stock backup safe and test with 'fastboot boot new-boot.img' before flashing permanently.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        if not use_adb:
            exe = self._resolve_magiskboot_local()
            assert exe is not None
            self._run_cmd(exe, ["repack", src.name, "new-boot.img"], work_dir, "")
        else:
            remote_dir = "/data/local/tmp/yau_boot"
            self._run_adb_queue([
                ["shell", "su", "-c", f"cd {remote_dir} && /data/adb/magisk/magiskboot repack {src.name} new-boot.img && chmod 644 {remote_dir}/new-boot.img"],
                ["pull", f"{remote_dir}/new-boot.img", str(work_dir / "new-boot.img")],
            ])

    # Sub-tab C: DSU / GSI Launcher
    def _build_dsu_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        dsu_card = Card("Dynamic System Updates (DSU) / GSI Launcher")
        warn_lbl = QLabel(
            "Note: Unsigned or custom GSIs generally require an unlocked bootloader. Back up important data before testing DSU."
        )
        warn_lbl.setObjectName("WarnBanner")
        warn_lbl.setWordWrap(True)
        dsu_card.body.addWidget(warn_lbl)

        img_row, self._dsu_img_edit = make_file_picker(
            self,
            "Drop .img, .img.gz, or .gz GSI image anywhere or Browse...",
            "GSI Images (*.img *.gz);;All Files (*)",
        )
        self._dsu_img_edit.textChanged.connect(self._on_dsu_file_changed)
        dsu_card.body.addLayout(img_row)

        self._dsu_type_lbl = QLabel("No GSI image selected.")
        self._dsu_type_lbl.setObjectName("MutedLabel")
        dsu_card.body.addWidget(self._dsu_type_lbl)

        cfg_row = QHBoxLayout()
        cfg_row.addWidget(QLabel("Userdata Size:"))
        self._dsu_userdata_gb = QSpinBox()
        self._dsu_userdata_gb.setRange(1, 128)
        self._dsu_userdata_gb.setValue(8)
        self._dsu_userdata_gb.setSuffix(" GB")
        cfg_row.addWidget(self._dsu_userdata_gb)

        cfg_row.addSpacing(12)
        cfg_row.addWidget(QLabel("Uncompressed System Size (bytes):"))
        self._dsu_sys_size_edit = QLineEdit()
        self._dsu_sys_size_edit.setPlaceholderText("Auto-calculated uncompressed bytes")
        self._dsu_sys_size_edit.setAcceptDrops(False)
        cfg_row.addWidget(self._dsu_sys_size_edit, 1)

        btn_measure = QPushButton("Measure Exact Size")
        btn_measure.clicked.connect(self._measure_gz_size)
        cfg_row.addWidget(btn_measure)
        dsu_card.body.addLayout(cfg_row)

        self._dsu_progress = QProgressBar()
        self._dsu_progress.setValue(0)
        self._dsu_status = QLabel("Ready.")
        self._dsu_status.setObjectName("MutedLabel")
        dsu_card.body.addWidget(self._dsu_progress)
        dsu_card.body.addWidget(self._dsu_status)

        act_row = QHBoxLayout()
        self._btn_dsu_launch = QPushButton("Compress / Push / Launch DSU")
        self._btn_dsu_launch.setObjectName("PrimaryBtn")
        self._btn_dsu_launch.clicked.connect(self._launch_dsu)

        btn_status = QPushButton("DSU Status")
        btn_status.clicked.connect(lambda _=False: self._run_adb(["shell", "gsi_tool", "status"]))

        btn_disable = QPushButton("Disable Active DSU")
        btn_disable.clicked.connect(lambda _=False: self._run_adb(["shell", "gsi_tool", "disable"]))

        btn_wipe = QPushButton("Wipe DSU Install")
        btn_wipe.setObjectName("DangerBtn")
        btn_wipe.clicked.connect(self._wipe_dsu)

        for b in (self._btn_dsu_launch, btn_status, btn_disable, btn_wipe):
            act_row.addWidget(b)
        act_row.addStretch(1)
        dsu_card.body.addLayout(act_row)
        layout.addWidget(dsu_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _on_dsu_file_changed(self, raw: str) -> None:
        path = Path(raw.strip())
        if not raw.strip() or not path.is_file():
            self._dsu_type_lbl.setText("No GSI image selected.")
            return

        if path.suffix.lower() == ".gz":
            size = path.stat().st_size
            trailer_size = 0
            try:
                with path.open("rb") as fh:
                    if size >= 4:
                        fh.seek(-4, 2)
                        (trailer_size,) = struct.unpack("<I", fh.read(4))
            except OSError:
                trailer_size = 0
            if trailer_size:
                self._dsu_sys_size_edit.setText(str(trailer_size))
            self._dsu_type_lbl.setText(
                f"Pre-compressed GZIP ({size / (1024 * 1024):.1f} MB). "
                "Note: GZIP ISIZE trailer wraps at 4 GiB; click 'Measure Exact Size' if uncompressed image > 4 GiB."
            )
        else:
            size = path.stat().st_size
            self._dsu_sys_size_edit.setText(str(size))
            self._dsu_type_lbl.setText(
                f"Raw image ({size / (1024 * 1024):.1f} MB). Will auto-compress with gzip before pushing to /sdcard/Download/."
            )

    def _measure_gz_size(self) -> None:
        raw = self._dsu_img_edit.text().strip()
        if not raw or not Path(raw).is_file():
            return
        path = Path(raw)
        if path.suffix.lower() != ".gz":
            self._dsu_sys_size_edit.setText(str(path.stat().st_size))
            return
        self._dsu_status.setText("Measuring exact uncompressed GZIP stream size...")
        self._gz_size_worker = _GzipSizeWorker(path)
        self._gz_size_worker.measured.connect(self._on_gz_measured)
        self._gz_size_worker.failed.connect(lambda err: self._dsu_status.setText(f"Failed to measure: {err}"))
        self._gz_size_worker.start()

    def _on_gz_measured(self, size: int) -> None:
        self._dsu_sys_size_edit.setText(str(size))
        self._dsu_status.setText(f"Exact uncompressed size: {size:,} bytes")

    def _launch_dsu(self) -> None:
        raw = self._dsu_img_edit.text().strip()
        if not raw or not Path(raw).is_file():
            QMessageBox.information(self, "Missing Image", "Select a valid .img, .img.gz, or .gz GSI image first.")
            return
        src = Path(raw)
        userdata_gb = self._dsu_userdata_gb.value()
        userdata_bytes = userdata_gb * 1024 * 1024 * 1024

        sys_text = self._dsu_sys_size_edit.text().strip()
        if not sys_text.isdigit() or int(sys_text) <= 0:
            QMessageBox.information(
                self,
                "Invalid System Size",
                "Enter a valid uncompressed system image size in bytes (or click 'Measure Exact Size').",
            )
            return
        system_bytes = int(sys_text)

        is_gz = src.suffix.lower() == ".gz"
        action_note = (
            f"Push pre-compressed '{src.name}' to /sdcard/Download/ and start DSU VerificationActivity."
            if is_gz
            else f"Compress '{src.name}' with gzip into pulls/dsu/, push to /sdcard/Download/, and start DSU VerificationActivity."
        )
        reply = QMessageBox.warning(
            self,
            "Confirm DSU / GSI Launch",
            f"{action_note}\n\n"
            f"System Image Size : {system_bytes:,} bytes\n"
            f"Userdata Size     : {userdata_gb} GB ({userdata_bytes:,} bytes)\n\n"
            "Back up important data and verify bootloader state before proceeding.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        if is_gz:
            self._queue_dsu_adb(src, system_bytes, userdata_bytes)
        else:
            dest_gz = BASE_DIR / "pulls" / "dsu" / f"{src.name}.gz"
            self._pending_dsu_userdata = userdata_bytes
            self._btn_dsu_launch.setEnabled(False)
            self._dsu_progress.setValue(0)
            self._gz_compress_worker = _GzipCompressWorker(src, dest_gz)
            self._gz_compress_worker.progress_changed.connect(self._on_compress_progress)
            self._gz_compress_worker.finished_ok.connect(self._on_compress_finished)
            self._gz_compress_worker.failed.connect(self._on_compress_failed)
            self._gz_compress_worker.start()

    def _on_compress_progress(self, pct: int, msg: str) -> None:
        self._dsu_progress.setValue(pct)
        self._dsu_status.setText(msg)

    def _on_compress_finished(self, gz_path_str: str, uncompressed_bytes: int) -> None:
        self._btn_dsu_launch.setEnabled(True)
        self._dsu_sys_size_edit.setText(str(uncompressed_bytes))
        self._queue_dsu_adb(Path(gz_path_str), uncompressed_bytes, self._pending_dsu_userdata)

    def _on_compress_failed(self, err: str) -> None:
        self._btn_dsu_launch.setEnabled(True)
        self._dsu_status.setText(f"Compression failed: {err}")
        QMessageBox.critical(self, "GZIP Compression Failed", err)

    def _queue_dsu_adb(self, gz_path: Path, system_bytes: int, userdata_bytes: int) -> None:
        remote_path = f"/sdcard/Download/{gz_path.name}"
        file_uri = f"file:///storage/emulated/0/Download/{gz_path.name}"
        self._run_adb_queue([
            ["push", str(gz_path), remote_path],
            ["shell", "setprop", "persist.sys.fflag.override.settings_dynamic_system", "true"],
            [
                "shell",
                "am",
                "start-activity",
                "-n",
                "com.android.dynsystem/com.android.dynsystem.VerificationActivity",
                "-a",
                "android.os.image.action.START_INSTALL",
                "-d",
                file_uri,
                "--el",
                "KEY_USERDATA_SIZE",
                str(userdata_bytes),
                "--el",
                "KEY_SYSTEM_SIZE",
                str(system_bytes),
                "--el",
                "KEY_SYSTEM_IMAGE_SIZE",
                str(system_bytes),
            ],
        ])

    def _wipe_dsu(self) -> None:
        reply = QMessageBox.warning(
            self,
            "Confirm DSU Wipe",
            "Wipes the installed DSU guest system and userdata partitions via 'gsi_tool wipe'.\n\nProceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_adb(["shell", "gsi_tool", "wipe"])

    def _open_folder(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def shutdown(self) -> None:
        if self._gz_compress_worker is not None and self._gz_compress_worker.isRunning():
            self._gz_compress_worker.requestInterruption()
            self._gz_compress_worker.wait(1500)
        for worker in (self._pd_worker, self._gz_size_worker):
            if worker is not None and worker.isRunning():
                worker.wait(1000)
