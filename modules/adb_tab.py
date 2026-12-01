from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.binaries import BASE_DIR, Binaries
from ui.common import Card, make_file_picker, make_folder_picker, make_scroll_page

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class _PackageFetchWorker(QThread):
    loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, adb_exe: str, serial: str | None, flag: str) -> None:
        super().__init__()
        self._adb = adb_exe
        self._serial = serial
        self._flag = flag

    def run(self) -> None:
        cmd = [self._adb]
        if self._serial:
            cmd.extend(["-s", self._serial])
        cmd.extend(["shell", "pm", "list", "packages"])
        if self._flag:
            cmd.append(self._flag)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW)
            if proc.returncode != 0:
                self.failed.emit((proc.stderr or proc.stdout).strip() or "Failed to query packages.")
                return
            pkgs = sorted(
                line.replace("package:", "", 1).strip()
                for line in proc.stdout.splitlines()
                if line.strip().startswith("package:")
            )
            self.loaded.emit(pkgs)
        except (OSError, subprocess.SubprocessError) as exc:
            self.failed.emit(str(exc))


class AdbTab(QWidget):
    def __init__(
        self,
        binaries: Binaries,
        get_adb_serial: Callable[[], str | None],
        run_adb: Callable[[list[str]], None],
        run_powershell: Callable[[str, str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._bin = binaries
        self._get_adb_serial = get_adb_serial
        self._run_adb = run_adb
        self._run_ps = run_powershell
        self._all_packages: list[str] = []
        self._pkg_worker: _PackageFetchWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 6)
        root.setSpacing(8)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_power_shell_tab(), "Power / Shell")
        self._tabs.addTab(self._build_apps_tab(), "Apps / Packages")
        self._tabs.addTab(self._build_files_mtp_tab(), "Files / MTP / Sideload")
        self._tabs.addTab(self._build_wireless_tab(), "Wireless ADB")
        root.addWidget(self._tabs)

    # External Drop Helpers
    def load_dropped_apks(self, paths: list[str]) -> None:
        self._tabs.setCurrentIndex(1)
        if len(paths) == 1:
            self._apk_path.setText(paths[0])
            reply = QMessageBox.question(
                self,
                "Install Dropped APK",
                f"Install {Path(paths[0]).name} now with current flags?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._install_apk()
        else:
            names = "\n".join(Path(p).name for p in paths)
            reply = QMessageBox.question(
                self,
                "Install Split APKs",
                f"Install {len(paths)} dropped APK files via install-multiple?\n\n{names}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._run_adb(["install-multiple", *self._apk_flags(), *paths])

    def load_dropped_zip(self, path: str) -> None:
        self._tabs.setCurrentIndex(2)
        self._zip_path.setText(path)

    def load_dropped_push(self, path: str) -> None:
        self._tabs.setCurrentIndex(2)
        self._push_local.setText(path)

    def _build_power_shell_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        reboot_card = Card("Reboot Targets")
        grid = QGridLayout()
        grid.setSpacing(8)
        targets = [
            ("Reboot System", ["reboot"]),
            ("Recovery", ["reboot", "recovery"]),
            ("Bootloader", ["reboot", "bootloader"]),
            ("Fastbootd", ["reboot", "fastboot"]),
            ("EDL Mode", ["reboot", "edl"]),
            ("Soft Reboot (Root)", ["shell", "su", "-c", "setprop ctl.restart zygote"]),
            ("Shutdown", ["shell", "reboot", "-p"]),
            ("Wait for Device", ["wait-for-device"]),
        ]
        for idx, (label, args) in enumerate(targets):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, a=args: self._run_adb(a))
            grid.addWidget(btn, idx // 4, idx % 4)
        reboot_card.body.addLayout(grid)
        layout.addWidget(reboot_card)

        root_card = Card("ADB Root / System Daemon (userdebug / eng / patched adbd)")
        rgrid = QGridLayout()
        rgrid.setSpacing(8)
        root_btns = [
            ("adb root", ["root"], False),
            ("adb unroot", ["unroot"], False),
            ("adb remount (RW)", ["remount"], True),
            ("adb disable-verity", ["disable-verity"], True),
        ]
        for idx, (label, args, warn) in enumerate(root_btns):
            btn = QPushButton(label)
            if warn:
                btn.setObjectName("DangerBtn")
                btn.clicked.connect(lambda _=False, a=args, lbl=label: self._confirm_adb_sys(lbl, a))
            else:
                btn.clicked.connect(lambda _=False, a=args: self._run_adb(a))
            rgrid.addWidget(btn, 0, idx)
        root_card.body.addLayout(rgrid)
        layout.addWidget(root_card)

        shell_card = Card("Quick ADB Shell")
        row = QHBoxLayout()
        self._shell_edit = QLineEdit()
        self._shell_edit.setPlaceholderText("e.g. getprop ro.product.device  |  wm density  |  dumpsys battery")
        self._shell_edit.setAcceptDrops(False)
        self._shell_edit.returnPressed.connect(self._run_shell)
        self._chk_su = QCheckBox("Root (su -c)")
        run_btn = QPushButton("Run Shell")
        run_btn.setObjectName("PrimaryBtn")
        run_btn.clicked.connect(self._run_shell)
        row.addWidget(self._shell_edit, 1)
        row.addWidget(self._chk_su)
        row.addWidget(run_btn)
        shell_card.body.addLayout(row)

        presets_row = QHBoxLayout()
        presets_row.addWidget(QLabel("Quick:"))
        quick_cmds = [
            ("Device Info", "getprop ro.product.model; getprop ro.product.device; getprop ro.build.version.release"),
            ("Wi-Fi IP", "ip -f inet addr show wlan0 | grep inet"),
            ("Screen / DPI", "wm size; wm density"),
            ("SELinux", "getenforce"),
            ("Active Slot", "getprop ro.boot.slot_suffix"),
        ]
        for label, cmd in quick_cmds:
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, c=cmd: self._run_adb(["shell", c]))
            presets_row.addWidget(btn)
        presets_row.addStretch(1)
        shell_card.body.addLayout(presets_row)
        layout.addWidget(shell_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _build_apps_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        apk_card = Card("Install APK (Drop Anywhere on Window)")
        apk_row, self._apk_path = make_file_picker(
            self, "Drop .apk anywhere or Browse...", "Android Package (*.apk);;All Files (*)"
        )
        apk_card.body.addLayout(apk_row)

        flags_row = QHBoxLayout()
        self._chk_r = QCheckBox("-r Replace")
        self._chk_r.setChecked(True)
        self._chk_d = QCheckBox("-d Downgrade")
        self._chk_g = QCheckBox("-g Grant Perms")
        self._chk_sdk = QCheckBox("--bypass-low-target-sdk-block")
        for w in (self._chk_r, self._chk_d, self._chk_g, self._chk_sdk):
            flags_row.addWidget(w)
        flags_row.addStretch(1)
        apk_card.body.addLayout(flags_row)

        act_row = QHBoxLayout()
        btn_install = QPushButton("Install Single APK")
        btn_install.setObjectName("PrimaryBtn")
        btn_install.clicked.connect(self._install_apk)

        btn_multi = QPushButton("Install Split APKs (Multiple)...")
        btn_multi.setObjectName("AccentBtn")
        btn_multi.clicked.connect(self._install_multiple)

        act_row.addWidget(btn_install)
        act_row.addWidget(btn_multi)
        act_row.addStretch(1)
        apk_card.body.addLayout(act_row)
        layout.addWidget(apk_card)

        pkg_card = Card("Live Package Browser / Debloater")
        load_row = QHBoxLayout()
        for label, flag in (("Load 3rd-Party", "-3"), ("Load System", "-s"), ("Load Disabled", "-d"), ("Load All", "")):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, f=flag: self._fetch_packages(f))
            load_row.addWidget(btn)
        self._pkg_filter = QLineEdit()
        self._pkg_filter.setPlaceholderText("Filter packages...")
        self._pkg_filter.setAcceptDrops(False)
        self._pkg_filter.textChanged.connect(self._filter_packages)
        load_row.addWidget(self._pkg_filter, 1)
        pkg_card.body.addLayout(load_row)

        self._pkg_list = QListWidget()
        self._pkg_list.setObjectName("PkgList")
        self._pkg_list.setMaximumHeight(140)
        self._pkg_list.currentTextChanged.connect(lambda txt: self._pkg_edit.setText(txt) if txt else None)
        pkg_card.body.addWidget(self._pkg_list)

        self._pkg_edit = QLineEdit()
        self._pkg_edit.setPlaceholderText("Selected Package ID (or type manually, e.g. com.miui.analytics)")
        self._pkg_edit.setAcceptDrops(False)
        pkg_card.body.addWidget(self._pkg_edit)

        pkg_grid = QGridLayout()
        pkg_grid.setSpacing(8)
        pkg_actions = [
            ("Uninstall (--user 0)", lambda p: ["shell", "pm", "uninstall", "-k", "--user", "0", p], False),
            ("Re-install Existing", lambda p: ["shell", "cmd", "package", "install-existing", p], False),
            ("Disable (--user 0)", lambda p: ["shell", "pm", "disable-user", "--user", "0", p], False),
            ("Enable Package", lambda p: ["shell", "pm", "enable", p], False),
            ("Clear App Data", lambda p: ["shell", "pm", "clear", p], True),
            ("Force Stop", lambda p: ["shell", "am", "force-stop", p], False),
            ("Show APK Path", lambda p: ["shell", "pm", "path", p], False),
            ("Full Uninstall", lambda p: ["uninstall", p], True),
        ]
        for idx, (label, builder, is_danger) in enumerate(pkg_actions):
            btn = QPushButton(label)
            if is_danger:
                btn.setObjectName("DangerBtn")
            btn.clicked.connect(lambda _=False, b=builder: self._run_pkg_action(b))
            pkg_grid.addWidget(btn, idx // 4, idx % 4)
        pkg_card.body.addLayout(pkg_grid)
        layout.addWidget(pkg_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _build_files_mtp_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        # MTP Access Card
        mtp_card = Card("MTP File Access (Windows Shell)")
        m1 = QHBoxLayout()
        btn_open_mtp = QPushButton("Open Device in Explorer (MTP)")
        btn_open_mtp.setObjectName("PrimaryBtn")
        btn_open_mtp.clicked.connect(self._open_mtp_explorer)

        btn_list_mtp = QPushButton("Scan MTP Devices")
        btn_list_mtp.clicked.connect(self._scan_mtp_devices)

        btn_usb_mtp = QPushButton("Switch USB to MTP + ADB")
        btn_usb_mtp.setObjectName("AccentBtn")
        btn_usb_mtp.clicked.connect(lambda _=False: self._run_adb(["shell", "svc", "usb", "setFunctions", "mtp,adb"]))

        m1.addWidget(btn_open_mtp)
        m1.addWidget(btn_list_mtp)
        m1.addWidget(btn_usb_mtp)
        m1.addStretch(1)
        mtp_card.body.addLayout(m1)

        m2 = QHBoxLayout()
        m2.addWidget(QLabel("MTP Subpath:"))
        self._mtp_subpath = QLineEdit(r"Internal shared storage\Download")
        self._mtp_subpath.setPlaceholderText(r"e.g. Internal shared storage\DCIM\Camera")
        self._mtp_subpath.setAcceptDrops(False)
        btn_pull_mtp = QPushButton("Pull Folder via MTP")
        btn_pull_mtp.clicked.connect(self._pull_mtp_folder)
        m2.addWidget(self._mtp_subpath, 1)
        m2.addWidget(btn_pull_mtp)
        mtp_card.body.addLayout(m2)
        layout.addWidget(mtp_card)

        # ADB Sideload
        side_card = Card("ADB Sideload (Recovery Mode)")
        side_wrap = QHBoxLayout()
        side_row, self._zip_path = make_file_picker(
            self, "Drop ROM / Magisk / Patch .zip anywhere or Browse...", "ZIP Archive (*.zip);;All Files (*)"
        )
        btn_side = QPushButton("Sideload ZIP")
        btn_side.setObjectName("PrimaryBtn")
        btn_side.clicked.connect(self._sideload)
        side_wrap.addLayout(side_row, 1)
        side_wrap.addWidget(btn_side)
        side_card.body.addLayout(side_wrap)
        layout.addWidget(side_card)

        # ADB Push / Pull
        push_card = Card("ADB Push / Pull (Faster Than MTP)")
        push_row, self._push_local = make_file_picker(self, "Local file to push...", "All Files (*)")
        push_card.body.addLayout(push_row)

        p2 = QHBoxLayout()
        p2.addWidget(QLabel("Push To:"))
        self._push_remote = QLineEdit("/sdcard/Download/")
        self._push_remote.setAcceptDrops(False)
        btn_push = QPushButton("Push File")
        btn_push.setObjectName("PrimaryBtn")
        btn_push.clicked.connect(self._push_file)
        p2.addWidget(self._push_remote, 1)
        p2.addWidget(btn_push)
        push_card.body.addLayout(p2)

        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Pull From:"))
        self._pull_remote = QLineEdit()
        self._pull_remote.setPlaceholderText("/sdcard/Download/example.img or /vendor/build.prop")
        self._pull_remote.setAcceptDrops(False)
        r1.addWidget(self._pull_remote, 1)
        push_card.body.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Save To:"))
        folder_row, self._pull_local = make_folder_picker(self, BASE_DIR / "pulls")
        btn_pull = QPushButton("Pull via ADB")
        btn_pull.setObjectName("PrimaryBtn")
        btn_pull.clicked.connect(self._pull_file)
        r2.addLayout(folder_row, 1)
        r2.addWidget(btn_pull)
        push_card.body.addLayout(r2)
        layout.addWidget(push_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _build_wireless_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        wifi_card = Card("Wireless ADB Debugging")
        r1 = QHBoxLayout()
        self._ip_edit = QLineEdit()
        self._ip_edit.setPlaceholderText("IP:Port (e.g. 192.168.1.15:5555 or pairing port)")
        self._ip_edit.setAcceptDrops(False)
        self._pair_code = QLineEdit()
        self._pair_code.setPlaceholderText("6-digit pair code")
        self._pair_code.setMaximumWidth(150)
        self._pair_code.setAcceptDrops(False)

        btn_connect = QPushButton("Connect")
        btn_connect.setObjectName("PrimaryBtn")
        btn_pair = QPushButton("Pair")
        btn_pair.setObjectName("AccentBtn")
        btn_connect.clicked.connect(self._connect_wifi)
        btn_pair.clicked.connect(self._pair_wifi)

        r1.addWidget(self._ip_edit, 1)
        r1.addWidget(self._pair_code)
        r1.addWidget(btn_connect)
        r1.addWidget(btn_pair)
        wifi_card.body.addLayout(r1)

        r2 = QHBoxLayout()
        btn_tcpip = QPushButton("Enable TCP/IP 5555")
        btn_get_ip = QPushButton("Show Device Wi-Fi IP")
        btn_disc = QPushButton("Disconnect All")
        btn_disc.setObjectName("DangerBtn")

        btn_tcpip.clicked.connect(lambda _=False: self._run_adb(["tcpip", "5555"]))
        btn_get_ip.clicked.connect(lambda _=False: self._run_adb(["shell", "ip -f inet addr show wlan0 | grep inet"]))
        btn_disc.clicked.connect(lambda _=False: self._run_adb(["disconnect"]))

        r2.addWidget(btn_tcpip)
        r2.addWidget(btn_get_ip)
        r2.addWidget(btn_disc)
        r2.addStretch(1)
        wifi_card.body.addLayout(r2)
        layout.addWidget(wifi_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _confirm_adb_sys(self, label: str, args: list[str]) -> None:
        reply = QMessageBox.warning(
            self,
            f"Confirm {label}",
            f"'{label}' modifies live partition mount or dm-verity state (only works on userdebug/eng or patched adbd).\n\nProceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_adb(args)

    def _fetch_packages(self, flag: str) -> None:
        if not self._bin.adb:
            return
        self._pkg_list.clear()
        self._pkg_list.addItem("Loading packages...")
        self._pkg_worker = _PackageFetchWorker(self._bin.adb, self._get_adb_serial(), flag)
        self._pkg_worker.loaded.connect(self._on_packages_loaded)
        self._pkg_worker.failed.connect(self._on_packages_failed)
        self._pkg_worker.start()

    def _on_packages_loaded(self, pkgs: list[str]) -> None:
        self._all_packages = pkgs
        self._filter_packages(self._pkg_filter.text())

    def _on_packages_failed(self, err: str) -> None:
        self._pkg_list.clear()
        self._pkg_list.addItem(f"[ERROR] {err}")

    def _filter_packages(self, query: str) -> None:
        q = query.strip().lower()
        self._pkg_list.clear()
        for pkg in self._all_packages:
            if not q or q in pkg.lower():
                self._pkg_list.addItem(pkg)

    def _open_mtp_explorer(self) -> None:
        if os.name != "nt":
            return
        ps = (
            "$s = New-Object -ComObject Shell.Application; "
            "$d = $s.NameSpace(17).Items() | Where-Object { $_.Type -match 'Mobile Phone|Portable Device' } | Select-Object -First 1; "
            "if ($d) { Write-Output ('Opening MTP device: ' + $d.Name); $d.InvokeVerb('open') } "
            "else { Write-Output 'No unlocked MTP device found under This PC. Opening This PC...'; Start-Process explorer.exe 'shell:MyComputerFolder' }"
        )
        self._run_ps(ps, "mtp-open-explorer")

    def _scan_mtp_devices(self) -> None:
        if os.name != "nt":
            return
        ps = (
            "$s = New-Object -ComObject Shell.Application; "
            "$devs = @($s.NameSpace(17).Items() | Where-Object { $_.Type -match 'Mobile Phone|Portable Device' }); "
            "if ($devs.Count -eq 0) { Write-Output 'No MTP devices found. Unlock phone and choose File Transfer (MTP).' } "
            "else { foreach ($d in $devs) { Write-Output ('Device: ' + $d.Name + ' [' + $d.Type + ']'); "
            "$f = $d.GetFolder; if ($f) { foreach ($sub in $f.Items()) { Write-Output ('  -> ' + $sub.Name) } } } }"
        )
        self._run_ps(ps, "mtp-scan-devices")

    def _pull_mtp_folder(self) -> None:
        if os.name != "nt":
            return
        subpath = self._mtp_subpath.text().strip().strip("\\/")
        if not subpath:
            QMessageBox.information(self, "Missing Subpath", r"Enter an MTP subpath (e.g. Internal shared storage\Download).")
            return
        dest_dir = BASE_DIR / "pulls" / "mtp"
        dest_dir.mkdir(parents=True, exist_ok=True)
        safe_sub = subpath.replace("'", "''")
        safe_dest = str(dest_dir).replace("'", "''")
        ps = (
            "$s = New-Object -ComObject Shell.Application; "
            "$dev = $s.NameSpace(17).Items() | Where-Object { $_.Type -match 'Mobile Phone|Portable Device' } | Select-Object -First 1; "
            "if (-not $dev) { Write-Error 'No MTP device detected. Unlock phone and set USB to File Transfer.'; exit 1 }; "
            "$cur = $dev.GetFolder; "
            f"foreach ($part in ('{safe_sub}' -split '[\\\\/]')) {{ "
            "  if (-not $part) { continue }; "
            "  $nxt = $cur.Items() | Where-Object { $_.Name -ieq $part } | Select-Object -First 1; "
            "  if (-not $nxt) { Write-Error ('MTP folder not found: ' + $part); exit 1 }; "
            "  $cur = $nxt.GetFolder "
            "}; "
            f"$dst = $s.NameSpace('{safe_dest}'); "
            "Write-Output ('Pulling via MTP from ' + $dev.Name + '\\' + '" + safe_sub + "' + ' -> " + safe_dest + "'); "
            "$dst.CopyHere($cur.Items(), 16); "
            "Write-Output 'MTP copy request dispatched (watch Windows copy progress if large).'"
        )
        self._run_ps(ps, f"mtp-pull {subpath}")

    def _apk_flags(self) -> list[str]:
        flags: list[str] = []
        if self._chk_r.isChecked():
            flags.append("-r")
        if self._chk_d.isChecked():
            flags.append("-d")
        if self._chk_g.isChecked():
            flags.append("-g")
        if self._chk_sdk.isChecked():
            flags.append("--bypass-low-target-sdk-block")
        return flags

    def _install_apk(self) -> None:
        apk = self._apk_path.text().strip()
        if not apk or not Path(apk).is_file():
            QMessageBox.information(self, "Invalid File", "Select a valid .apk file first.")
            return
        self._run_adb(["install", *self._apk_flags(), apk])

    def _install_multiple(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select Split APKs", "", "Android Packages (*.apk)")
        if not files:
            return
        self._run_adb(["install-multiple", *self._apk_flags(), *files])

    def _run_pkg_action(self, builder: Callable[[str], list[str]]) -> None:
        pkg = self._pkg_edit.text().strip()
        if not pkg:
            QMessageBox.information(self, "Missing Package", "Select or enter a package ID first.")
            return
        self._run_adb(builder(pkg))

    def _sideload(self) -> None:
        zip_file = self._zip_path.text().strip()
        if not zip_file or not Path(zip_file).is_file():
            QMessageBox.information(self, "Invalid File", "Select a valid .zip file first.")
            return
        self._run_adb(["sideload", zip_file])

    def _push_file(self) -> None:
        local = self._push_local.text().strip()
        remote = self._push_remote.text().strip() or "/sdcard/Download/"
        if not local or not Path(local).is_file():
            QMessageBox.information(self, "Invalid File", "Select a valid local file to push.")
            return
        self._run_adb(["push", local, remote])

    def _pull_file(self) -> None:
        remote = self._pull_remote.text().strip()
        local_dir = Path(self._pull_local.text().strip() or (BASE_DIR / "pulls"))
        if not remote:
            QMessageBox.information(self, "Missing Remote Path", "Enter a remote Android path to pull.")
            return
        local_dir.mkdir(parents=True, exist_ok=True)
        self._run_adb(["pull", remote, str(local_dir)])

    def _connect_wifi(self) -> None:
        target = self._ip_edit.text().strip()
        if target:
            self._run_adb(["connect", target])

    def _pair_wifi(self) -> None:
        target = self._ip_edit.text().strip()
        code = self._pair_code.text().strip()
        if target and code:
            self._run_adb(["pair", target, code])

    def _run_shell(self) -> None:
        cmd = self._shell_edit.text().strip()
        if not cmd:
            return
        if self._chk_su.isChecked():
            self._run_adb(["shell", "su", "-c", cmd])
        else:
            self._run_adb(["shell", cmd])