from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import (
    QCloseEvent, QColor, QDragEnterEvent, QIcon, QResizeEvent, QShowEvent, QTextCharFormat, QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.binaries import APP_VERSION, BASE_DIR, RESOURCE_DIR, Binaries, split_cli_args
from core.device_monitor import DeviceInfo, DeviceMonitor
from core.runner import CommandJob, CommandRunner
from core.settings import Settings
from core.updater import Release, UpdateCheckWorker, cleanup_update_backup
from modules.adb_tab import AdbTab
from modules.extras_tab import ExtrasTab
from modules.fastboot_tab import FastbootTab
from modules.logcat_tab import LogcatTab
from modules.rom_tools_tab import RomToolsTab
from modules.scrcpy_tab import ScrcpyTab
from ui.binary_dialog import BinaryManagerDialog
from ui.common import DARK_QSS, DropOverlay, ToastBanner
from ui.icons import navigation_icon
from ui.update_dialog import UpdateDialog
from ui.win_dwm import apply_title_bar

LOG_COLORS = {
    "cmd": QColor("#38BDF8"),
    "out": QColor("#CBD5E1"),
    "ok": QColor("#34D399"),
    "warn": QColor("#FBBF24"),
    "err": QColor("#F87171"),
    "info": QColor("#94A3B8"),
}


def _zip_contains_payload(zip_path: Path) -> bool:
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            return any(Path(name).name.lower() == "payload.bin" for name in zf.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


class MainWindow(QMainWindow):
    def __init__(self, *, start_background_tasks: bool = True) -> None:
        super().__init__()
        self.setWindowTitle(f"Yuri's Android Utility v{APP_VERSION}")
        self.resize(1220, 790)
        self.setAcceptDrops(True)

        self._bin = Binaries()
        self._runner = CommandRunner(self._bin, self)
        self._monitor = DeviceMonitor(self._bin, interval_sec=1.5)
        self._devices: list[DeviceInfo] = []
        self._settings = Settings.load()
        self._update_check: UpdateCheckWorker | None = None
        self._update_dialog: UpdateDialog | None = None
        self._manual_update = False
        self._deferred_release: Release | None = None
        self._managing_binaries = False
        self._closing = False

        self._build_ui()
        self._toast = ToastBanner(self.centralWidget())
        self._drop_overlay = DropOverlay(self)
        self._drop_overlay.files_dropped.connect(self._handle_dropped_files)
        self._wire_signals()
        self._refresh_binary_badge()
        if not start_background_tasks:
            return
        self._monitor.start()

        # Prompt Binary Manager on first launch if any binary is missing
        if self._bin.missing():
            QTimer.singleShot(250, self, lambda: self._open_binary_manager(first_launch=True))
        QTimer.singleShot(1500, self, self._startup_update_check)

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Persistent Top Bar
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(16, 10, 16, 10)
        tb.setSpacing(10)

        title = QLabel("YURI'S ANDROID UTILITY")
        title.setStyleSheet("font-size: 15px; font-weight: 800; color: #38BDF8; letter-spacing: 1px;")
        ver_pill = QLabel(f"v{APP_VERSION}")
        ver_pill.setStyleSheet(
            "background-color: #132238; color: #7DD3FC; border: 1px solid #1E3A5F; "
            "border-radius: 9px; padding: 2px 7px; font-size: 11px; font-weight: 700;"
        )

        self._conn_pill = QLabel("NO DEVICE")
        self._set_conn_pill("NO DEVICE", "#64748B", "#141B29", "#243146")

        self._device_combo = QComboBox()
        self._device_combo.setMinimumWidth(300)
        self._device_combo.addItem("Waiting for USB / Wireless device...")
        self._device_combo.currentIndexChanged.connect(self._update_conn_pill)

        self._chk_auto = QCheckBox("Auto-Detect")
        self._chk_auto.setChecked(True)
        self._chk_auto.toggled.connect(self._monitor.set_auto_enabled)

        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(lambda _=False: self._monitor.trigger_refresh(manual=True))

        # Terminal Dropdown Button
        btn_term = QPushButton("Terminal  ▾")
        btn_term.setObjectName("AccentBtn")
        term_menu = QMenu(btn_term)
        term_menu.addAction("Terminal (CMD)", lambda: self._launch_terminal("cmd", admin=False))
        term_menu.addAction("Admin Terminal (CMD)", lambda: self._launch_terminal("cmd", admin=True))
        term_menu.addSeparator()
        term_menu.addAction("PowerShell", lambda: self._launch_terminal("pwsh", admin=False))
        term_menu.addAction("Admin PowerShell", lambda: self._launch_terminal("pwsh", admin=True))
        btn_term.setMenu(term_menu)

        tb.addWidget(title)
        tb.addWidget(ver_pill)
        tb.addStretch(1)
        tb.addWidget(self._conn_pill)
        tb.addWidget(self._device_combo)
        tb.addWidget(self._chk_auto)
        tb.addWidget(btn_refresh)
        tb.addWidget(btn_term)
        outer.addWidget(top_bar)

        # Body: Left Sidebar + Right Main Splitter
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        side_wrap = QFrame()
        side_wrap.setObjectName("SidebarWrap")
        side_wrap.setFixedWidth(200)
        side_layout = QVBoxLayout(side_wrap)
        side_layout.setContentsMargins(10, 12, 10, 12)
        side_layout.setSpacing(4)

        nav_hdr = QLabel("MODULES")
        nav_hdr.setStyleSheet("color: #475569; font-size: 11px; font-weight: 700; letter-spacing: 1px; padding: 2px 10px 6px 10px;")
        side_layout.addWidget(nav_hdr)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: list[QPushButton] = []

        self._stack = QStackedWidget()
        self._adb_tab = AdbTab(self._bin, self._selected_adb_serial, self._run_adb, self._run_powershell)
        self._fastboot_tab = FastbootTab(self._run_fastboot, self._run_fastboot_queue)
        self._scrcpy_tab = ScrcpyTab(
            self._launch_scrcpy, self._runner.kill_sessions, binaries=self._bin, settings=self._settings,
            selected_device=self._selected_device, launch_wireless=self._launch_wireless_scrcpy,
            is_busy=lambda: self._runner.is_busy or self._managing_binaries,
        )
        self._logcat_tab = LogcatTab(self._bin, self._selected_adb_serial, self._append_log)
        self._rom_tools_tab = RomToolsTab(
            self._bin,
            self._run_tool,
            self._run_adb,
            self._run_adb_queue,
            lambda: self._open_binary_manager(first_launch=False),
            self._append_log,
        )
        self._extras_tab = ExtrasTab(self._run_adb, self._run_adb_to_file, self._run_adb_queue)

        for idx, (name, tab) in enumerate((
            ("ADB", self._adb_tab),
            ("Fastboot", self._fastboot_tab),
            ("Scrcpy", self._scrcpy_tab),
            ("Logcat", self._logcat_tab),
            ("ROM Tools", self._rom_tools_tab),
            ("Extras", self._extras_tab),
        )):
            btn = QPushButton(name)
            btn.setObjectName("NavBtn")
            btn.setIcon(navigation_icon(name))
            btn.setIconSize(QSize(16, 16))
            btn.setCheckable(True)
            btn.setFixedHeight(40)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._nav_group.addButton(btn, idx)
            self._nav_buttons.append(btn)
            side_layout.addWidget(btn)
            self._stack.addWidget(tab)

        self._nav_buttons[0].setChecked(True)
        side_layout.addStretch(1)

        self._bin_btn = QPushButton("● BINARIES")
        self._bin_btn.setObjectName("BinStatusBtn")
        self._bin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bin_btn.clicked.connect(lambda _=False: self._open_binary_manager(first_launch=False))
        side_layout.addWidget(self._bin_btn)
        self._update_btn = QPushButton("Check Updates")
        self._update_btn.setObjectName("BinStatusBtn")
        self._update_btn.clicked.connect(lambda: self._check_updates(manual=True))
        side_layout.addWidget(self._update_btn)
        body.addWidget(side_wrap)

        self._splitter = QSplitter(Qt.Orientation.Vertical)
        self._splitter.addWidget(self._stack)
        self._splitter.setChildrenCollapsible(False)
        self._console_expanded_height = 230

        # Bottom Live Output Console + Inline CLI
        self._console_wrap = QWidget()
        self._console_wrap.setObjectName("PageBody")
        cl = QVBoxLayout(self._console_wrap)
        cl.setContentsMargins(12, 8, 12, 10)
        cl.setSpacing(6)

        self._console = QPlainTextEdit()
        self._console.setObjectName("Console")
        self._console.setReadOnly(True)
        self._console.setAcceptDrops(False)
        self._console.setMaximumBlockCount(6000)

        ch = QHBoxLayout()
        self._console_header = ch
        con_lbl = QLabel("LIVE OUTPUT CONSOLE")
        con_lbl.setStyleSheet("color: #64748B; font-size: 11px; font-weight: 700; letter-spacing: 0.8px;")
        ch.addWidget(con_lbl)
        ch.addStretch(1)

        self._abort_btn = QPushButton("Abort Task")
        self._abort_btn.setObjectName("DangerBtn")
        self._abort_btn.setEnabled(False)
        self._abort_btn.clicked.connect(self._runner.abort)

        save_btn = QPushButton("Save Log")
        save_btn.clicked.connect(self._save_console_log)

        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self._console.clear)
        self._console_toggle = QPushButton("Collapse Console")
        self._console_toggle.clicked.connect(self._toggle_console)

        ch.addWidget(self._abort_btn)
        ch.addWidget(save_btn)
        ch.addWidget(clear_btn)
        ch.addWidget(self._console_toggle)
        cl.addLayout(ch)
        cl.addWidget(self._console, 1)

        self._cli_row = QWidget()
        cli_row = QHBoxLayout(self._cli_row)
        cli_row.setContentsMargins(0, 0, 0, 0)
        self._cli_tool = QComboBox()
        self._cli_tool.addItems(["adb", "fastboot", "scrcpy"])
        self._cli_tool.setFixedWidth(98)

        self._cli_input = QLineEdit()
        self._cli_input.setPlaceholderText("Run any custom command inline (e.g. devices -l  |  getvar product  |  --version)")
        self._cli_input.setAcceptDrops(False)
        self._cli_input.returnPressed.connect(self._run_inline_cli)

        cli_run = QPushButton("Run")
        cli_run.setObjectName("PrimaryBtn")
        cli_run.clicked.connect(self._run_inline_cli)

        cli_row.addWidget(self._cli_tool)
        cli_row.addWidget(self._cli_input, 1)
        cli_row.addWidget(cli_run)
        cl.addWidget(self._cli_row)

        self._splitter.addWidget(self._console_wrap)
        self._splitter.setStretchFactor(0, 1)
        body.addWidget(self._splitter, 1)
        outer.addLayout(body, 1)
        self._set_console_collapsed(self._settings.console_collapsed)

    def _wire_signals(self) -> None:
        self._nav_group.idClicked.connect(self._stack.setCurrentIndex)
        self._monitor.devices_updated.connect(self._on_devices_updated)
        self._monitor.diagnostic_logged.connect(self._append_log)
        self._runner.log_chunk.connect(self._append_log)
        self._runner.busy_changed.connect(self._on_busy_changed)
        self._runner.sessions_changed.connect(self._scrcpy_tab.set_session_count)
        self._scrcpy_tab.notice.connect(self._notify)
        self._fastboot_tab.profile_saved.connect(
            lambda path: self._notify(f"Profile saved to {path}", "ok")
        )

    def _set_console_collapsed(self, collapsed: bool) -> None:
        if collapsed and self.isVisible():
            self._console_expanded_height = self._splitter.sizes()[1]
        self._console.setVisible(not collapsed)
        self._cli_row.setVisible(not collapsed)
        self._console_toggle.setText("Expand Console" if collapsed else "Collapse Console")
        split_handle = self._splitter.handle(1)
        if split_handle is not None:
            split_handle.setEnabled(not collapsed)
        if collapsed:
            margins = self._console_wrap.layout().contentsMargins()
            height = self._console_header.sizeHint().height() + margins.top() + margins.bottom()
            self._console_wrap.setMaximumHeight(height)
            self._splitter.setSizes([max(1, self._splitter.height() - height), height])
        else:
            self._console_wrap.setMaximumHeight(16777215)
            self._splitter.setSizes([max(1, self._splitter.height() - self._console_expanded_height),
                                     self._console_expanded_height])

    def _toggle_console(self) -> None:
        collapsed = not self._console.isHidden()
        self._set_console_collapsed(collapsed)
        try:
            self._settings.update(console_collapsed=collapsed)
        except OSError as exc:
            self._notify(f"Could not save console preference. {exc}", "warn")

    def _notify(self, message: str, level: str = "info") -> None:
        self._append_log(f"[{level.upper()}] {message}\n", level)
        self._toast.show_message(message)

    def _startup_update_check(self) -> None:
        if self._settings.auto_check_updates:
            self._check_updates(manual=False)

    def _check_updates(self, *, manual: bool) -> None:
        if self._closing or self._update_check or self._update_dialog:
            return
        self._manual_update = manual
        self._update_btn.setEnabled(False)
        self._update_btn.setText("Checking Updates…")
        self._update_check = UpdateCheckWorker(self)
        self._update_check.checked.connect(self._show_update_result)
        self._update_check.failed.connect(self._update_failed)
        self._update_check.finished.connect(self._update_check_finished)
        self._update_check.start()

    def _show_update_result(self, release: Release | None) -> None:
        if self._closing:
            return
        if release and (self._manual_update or release.tag != self._settings.skipped_version):
            self._update_btn.setText("Update Available")
            if self._managing_binaries:
                self._deferred_release = release
            else:
                self._open_update_dialog(release)
        elif not release and self._manual_update:
            self._notify(f"v{APP_VERSION} is up to date.", "ok")
            self._open_update_dialog(None)

    def _update_failed(self, error: str) -> None:
        if self._manual_update and not self._closing:
            self._open_update_dialog(None, check_error=error)
        self._append_log(f"[WARN] Update check failed. {error}\n", "warn")

    def _update_check_finished(self) -> None:
        self._update_check.deleteLater()
        self._update_check = None
        self._update_btn.setEnabled(True)
        if self._update_btn.text() == "Checking Updates…":
            self._update_btn.setText("Check Updates")
        if self._closing:
            self.close()

    def _open_update_dialog(self, release: Release | None, *, check_error: str = "") -> None:
        dialog = UpdateDialog(self._settings, release, self, check_error=check_error)
        self._update_dialog = dialog
        dialog.finished.connect(self._update_dialog_finished)
        dialog.restart_requested.connect(self.close)
        dialog.open()

    def _update_dialog_finished(self) -> None:
        self._update_dialog.deleteLater()
        self._update_dialog = None
        self._update_btn.setText("Check Updates")

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        apply_title_bar(int(self.winId()))

    def _switch_module(self, idx: int) -> None:
        self._nav_buttons[idx].setChecked(True)
        self._stack.setCurrentIndex(idx)

    def _drop_context_hint(self) -> str:
        if self._stack.currentWidget() is self._rom_tools_tab:
            sub = self._rom_tools_tab.current_subtab_index()
            if sub == 0:
                return "rom_payload"
            if sub == 1:
                return "rom_boot"
            if sub == 2:
                return "rom_dsu"
        return ""

    # Whole-Window Drag and Drop
    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_drop_overlay") and self._drop_overlay.isVisible():
            self._drop_overlay.resize(self.size())

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            files = [u.toLocalFile() for u in event.mimeData().urls() if Path(u.toLocalFile()).is_file()]
            if files:
                self._drop_overlay.show_for_files(files, context_hint=self._drop_context_hint())
                event.acceptProposedAction()
                return
        event.ignore()

    def _handle_dropped_files(self, files: list[str]) -> None:
        paths = [Path(f) for f in files]
        exts = {p.suffix.lower() for p in paths}
        hint = self._drop_context_hint()

        if paths[0].name.lower() == "payload.bin":
            self._switch_module(4)
            self._rom_tools_tab.load_dropped_payload(files[0])
            self._append_log(f"[INFO] Loaded payload.bin into ROM Tools Payload Dumper: {paths[0]}\n", "info")
        elif exts == {".apk"}:
            self._switch_module(0)
            self._adb_tab.load_dropped_apks(files)
            self._append_log(f"[INFO] Dropped {len(files)} APK file(s).\n", "info")
        elif exts == {".gz"}:
            self._switch_module(4)
            self._rom_tools_tab.load_dropped_dsu(files[0])
            self._append_log(f"[INFO] Loaded GSI archive into DSU / GSI Launcher: {paths[0].name}\n", "info")
        elif exts <= {".img", ".bin"}:
            if hint == "rom_boot":
                self._switch_module(4)
                self._rom_tools_tab.load_dropped_boot_image(files[0])
                self._append_log(f"[INFO] Inspecting image in ROM Tools: {paths[0].name}\n", "info")
            elif hint == "rom_dsu":
                self._switch_module(4)
                self._rom_tools_tab.load_dropped_dsu(files[0])
                self._append_log(f"[INFO] Loaded GSI image into DSU / GSI Launcher: {paths[0].name}\n", "info")
            else:
                self._switch_module(1)
                guessed = self._fastboot_tab.load_dropped_image(files[0])
                note = f" (auto-selected partition: {guessed})" if guessed else ""
                self._append_log(f"[INFO] Loaded image into Fastboot: {paths[0].name}{note}\n", "info")
        elif exts == {".zip"}:
            if hint == "rom_payload":
                self._switch_module(4)
                self._rom_tools_tab.load_dropped_payload(files[0])
                self._append_log(f"[INFO] Loaded OTA ZIP into Payload Dumper: {paths[0].name}\n", "info")
                return

            has_payload = _zip_contains_payload(paths[0])
            box = QMessageBox(self)
            box.setWindowTitle("Route Dropped ZIP")
            note = " (payload.bin detected inside)" if has_payload else ""
            box.setText(f"How would you like to open '{paths[0].name}'{note}?")
            btn_sideload = box.addButton("ADB Sideload", QMessageBox.ButtonRole.AcceptRole)
            btn_payload = box.addButton("Payload Dumper", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(btn_payload if has_payload else btn_sideload)
            box.exec()

            clicked = box.clickedButton()
            if clicked == btn_sideload:
                self._switch_module(0)
                self._adb_tab.load_dropped_zip(files[0])
                self._append_log(f"[INFO] Loaded ZIP into ADB Sideload: {paths[0].name}\n", "info")
            elif clicked == btn_payload:
                self._switch_module(4)
                self._rom_tools_tab.load_dropped_payload(files[0])
                self._append_log(f"[INFO] Loaded OTA ZIP into Payload Dumper: {paths[0].name}\n", "info")
        else:
            self._switch_module(0)
            self._adb_tab.load_dropped_push(files[0])
            self._append_log(f"[INFO] Loaded file into ADB Push: {paths[0].name}\n", "info")

    # Binary Manager
    def _refresh_binary_badge(self) -> None:
        missing = self._bin.missing()
        if not missing:
            self._bin_btn.setText("● BINARIES READY  (Manage)")
            self._bin_btn.setStyleSheet("color: #34D399;")
        else:
            self._bin_btn.setText(f"● MISSING: {', '.join(missing)}")
            self._bin_btn.setStyleSheet("color: #F87171;")

    def _open_binary_manager(self, first_launch: bool) -> None:
        if self._closing:
            return
        self._managing_binaries = True
        self._monitor.set_paused(True)
        self._scrcpy_tab.foreground_changed()
        dlg = BinaryManagerDialog(self._bin, first_launch=first_launch, parent=self)
        dlg.exec()
        self._bin.refresh()
        self._refresh_binary_badge()
        self._rom_tools_tab.refresh_binary_paths()
        self._managing_binaries = False
        self._monitor.set_paused(False)
        self._scrcpy_tab.foreground_changed()
        if dlg.updated:
            self._append_log("[OK] Local binaries updated and reloaded.\n", "ok")
        if self._deferred_release:
            release, self._deferred_release = self._deferred_release, None
            self._open_update_dialog(release)

    # Terminal Launcher Menu
    def _launch_terminal(self, shell_type: str, admin: bool) -> None:
        if os.name != "nt":
            self._append_log("[INFO] Terminal menu is configured for Windows.\n", "info")
            return

        env = self._bin.terminal_env()
        extra_path = ";".join(self._bin.extra_path_entries())
        base_str = str(BASE_DIR)

        if shell_type == "cmd":
            if not admin:
                subprocess.Popen(
                    ["cmd.exe", "/k", "title Yuri's Android Utility CMD && echo Platform-Tools and Scrcpy loaded on PATH."],
                    cwd=base_str,
                    env=env,
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                )
            else:
                path_part = f"set PATH={extra_path};%PATH% && " if extra_path else ""
                params = f'/k "title Yuri\'s Android Utility [ADMIN CMD] && {path_part}cd /d {base_str} && echo [ADMIN] Platform-Tools and Scrcpy loaded on PATH."'
                ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", params, base_str, 1)
        else:
            ps_exe = shutil.which("pwsh") or "powershell.exe"
            if not admin:
                cmd = "$Host.UI.RawUI.WindowTitle='Yuri''s Android Utility PowerShell'; Write-Host 'Platform-Tools and Scrcpy loaded on PATH.' -ForegroundColor Cyan"
                subprocess.Popen(
                    [ps_exe, "-NoExit", "-Command", cmd],
                    cwd=base_str,
                    env=env,
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                )
            else:
                safe_extra = extra_path.replace("'", "''")
                safe_base = base_str.replace("'", "''")
                path_set = f"$env:PATH='{safe_extra};' + $env:PATH; " if safe_extra else ""
                cmd = (
                    f"{path_set}Set-Location -LiteralPath '{safe_base}'; "
                    "$Host.UI.RawUI.WindowTitle='Yuri''s Android Utility [ADMIN PS]'; "
                    "Write-Host '[ADMIN] Platform-Tools and Scrcpy loaded on PATH.' -ForegroundColor Cyan"
                )
                ctypes.windll.shell32.ShellExecuteW(None, "runas", ps_exe, f'-NoExit -Command "{cmd}"', base_str, 1)

    # Device / Command Routing
    def _set_conn_pill(self, text: str, fg: str, bg: str, border: str) -> None:
        self._conn_pill.setText(text)
        self._conn_pill.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            "border-radius: 10px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )

    def _update_conn_pill(self) -> None:
        dev = self._selected_device()
        if not dev:
            self._set_conn_pill("NO DEVICE", "#64748B", "#141B29", "#243146")
            return
        if dev.transport == "fastboot":
            self._set_conn_pill("FASTBOOT", "#38BDF8", "#0E2538", "#0284C7")
        elif dev.state in ("unauthorized", "offline"):
            self._set_conn_pill(dev.state.upper(), "#FBBF24", "#2B2110", "#B45309")
        else:
            self._set_conn_pill(f"ADB · {dev.state.upper()}", "#34D399", "#0E2921", "#059669")

    def _selected_device(self) -> DeviceInfo | None:
        idx = self._device_combo.currentIndex()
        if 0 <= idx < len(self._devices):
            return self._devices[idx]
        return None

    def _selected_adb_serial(self) -> str | None:
        dev = self._selected_device()
        return dev.serial if (dev and dev.transport == "adb") else None

    def _prepend_serial(self, expected_transport: str, args: list[str]) -> list[str]:
        dev = self._selected_device()
        if dev and dev.transport == expected_transport:
            return ["-s", dev.serial, *args]
        return args

    def _run_adb(self, args: list[str]) -> None:
        global_cmds = {"kill-server", "start-server", "connect", "pair", "disconnect", "reconnect", "devices", "version"}
        final = args if (args and args[0] in global_cmds) else self._prepend_serial("adb", args)
        self._runner.run(self._bin.adb, final)

    def _run_adb_queue(self, arg_lists: list[list[str]]) -> None:
        jobs = [CommandJob(self._bin.adb, self._prepend_serial("adb", args)) for args in arg_lists]
        self._runner.run_queue(jobs)

    def _run_adb_to_file(self, args: list[str], dest: Path) -> None:
        final = self._prepend_serial("adb", args)
        self._runner.run(self._bin.adb, final, output_file=dest)

    def _run_tool(
        self,
        executable: str | None,
        args: list[str],
        working_dir: Path | None = None,
        display_label: str = "",
    ) -> None:
        self._runner.run(executable, args, display_label=display_label, working_dir=working_dir)

    def _run_powershell(self, script: str, label: str) -> None:
        ps_exe = shutil.which("powershell.exe") or "powershell.exe"
        self._runner.run(ps_exe, ["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], display_label=label)

    def _run_fastboot(self, args: list[str]) -> None:
        global_cmds = {"devices", "--version", "-h", "--help"}
        final = args if (args and args[0] in global_cmds) else self._prepend_serial("fastboot", args)
        self._runner.run(self._bin.fastboot, final)

    def _run_fastboot_queue(self, arg_lists: list[list[str]]) -> None:
        jobs = [CommandJob(self._bin.fastboot, self._prepend_serial("fastboot", args)) for args in arg_lists]
        self._runner.run_queue(jobs)

    def _launch_scrcpy(self, args: list[str]) -> None:
        final = self._prepend_serial("adb", args)
        self._runner.launch_session(self._bin.scrcpy, final, tag="scrcpy")

    def _launch_wireless_scrcpy(self, endpoint: str, args: list[str], started: Callable[[], None]) -> bool:
        return self._runner.launch_session(
            self._bin.scrcpy, ["-s", endpoint, *args], tag="scrcpy", on_started=started,
        )

    def _run_inline_cli(self) -> None:
        raw = self._cli_input.text().strip()
        if not raw:
            return
        try:
            args = split_cli_args(raw)
        except ValueError as exc:
            self._append_log(f"[ERROR] Invalid command quotes: {exc}\n", "err")
            return
        tool = self._cli_tool.currentText()
        if tool == "adb":
            self._run_adb(args)
        elif tool == "fastboot":
            self._run_fastboot(args)
        else:
            self._launch_scrcpy(args)
        self._cli_input.clear()

    def _save_console_log(self) -> None:
        logs_dir = BASE_DIR / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = logs_dir / f"console_{ts}.txt"
        dest.write_text(self._console.toPlainText(), encoding="utf-8")
        self._append_log(f"[OK] Saved console output to {dest}\n", "ok")

    def _on_devices_updated(self, devices: list[DeviceInfo]) -> None:
        prev = self._selected_device()
        prev_serial = prev.serial if prev else None
        self._devices = devices

        self._device_combo.blockSignals(True)
        self._device_combo.clear()
        if not devices:
            self._device_combo.addItem("Waiting for USB / Wireless device...")
            self._device_combo.blockSignals(False)
            self._update_conn_pill()
            self._scrcpy_tab.devices_updated(devices)
            return

        selected_idx = 0
        for i, dev in enumerate(devices):
            self._device_combo.addItem(dev.label)
            if dev.serial == prev_serial:
                selected_idx = i
        self._device_combo.setCurrentIndex(selected_idx)
        self._device_combo.blockSignals(False)
        self._update_conn_pill()
        self._scrcpy_tab.devices_updated(devices)

    def _on_busy_changed(self, busy: bool) -> None:
        self._abort_btn.setEnabled(busy)
        self._monitor.set_paused(busy)
        self._scrcpy_tab.foreground_changed()

    def _append_log(self, text: str, level: str) -> None:
        cursor = self._console.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = QTextCharFormat()
        fmt.setForeground(LOG_COLORS.get(level, LOG_COLORS["out"]))
        cursor.setCharFormat(fmt)
        cursor.insertText(text)
        self._console.setTextCursor(cursor)
        self._console.ensureCursorVisible()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closing = True
        if self._update_check is not None:
            event.ignore()
            return
        self._scrcpy_tab.shutdown()
        self._logcat_tab.shutdown()
        self._rom_tools_tab.shutdown()
        self._monitor.stop()
        self._monitor.wait()
        self._runner.shutdown()
        event.accept()


def main() -> int:
    self_check = "--self-check" in sys.argv[1:]
    if self_check:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv[:1] if self_check else sys.argv)
    app.setApplicationVersion(APP_VERSION)
    icon = QIcon(str(RESOURCE_DIR / "assets" / "app_icon.png"))
    app.setWindowIcon(icon)
    font = app.font()
    font.setFamilies(["SF Pro Display", "Segoe UI Variable", "Segoe UI", "sans-serif"])
    app.setFont(font)
    app.setStyleSheet(DARK_QSS)
    if self_check:
        win = MainWindow(start_background_tasks=False)
        return int(icon.pixmap(32).isNull() or win.centralWidget() is None)
    win = MainWindow()
    win.show()
    cleanup_update_backup()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
