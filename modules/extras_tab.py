from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.binaries import BASE_DIR
from ui.common import Card, make_scroll_page


class ExtrasTab(QWidget):
    def __init__(
        self,
        run_adb: Callable[[list[str]], None],
        run_adb_to_file: Callable[[list[str], Path], None],
        run_adb_queue: Callable[[list[list[str]]], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._run_adb = run_adb
        self._run_adb_to_file = run_adb_to_file
        self._run_adb_queue = run_adb_queue

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 6)
        root.setSpacing(8)

        tabs = QTabWidget()
        tabs.addTab(self._build_diag_tab(), "Porting Diagnostics")
        tabs.addTab(self._build_logs_tab(), "Logs / Captures")
        tabs.addTab(self._build_backup_tab(), "Root Backup / DSU")
        tabs.addTab(self._build_daemon_tab(), "ADB Daemon")
        root.addWidget(tabs)

    def _build_diag_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        diag_card = Card("ROM and Porting Inspection")
        grid = QGridLayout()
        grid.setSpacing(8)

        prop_cmd = (
            "for p in ro.product.model ro.product.device ro.build.version.release "
            "ro.build.version.sdk ro.boot.slot_suffix ro.boot.dynamic_partitions "
            "ro.crypto.state ro.boot.vbmeta.device_state ro.boot.verifiedbootstate; do "
            "echo \"$p = $(getprop $p)\"; done; "
            "echo \"SELinux = $(getenforce)\"; echo \"Kernel = $(uname -r)\""
        )

        root_env_cmd = (
            "su -c '"
            "echo \"UID: $(id)\"; "
            "which magisk >/dev/null 2>&1 && echo \"Magisk: $(magisk -v)\"; "
            "which ksud >/dev/null 2>&1 && echo \"KernelSU: $(ksud -V)\"; "
            "ls /data/adb/modules 2>/dev/null | sed \"s/^/Module: /\""
            "'"
        )

        actions = [
            ("Dump Key Device Props", ["shell", prop_cmd]),
            ("Root / Modules Check (Magisk/KSU)", ["shell", root_env_cmd]),
            ("Partition Layout (by-name)", ["shell", "ls", "-la", "/dev/block/by-name"]),
            ("Battery and Charging", ["shell", "dumpsys", "battery"]),
            ("Display / Refresh Modes", ["shell", "dumpsys display | grep -E 'mBaseDisplayInfo|SupportedModes|refreshRate'"]),
            ("Storage Usage (df -h)", ["shell", "df", "-h"]),
            ("Loaded Kernel Modules", ["shell", "su", "-c", "lsmod"]),
            ("USB Config Mode", ["shell", "getprop", "sys.usb.config"]),
        ]
        for idx, (label, args) in enumerate(actions):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, a=args: self._run_adb(a))
            grid.addWidget(btn, idx // 2, idx % 2)
        diag_card.body.addLayout(grid)
        layout.addWidget(diag_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _build_logs_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        log_card = Card("Log Capture (Saved to logs/)")
        grid = QGridLayout()
        grid.setSpacing(8)

        btn_logcat = QPushButton("Save Full Logcat")
        btn_logcat.setObjectName("PrimaryBtn")
        btn_logcat.clicked.connect(self._dump_logcat)

        btn_crash = QPushButton("Save Crash Buffer (-b crash)")
        btn_crash.clicked.connect(self._dump_crash)

        btn_dmesg = QPushButton("Save Root dmesg")
        btn_dmesg.clicked.connect(self._dump_dmesg)

        btn_pstore = QPushButton("Save Bootloop pstore (Root)")
        btn_pstore.clicked.connect(self._dump_pstore)

        btn_clear = QPushButton("Clear Device Logcat Buffer")
        btn_clear.setObjectName("DangerBtn")
        btn_clear.clicked.connect(lambda _=False: self._run_adb(["logcat", "-c"]))

        for idx, b in enumerate((btn_logcat, btn_crash, btn_dmesg, btn_pstore, btn_clear)):
            grid.addWidget(b, idx // 2, idx % 2)
        log_card.body.addLayout(grid)
        layout.addWidget(log_card)

        cap_card = Card("Screen Capture and Output Folder")
        row = QHBoxLayout()
        btn_shot = QPushButton("Take Screenshot (PNG)")
        btn_shot.setObjectName("AccentBtn")
        btn_shot.clicked.connect(self._take_screenshot)

        btn_open = QPushButton("Open logs/ Folder")
        btn_open.clicked.connect(self._open_logs_dir)

        row.addWidget(btn_shot)
        row.addWidget(btn_open)
        row.addStretch(1)
        cap_card.body.addLayout(row)
        layout.addWidget(cap_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _build_backup_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        bak_card = Card("Safe Read-Only Partition Backup (Requires Root)")
        row = QHBoxLayout()
        row.addWidget(QLabel("Partition:"))
        self._bak_part = QComboBox()
        self._bak_part.addItems(["boot", "init_boot", "vendor_boot", "vbmeta", "vbmeta_system", "dtbo", "recovery"])
        self._bak_part.setMinimumWidth(160)

        btn_bak = QPushButton("Dump Active Slot / Pull to pulls/backups/")
        btn_bak.setObjectName("PrimaryBtn")
        btn_bak.clicked.connect(self._backup_partition)

        row.addWidget(self._bak_part)
        row.addWidget(btn_bak)
        row.addStretch(1)
        bak_card.body.addLayout(row)
        layout.addWidget(bak_card)

        dsu_card = Card("DSU / Dynamic System Controls")
        dr = QHBoxLayout()
        for label, args in (
            ("DSU Status", ["shell", "gsi_tool", "status"]),
            ("Disable Active DSU", ["shell", "gsi_tool", "disable"]),
            ("Wipe DSU Install", ["shell", "gsi_tool", "wipe"]),
        ):
            btn = QPushButton(label)
            if "Wipe" in label:
                btn.setObjectName("DangerBtn")
            btn.clicked.connect(lambda _=False, a=args: self._run_adb(a))
            dr.addWidget(btn)
        dr.addStretch(1)
        dsu_card.body.addLayout(dr)
        layout.addWidget(dsu_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _build_daemon_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        srv_card = Card("ADB Daemon Maintenance")
        sr = QHBoxLayout()
        for label, args in (
            ("Kill Server", ["kill-server"]),
            ("Start Server", ["start-server"]),
            ("Switch to USB", ["usb"]),
            ("Reconnect Offline", ["reconnect", "offline"]),
            ("ADB Version", ["version"]),
        ):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, a=args: self._run_adb(a))
            sr.addWidget(btn)
        sr.addStretch(1)
        srv_card.body.addLayout(sr)
        layout.addWidget(srv_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _backup_partition(self) -> None:
        part = self._bak_part.currentText().strip()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        remote_tmp = f"/sdcard/yau_backup_{part}_{ts}.img"
        local_dir = BASE_DIR / "pulls" / "backups"
        local_dir.mkdir(parents=True, exist_ok=True)

        # Read-only dd from active slot (or non-slotted fallback) -> /sdcard -> pull -> cleanup
        dump_cmd = (
            f"SLOT=$(getprop ro.boot.slot_suffix); "
            f"SRC=/dev/block/by-name/{part}${{SLOT}}; "
            f"[ -e \"$SRC\" ] || SRC=/dev/block/by-name/{part}; "
            f"echo \"Dumping $SRC -> {remote_tmp}\"; "
            f"su -c \"dd if=$SRC of={remote_tmp} bs=4096\""
        )
        self._run_adb_queue([
            ["shell", dump_cmd],
            ["pull", remote_tmp, str(local_dir)],
            ["shell", "rm", "-f", remote_tmp],
        ])

    def _dump_logcat(self) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._run_adb_to_file(["logcat", "-d", "-v", "time"], BASE_DIR / "logs" / f"logcat_{ts}.txt")

    def _dump_crash(self) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._run_adb_to_file(["logcat", "-b", "crash", "-d", "-v", "time"], BASE_DIR / "logs" / f"crash_{ts}.txt")

    def _dump_dmesg(self) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._run_adb_to_file(["shell", "su", "-c", "dmesg"], BASE_DIR / "logs" / f"dmesg_{ts}.txt")

    def _dump_pstore(self) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._run_adb_to_file(
            ["shell", "su", "-c", "cat /sys/fs/pstore/console-ramoops* 2>/dev/null || echo 'No pstore ramoops found'"],
            BASE_DIR / "logs" / f"pstore_{ts}.txt",
        )

    def _take_screenshot(self) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._run_adb_to_file(["exec-out", "screencap", "-p"], BASE_DIR / "logs" / f"screenshot_{ts}.png")

    def _open_logs_dir(self) -> None:
        logs_dir = BASE_DIR / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir)))
