from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.binaries import BASE_DIR, Binaries, format_cmd
from core.device_monitor import DeviceInfo
from core.settings import Settings, WirelessDevice
from core.wireless import MdnsDevice, WirelessWorker, is_usb
from ui.common import Card, make_scroll_page


class ScrcpyTab(QWidget):
    notice = Signal(str, str)

    def __init__(
        self,
        launch_scrcpy: Callable[[list[str]], None],
        kill_sessions: Callable[[], None],
        parent: QWidget | None = None,
        *,
        binaries: Binaries,
        settings: Settings,
        selected_device: Callable[[], DeviceInfo | None],
        launch_wireless: Callable[[str, list[str], Callable[[], None]], bool],
        is_busy: Callable[[], bool],
    ) -> None:
        super().__init__(parent)
        self._launch = launch_scrcpy
        self._kill = kill_sessions
        self._bin = binaries
        self._settings = settings
        self._selected_device = selected_device
        self._launch_wireless = launch_wireless
        self._is_busy = is_busy
        self._worker: WirelessWorker | None = None
        self._cast_args: list[str] | None = None
        self._usb_handoff = False
        self._mdns_serials: dict[str, str] = {}
        self._online: dict[str, DeviceInfo] = {}
        self._seen: set[str] = set()

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)

        preset_card = Card("Quick Presets")
        pr = QHBoxLayout()
        presets = [
            ("balanced", "Balanced (1600 / 60fps)", self._preset_balanced),
            ("high_fps", "High FPS (120fps / 16M)", self._preset_high_fps),
            ("low_latency", "Low Latency (800 / 4M)", self._preset_low_bw),
            ("virtual_desktop", "Virtual Desktop (1080p)", self._preset_virtual_desktop),
            ("audio_only", "Audio Only", self._preset_audio_only),
        ]
        self._presets = {key: handler for key, _, handler in presets}
        for key, label, _ in presets:
            btn = QPushButton(label)
            btn.clicked.connect(lambda _checked=False, name=key: self._apply_preset(name))
            pr.addWidget(btn)
        pr.addStretch(1)
        preset_card.body.addLayout(pr)
        layout.addWidget(preset_card)

        vid_card = Card("Video, Audio and Hardware Decoding")
        grid = QGridLayout()
        grid.setSpacing(8)

        self._max_size = QComboBox()
        self._max_size.addItems(["Original", "1920", "1600", "1280", "1024", "800"])

        self._bitrate = QComboBox()
        self._bitrate.addItems(["Default (8M)", "4M", "8M", "12M", "16M", "24M", "32M"])

        self._fps = QComboBox()
        self._fps.addItems(["Default", "60", "90", "120", "144"])

        self._codec = QComboBox()
        self._codec.addItems(["h264", "h265", "av1"])

        self._hwdec = QComboBox()
        self._hwdec.addItems(["auto", "d3d11va", "disabled"])

        self._audio = QComboBox()
        self._audio.addItems([
            "Forward (Default)",
            "Duplicate (--audio-dup)",
            "Microphone (--audio-source=mic)",
            "Disabled (--no-audio)",
        ])

        fields = [
            ("Max Size:", self._max_size),
            ("Bitrate:", self._bitrate),
            ("Max FPS:", self._fps),
            ("Video Codec:", self._codec),
            ("HW Decoder:", self._hwdec),
            ("Audio Mode:", self._audio),
        ]
        for idx, (label, widget) in enumerate(fields):
            r, c = divmod(idx, 2)
            grid.addWidget(QLabel(label), r, c * 2)
            grid.addWidget(widget, r, c * 2 + 1)
        vid_card.body.addLayout(grid)
        layout.addWidget(vid_card)

        opt_card = Card("Window, Recording and Virtual Display")
        toggles = QGridLayout()
        toggles.setSpacing(6)

        self._chk_no_video = QCheckBox("Audio Only (--no-video)")
        self._chk_screen_off = QCheckBox("Turn Screen Off (--turn-screen-off)")
        self._chk_keep_active = QCheckBox("Keep Active (--keep-active)")
        self._chk_keep_active.setChecked(True)
        self._chk_touches = QCheckBox("Show Touches (--show-touches)")
        self._chk_on_top = QCheckBox("Always on Top (--always-on-top)")
        self._chk_borderless = QCheckBox("Borderless (--window-borderless)")
        self._chk_fullscreen = QCheckBox("Fullscreen (--fullscreen)")
        self._chk_free_aspect = QCheckBox("Free Aspect (--no-window-aspect-ratio-lock)")
        self._chk_readonly = QCheckBox("Read-Only (--no-control)")

        checks = [
            self._chk_screen_off,
            self._chk_keep_active,
            self._chk_touches,
            self._chk_on_top,
            self._chk_borderless,
            self._chk_fullscreen,
            self._chk_free_aspect,
            self._chk_readonly,
            self._chk_no_video,
        ]
        for idx, chk in enumerate(checks):
            toggles.addWidget(chk, idx // 3, idx % 3)
        opt_card.body.addLayout(toggles)

        rec_row = QHBoxLayout()
        self._chk_record = QCheckBox("Record Session to recordings/")
        self._rec_fmt = QComboBox()
        self._rec_fmt.addItems(["mp4", "mkv"])
        self._rec_fmt.setEnabled(False)
        self._rec_fmt.setMaximumWidth(80)
        rec_row.addWidget(self._chk_record)
        rec_row.addWidget(self._rec_fmt)
        rec_row.addStretch(1)
        opt_card.body.addLayout(rec_row)

        vd_row = QHBoxLayout()
        self._chk_vd = QCheckBox("Virtual Display (--new-display)")
        self._vd_spec = QLineEdit("1920x1080/240")
        self._vd_spec.setPlaceholderText("WxH/DPI")
        self._vd_spec.setEnabled(False)
        self._vd_spec.setAcceptDrops(False)
        self._chk_vd_keep = QCheckBox("Keep Apps on Close")
        self._chk_vd_keep.setEnabled(False)
        self._start_app = QLineEdit()
        self._start_app.setPlaceholderText("--start-app (optional pkg)")
        self._start_app.setEnabled(False)
        self._start_app.setAcceptDrops(False)
        vd_row.addWidget(self._chk_vd)
        vd_row.addWidget(self._vd_spec)
        vd_row.addWidget(self._start_app, 1)
        vd_row.addWidget(self._chk_vd_keep)
        opt_card.body.addLayout(vd_row)
        layout.addWidget(opt_card)

        act_card = Card("Session Control")
        self._preview = QLineEdit()
        self._preview.setObjectName("CmdPreview")
        self._preview.setReadOnly(True)
        self._preview.setAcceptDrops(False)
        act_card.body.addWidget(self._preview)

        btns = QHBoxLayout()
        btn_start = QPushButton("Launch Scrcpy")
        btn_start.setObjectName("PrimaryBtn")
        btn_start.clicked.connect(lambda _=False: self._launch_current(tcpip=False))

        btn_wifi = QPushButton("Launch Wireless (--tcpip)")
        btn_wifi.setObjectName("AccentBtn")
        btn_wifi.clicked.connect(lambda _=False: self._launch_current(tcpip=True))

        self._btn_kill = QPushButton("Stop Active Sessions (0)")
        self._btn_kill.setObjectName("DangerBtn")
        self._btn_kill.setEnabled(False)
        self._btn_kill.clicked.connect(self._kill)

        btns.addWidget(btn_start)
        btns.addWidget(btn_wifi)
        btns.addWidget(self._btn_kill)
        btns.addStretch(1)
        act_card.body.addLayout(btns)
        layout.addWidget(act_card)

        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        tabs = QTabWidget()
        tabs.addTab(self._build_wireless_page(), "Auto Wireless Cast")
        tabs.addTab(make_scroll_page(page), "Manual / Presets")
        outer.addWidget(tabs)

        self._chk_vd.toggled.connect(self._on_vd_toggled)
        self._chk_record.toggled.connect(self._on_record_toggled)
        for cb in (self._max_size, self._bitrate, self._fps, self._codec, self._hwdec, self._audio, self._rec_fmt):
            cb.currentIndexChanged.connect(self._update_preview)
        for chk in (*checks, self._chk_vd_keep):
            chk.toggled.connect(self._update_preview)
        self._vd_spec.textChanged.connect(self._update_preview)
        self._start_app.textChanged.connect(self._update_preview)
        self._presets.get(settings.scrcpy_last_preset, self._preset_balanced)()
        self._update_preview()

    def _build_wireless_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        handoff = Card("Cast over Wi-Fi")
        hint = QLabel("Connect and authorize your phone over USB first. Use a trusted Wi-Fi network "
                      "for ADB over port 5555. Casts use your current Manual / Presets options.")
        hint.setWordWrap(True)
        handoff.body.addWidget(hint)
        self._handoff_button = QPushButton("Auto Connect / Cast Wirelessly")
        self._handoff_button.setObjectName("PrimaryBtn")
        self._handoff_button.clicked.connect(self._start_handoff)
        handoff.body.addWidget(self._handoff_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self._auto = QCheckBox("Auto-Cast when device connects")
        self._auto.setChecked(self._settings.auto_scrcpy_enabled)
        self._auto.toggled.connect(self._toggle_auto)
        handoff.body.addWidget(self._auto)
        self._wireless_status = QLabel()
        self._wireless_status.setTextFormat(Qt.TextFormat.PlainText)
        self._wireless_status.setWordWrap(True)
        self._wireless_status.hide()
        handoff.body.addWidget(self._wireless_status)
        layout.addWidget(handoff)

        saved = Card("Saved Wireless Devices")
        scan_row = QHBoxLayout()
        scan_hint = QLabel("Discover phones already paired through Android Wireless Debugging.")
        scan_hint.setWordWrap(True)
        scan_row.addWidget(scan_hint, 1)
        self._scan_button = QPushButton("mDNS Scan")
        self._scan_button.clicked.connect(lambda: self._start_wireless(None, cast=False))
        scan_row.addWidget(self._scan_button)
        saved.body.addLayout(scan_row)

        self._scan_panel = QWidget()
        results_row = QHBoxLayout(self._scan_panel)
        results_row.setContentsMargins(0, 0, 0, 0)
        self._scan_results = QComboBox()
        self._scan_results.setAccessibleName("Discovered wireless devices")
        results_row.addWidget(self._scan_results, 1)
        self._connect_discovered = QPushButton("Connect")
        self._connect_discovered.clicked.connect(self._connect_mdns)
        results_row.addWidget(self._connect_discovered)
        self._scan_panel.hide()
        saved.body.addWidget(self._scan_panel)

        self._saved = QListWidget()
        self._saved.setMinimumHeight(80)
        self._saved.setMaximumHeight(160)
        saved.body.addWidget(self._saved)
        self._saved_actions: list[QPushButton] = []
        self._no_saved = QLabel("No wireless devices saved.")
        self._no_saved.setObjectName("MutedLabel")
        saved.body.addWidget(self._no_saved)
        layout.addWidget(saved)
        layout.addStretch()
        self._populate_saved()
        return make_scroll_page(page)

    def _report(self, message: str, level: str) -> None:
        self._wireless_status.setText(message)
        self._wireless_status.show()
        self.notice.emit(message, level)

    def _apply_preset(self, name: str) -> None:
        self._presets[name]()
        try:
            self._settings.update(scrcpy_last_preset=name)
        except OSError as exc:
            self._report(f"Could not save preset. {exc}", "warn")

    def _populate_saved(self) -> None:
        self._saved.clear()
        self._saved_actions.clear()
        for device in self._settings.wireless_devices:
            entry = QWidget()
            row = QHBoxLayout(entry)
            row.setContentsMargins(8, 4, 8, 4)
            name = QLabel(f"{device.name} — {device.endpoint}")
            name.setTextFormat(Qt.TextFormat.PlainText)
            row.addWidget(name, 1)

            cast = QPushButton("Cast")
            cast.clicked.connect(lambda _checked=False, d=device: self._start_wireless(d, cast=True))
            reconnect = QPushButton("Reconnect")
            reconnect.clicked.connect(lambda _checked=False, d=device: self._start_wireless(d, cast=False))
            remove = QPushButton("Remove")
            remove.clicked.connect(lambda _checked=False, d=device: self._remove_saved(d))
            for button in (cast, reconnect, remove):
                row.addWidget(button)
                self._saved_actions.append(button)

            item = QListWidgetItem()
            item.setSizeHint(entry.sizeHint())
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self._saved.addItem(item)
            self._saved.setItemWidget(item, entry)
        self._saved.setVisible(bool(self._saved.count()))
        self._no_saved.setVisible(not self._saved.count())
        self._refresh_wireless_actions()

    def _refresh_wireless_actions(self) -> None:
        ready = self._worker is None and not self._is_busy()
        self._handoff_button.setEnabled(ready)
        self._scan_button.setEnabled(ready)
        self._connect_discovered.setEnabled(ready and self._scan_results.count() > 0)
        for button in self._saved_actions:
            button.setEnabled(ready)

    def foreground_changed(self) -> None:
        self._refresh_wireless_actions()

    def _start_handoff(self) -> None:
        device = self._selected_device()
        if not device or not is_usb(device) or device.state != "device":
            self._report("Select an authorized USB Android device in the device picker.", "warn")
            return
        self._start_wireless(device, cast=True)

    def _remove_saved(self, device: WirelessDevice) -> None:
        try:
            self._settings.update(wireless_devices=[d for d in self._settings.wireless_devices if d != device])
        except OSError as exc:
            self._report(f"Could not remove saved device. {exc}", "warn")
            return
        self._populate_saved()
        self._report(f"Removed {device.name} from saved devices.", "ok")

    def _toggle_auto(self, enabled: bool) -> None:
        try:
            self._settings.update(auto_scrcpy_enabled=enabled)
        except OSError as exc:
            self._auto.blockSignals(True)
            self._auto.setChecked(self._settings.auto_scrcpy_enabled)
            self._auto.blockSignals(False)
            self._report(f"Could not save Auto-Cast setting. {exc}", "warn")
            return
        self._seen.clear()
        self._maybe_auto_cast()

    def _device_key(self, serial: str) -> str:
        if serial in self._mdns_serials:
            return self._mdns_serials[serial]
        return next((d.serial for d in self._settings.wireless_devices if d.endpoint == serial), serial)

    def devices_updated(self, devices: list[DeviceInfo]) -> None:
        self._online = {d.serial: d for d in devices if d.transport == "adb" and d.state == "device"
                        and not d.serial.startswith("emulator-")}
        if self._worker is None:
            self._seen.intersection_update(self._device_key(serial) for serial in self._online)
        self._maybe_auto_cast()

    def _maybe_auto_cast(self) -> None:
        if not self._settings.auto_scrcpy_enabled or self._worker or self._is_busy():
            return
        # Prefer an existing wireless transport when the same phone also appears over USB.
        for device in sorted(self._online.values(), key=is_usb):
            if self._device_key(device.serial) not in self._seen:
                self._start_wireless(device, cast=True)
                return

    def _connect_mdns(self) -> None:
        if device := self._scan_results.currentData():
            self._start_wireless(device, cast=False)

    def _show_discoveries(self, devices: list[MdnsDevice]) -> None:
        for device in devices:
            self._scan_results.addItem(f"{device.instance} — {device.endpoint}", device)
        self._scan_panel.setVisible(bool(devices))
        if devices:
            self._report(f"Discovered {len(devices)} Wireless Debugging endpoint(s). Select a device to connect.", "info")
        else:
            self._report("No Wireless Debugging endpoints found. Check Wi-Fi and enable Wireless Debugging on the phone.", "info")

    def _start_wireless(self, device: DeviceInfo | WirelessDevice | MdnsDevice | None, *, cast: bool) -> None:
        if self._worker or self._is_busy():
            return
        if not self._bin.adb or (cast and not self._bin.scrcpy):
            self._report("Install ADB and scrcpy in Binaries / Setup to use wireless casting.", "warn")
            return
        try:
            self._cast_args = self._build_args(for_launch=True) if cast else None
        except OSError as exc:
            self._report(f"Could not prepare the recording folder. {exc}", "warn")
            return
        self._usb_handoff = isinstance(device, DeviceInfo) and is_usb(device)
        if isinstance(device, WirelessDevice):
            device = next((self._scan_results.itemData(index) for index in range(self._scan_results.count())
                           if self._scan_results.itemData(index).endpoint == device.endpoint), device)
        if isinstance(device, (DeviceInfo, WirelessDevice)):
            self._seen.add(self._device_key(device.serial))
        if device is None:
            self._scan_results.clear()
            self._scan_panel.hide()
        self._wireless_status.setText(
            "Scanning for Wireless Debugging endpoints…" if device is None else "Connecting to the Android device…"
        )
        self._wireless_status.show()
        self._worker = WirelessWorker(self._bin.adb, device, self)
        self._worker.completed.connect(self._wireless_ready)
        self._worker.discovered.connect(self._show_discoveries)
        self._worker.failed.connect(self._wireless_failed)
        self._worker.finished.connect(self._wireless_idle)
        self._worker.start()
        self._refresh_wireless_actions()

    def _wireless_ready(self, endpoint: str, saved: WirelessDevice | None) -> None:
        display = saved.endpoint if saved else endpoint
        if saved:
            if endpoint != saved.endpoint:
                self._mdns_serials[endpoint] = saved.serial
            self._seen.add(saved.serial)
            try:
                self._settings.remember_wireless(saved)
                self._populate_saved()
            except OSError as exc:
                self._report(f"Wi-Fi connected, but settings could not be saved. {exc}", "warn")
        self._seen.add(self._device_key(endpoint))
        if self._cast_args is None:
            self._report(f"Wireless device connected at {display}.", "ok")
            return
        message = f"Wireless cast active on {display}"
        message += " — safe to unplug USB." if self._usb_handoff else "."
        if not self._launch_wireless(endpoint, self._cast_args, lambda: self._report(message, "ok")):
            self._report(f"Could not start scrcpy on {endpoint}.", "err")

    def _wireless_failed(self, detail: str) -> None:
        self._report(f"Wireless ADB operation failed. {detail}", "err")

    def _wireless_idle(self) -> None:
        self._worker.deleteLater()
        self._worker = None
        self._refresh_wireless_actions()
        self._maybe_auto_cast()

    def shutdown(self) -> None:
        if self._worker:
            self._worker.requestInterruption()
            self._worker.wait()

    def _preset_balanced(self) -> None:
        self._chk_no_video.setChecked(False)
        self._chk_vd.setChecked(False)
        self._max_size.setCurrentText("1600")
        self._bitrate.setCurrentText("8M")
        self._fps.setCurrentText("60")
        self._codec.setCurrentText("h264")
        self._audio.setCurrentIndex(0)

    def _preset_high_fps(self) -> None:
        self._chk_no_video.setChecked(False)
        self._chk_vd.setChecked(False)
        self._max_size.setCurrentText("1920")
        self._bitrate.setCurrentText("16M")
        self._fps.setCurrentText("120")
        self._codec.setCurrentText("h265")
        self._audio.setCurrentIndex(0)

    def _preset_low_bw(self) -> None:
        self._chk_no_video.setChecked(False)
        self._chk_vd.setChecked(False)
        self._max_size.setCurrentText("800")
        self._bitrate.setCurrentText("4M")
        self._fps.setCurrentText("60")
        self._codec.setCurrentText("h264")
        self._audio.setCurrentIndex(3)

    def _preset_virtual_desktop(self) -> None:
        self._chk_no_video.setChecked(False)
        self._chk_vd.setChecked(True)
        self._vd_spec.setText("1920x1080/240")
        self._max_size.setCurrentText("Original")
        self._bitrate.setCurrentText("12M")
        self._fps.setCurrentText("60")

    def _preset_audio_only(self) -> None:
        self._chk_no_video.setChecked(True)
        self._chk_vd.setChecked(False)
        self._audio.setCurrentIndex(0)

    def _on_vd_toggled(self, checked: bool) -> None:
        self._vd_spec.setEnabled(checked)
        self._chk_vd_keep.setEnabled(checked)
        self._start_app.setEnabled(checked)
        self._update_preview()

    def _on_record_toggled(self, checked: bool) -> None:
        self._rec_fmt.setEnabled(checked)
        self._update_preview()

    def set_session_count(self, count: int) -> None:
        self._btn_kill.setText(f"Stop Active Sessions ({count})")
        self._btn_kill.setEnabled(count > 0)

    def _build_args(self, for_launch: bool = False, tcpip: bool = False) -> list[str]:
        args: list[str] = []
        if tcpip:
            args.append("--tcpip")

        if self._chk_no_video.isChecked():
            args.append("--no-video")
        else:
            if self._max_size.currentText() != "Original":
                args.append(f"--max-size={self._max_size.currentText()}")
            if not self._bitrate.currentText().startswith("Default"):
                args.append(f"--video-bit-rate={self._bitrate.currentText()}")
            if self._fps.currentText() != "Default":
                args.append(f"--max-fps={self._fps.currentText()}")
            if self._codec.currentText() != "h264":
                args.append(f"--video-codec={self._codec.currentText()}")
            if self._hwdec.currentText() != "auto":
                args.append(f"--hwdec={self._hwdec.currentText()}")

        audio_idx = self._audio.currentIndex()
        if audio_idx == 1:
            args.append("--audio-dup")
        elif audio_idx == 2:
            args.append("--audio-source=mic")
        elif audio_idx == 3:
            args.append("--no-audio")

        if self._chk_screen_off.isChecked():
            args.append("--turn-screen-off")
        if self._chk_keep_active.isChecked():
            args.append("--keep-active")
        if self._chk_touches.isChecked():
            args.append("--show-touches")
        if self._chk_on_top.isChecked():
            args.append("--always-on-top")
        if self._chk_borderless.isChecked():
            args.append("--window-borderless")
        if self._chk_fullscreen.isChecked():
            args.append("--fullscreen")
        if self._chk_free_aspect.isChecked():
            args.append("--no-window-aspect-ratio-lock")
        if self._chk_readonly.isChecked():
            args.append("--no-control")

        if self._chk_record.isChecked():
            ext = self._rec_fmt.currentText()
            if for_launch:
                rec_dir = BASE_DIR / "recordings"
                rec_dir.mkdir(parents=True, exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                args.append(f"--record={rec_dir / f'scrcpy_{ts}.{ext}'}")
            else:
                args.append(f"--record=recordings/scrcpy_<timestamp>.{ext}")

        if self._chk_vd.isChecked():
            spec = self._vd_spec.text().strip()
            args.append(f"--new-display={spec}" if spec else "--new-display")
            if self._chk_vd_keep.isChecked():
                args.append("--no-vd-destroy-content")
            app_pkg = self._start_app.text().strip()
            if app_pkg:
                args.append(f"--start-app={app_pkg}")
        return args

    def _launch_current(self, tcpip: bool) -> None:
        self._launch(self._build_args(for_launch=True, tcpip=tcpip))

    def _update_preview(self) -> None:
        self._preview.setText(format_cmd("scrcpy", self._build_args(for_launch=False)))
