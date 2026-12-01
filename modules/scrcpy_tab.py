from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.binaries import BASE_DIR, format_cmd
from ui.common import Card, make_scroll_page


class ScrcpyTab(QWidget):
    def __init__(
        self,
        launch_scrcpy: Callable[[list[str]], None],
        kill_sessions: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._launch = launch_scrcpy
        self._kill = kill_sessions

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)

        preset_card = Card("Quick Presets")
        pr = QHBoxLayout()
        presets = [
            ("Balanced (1600 / 60fps)", self._preset_balanced),
            ("High FPS (120fps / 16M)", self._preset_high_fps),
            ("Low Latency (800 / 4M)", self._preset_low_bw),
            ("Virtual Desktop (1080p)", self._preset_virtual_desktop),
            ("Audio Only", self._preset_audio_only),
        ]
        for label, handler in presets:
            btn = QPushButton(label)
            btn.clicked.connect(handler)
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
        outer.addWidget(make_scroll_page(page))

        self._chk_vd.toggled.connect(self._on_vd_toggled)
        self._chk_record.toggled.connect(self._on_record_toggled)
        for cb in (self._max_size, self._bitrate, self._fps, self._codec, self._hwdec, self._audio, self._rec_fmt):
            cb.currentIndexChanged.connect(self._update_preview)
        for chk in (*checks, self._chk_vd_keep):
            chk.toggled.connect(self._update_preview)
        self._vd_spec.textChanged.connect(self._update_preview)
        self._start_app.textChanged.connect(self._update_preview)
        self._update_preview()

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