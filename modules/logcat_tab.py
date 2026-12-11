from __future__ import annotations

import re
import subprocess
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QProcess, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.binaries import BASE_DIR, Binaries
from ui.common import Card

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_HISTORY_LINES = 6000
MAX_DISPLAY_BLOCKS = 4000

THREADTIME_RE = re.compile(
    r"^\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d+\s+(\d+)\s+(\d+)\s+([VDIWEFA])\s+([^:]*?)\s*:\s*(.*)$"
)

LEVEL_RANK = {"V": 0, "D": 1, "I": 2, "W": 3, "E": 4, "F": 5, "A": 5}
LEVEL_COLORS = {
    "V": QColor("#64748B"),
    "D": QColor("#38BDF8"),
    "I": QColor("#34D399"),
    "W": QColor("#FBBF24"),
    "E": QColor("#F87171"),
    "F": QColor("#FB7185"),
    "A": QColor("#FB7185"),
    "?": QColor("#94A3B8"),
}


@dataclass(frozen=True)
class LogEntry:
    raw: str
    pid: str
    tid: str
    level: str
    tag: str
    message: str


def _parse_log_line(line: str) -> LogEntry:
    m = THREADTIME_RE.match(line)
    if not m:
        return LogEntry(raw=line, pid="", tid="", level="?", tag="", message=line)
    return LogEntry(
        raw=line,
        pid=m.group(1),
        tid=m.group(2),
        level=m.group(3),
        tag=m.group(4).strip(),
        message=m.group(5),
    )


class _PidResolveWorker(QThread):
    resolved = Signal(str, list)
    failed = Signal(str)

    def __init__(self, adb_exe: str, serial: str | None, package_name: str) -> None:
        super().__init__()
        self._adb = adb_exe
        self._serial = serial
        self._pkg = package_name

    def run(self) -> None:
        cmd = [self._adb]
        if self._serial:
            cmd.extend(["-s", self._serial])
        cmd.extend(["shell", "pidof", self._pkg])
        try:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=6.0,
                creationflags=NO_WINDOW,
            )
            pids = [tok for tok in proc.stdout.strip().split() if tok.isdigit()]
            self.resolved.emit(self._pkg, pids)
        except (OSError, subprocess.SubprocessError) as exc:
            self.failed.emit(str(exc))


class _BufferClearWorker(QThread):
    finished_clear = Signal(bool, str)

    def __init__(self, adb_exe: str, serial: str | None) -> None:
        super().__init__()
        self._adb = adb_exe
        self._serial = serial

    def run(self) -> None:
        cmd = [self._adb]
        if self._serial:
            cmd.extend(["-s", self._serial])
        cmd.extend(["logcat", "-c"])
        try:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=6.0,
                creationflags=NO_WINDOW,
            )
            if proc.returncode == 0:
                self.finished_clear.emit(True, "Cleared device logcat buffer.")
            else:
                detail = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
                self.finished_clear.emit(False, detail)
        except (OSError, subprocess.SubprocessError) as exc:
            self.finished_clear.emit(False, str(exc))


class LogcatTab(QWidget):
    def __init__(
        self,
        binaries: Binaries,
        get_adb_serial: Callable[[], str | None],
        log_to_main: Callable[[str, str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._bin = binaries
        self._get_adb_serial = get_adb_serial
        self._log_to_main = log_to_main

        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._proc.readyReadStandardOutput.connect(self._on_proc_output)
        self._proc.finished.connect(self._on_proc_finished)
        self._proc.errorOccurred.connect(self._on_proc_error)

        self._history: deque[LogEntry] = deque(maxlen=MAX_HISTORY_LINES)
        self._pending: deque[LogEntry] = deque()
        self._partial_line = ""
        self._paused = False
        self._resolved_pids: set[str] = set()
        self._resolved_pkg = ""
        self._pid_worker: _PidResolveWorker | None = None
        self._clear_worker: _BufferClearWorker | None = None

        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(50)
        self._flush_timer.timeout.connect(self._flush_pending)

        self._refilter_timer = QTimer(self)
        self._refilter_timer.setSingleShot(True)
        self._refilter_timer.setInterval(150)
        self._refilter_timer.timeout.connect(self._rebuild_view)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 6)
        root.setSpacing(8)

        ctrl_card = Card("Live Logcat Stream / Filters")

        # Row 1: Stream controls
        r1 = QHBoxLayout()
        self._btn_start = QPushButton("Start Stream")
        self._btn_start.setObjectName("PrimaryBtn")
        self._btn_start.clicked.connect(self._start_stream)

        self._btn_stop = QPushButton("Stop")
        self._btn_stop.setObjectName("DangerBtn")
        self._btn_stop.setEnabled(False)
        self._btn_stop.clicked.connect(self.stop_stream)

        self._btn_pause = QPushButton("Pause")
        self._btn_pause.setCheckable(True)
        self._btn_pause.setEnabled(False)
        self._btn_pause.toggled.connect(self._toggle_pause)

        self._chk_autoscroll = QCheckBox("Auto-Scroll")
        self._chk_autoscroll.setChecked(True)

        btn_clear_view = QPushButton("Clear View")
        btn_clear_view.clicked.connect(self._clear_view)

        btn_clear_dev = QPushButton("Clear Device Buffer")
        btn_clear_dev.setObjectName("DangerBtn")
        btn_clear_dev.clicked.connect(self._clear_device_buffer)

        btn_export = QPushButton("Export Filtered")
        btn_export.setObjectName("AccentBtn")
        btn_export.clicked.connect(self._export_filtered)

        self._status_pill = QLabel("STOPPED")
        self._set_status_pill("STOPPED", "#94A3B8", "#141B29", "#243146")

        for w in (
            self._btn_start,
            self._btn_stop,
            self._btn_pause,
            self._chk_autoscroll,
            btn_clear_view,
            btn_clear_dev,
            btn_export,
        ):
            r1.addWidget(w)
        r1.addStretch(1)
        r1.addWidget(self._status_pill)
        ctrl_card.body.addLayout(r1)

        # Row 2: Live filters
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Min Level:"))
        self._level_combo = QComboBox()
        for code, label in (
            ("V", "V - Verbose"),
            ("D", "D - Debug"),
            ("I", "I - Info"),
            ("W", "W - Warning"),
            ("E", "E - Error"),
            ("F", "F - Fatal"),
        ):
            self._level_combo.addItem(label, code)
        self._level_combo.currentIndexChanged.connect(self._schedule_refilter)
        r2.addWidget(self._level_combo)

        r2.addWidget(QLabel("Tag:"))
        self._tag_edit = QLineEdit()
        self._tag_edit.setPlaceholderText("Tag contains...")
        self._tag_edit.setAcceptDrops(False)
        self._tag_edit.setMaximumWidth(160)
        self._tag_edit.textChanged.connect(self._schedule_refilter)
        r2.addWidget(self._tag_edit)

        r2.addWidget(QLabel("PID / Pkg:"))
        self._pid_edit = QLineEdit()
        self._pid_edit.setPlaceholderText("PID or com.example.app")
        self._pid_edit.setAcceptDrops(False)
        self._pid_edit.setMaximumWidth(175)
        self._pid_edit.textChanged.connect(self._on_pid_text_changed)
        self._pid_edit.returnPressed.connect(self._resolve_pid)
        r2.addWidget(self._pid_edit)

        btn_pid = QPushButton("Resolve PID")
        btn_pid.clicked.connect(self._resolve_pid)
        r2.addWidget(btn_pid)

        r2.addWidget(QLabel("Search:"))
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Keyword or regex...")
        self._search_edit.setAcceptDrops(False)
        self._search_edit.textChanged.connect(self._schedule_refilter)
        r2.addWidget(self._search_edit, 1)

        self._chk_regex = QCheckBox("Regex")
        self._chk_regex.toggled.connect(self._schedule_refilter)
        self._chk_icase = QCheckBox("Case-Insensitive")
        self._chk_icase.setChecked(True)
        self._chk_icase.toggled.connect(self._schedule_refilter)
        r2.addWidget(self._chk_regex)
        r2.addWidget(self._chk_icase)

        ctrl_card.body.addLayout(r2)
        root.addWidget(ctrl_card)

        self._viewer = QPlainTextEdit()
        self._viewer.setObjectName("Console")
        self._viewer.setReadOnly(True)
        self._viewer.setAcceptDrops(False)
        self._viewer.setMaximumBlockCount(MAX_DISPLAY_BLOCKS)
        self._viewer.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        root.addWidget(self._viewer, 1)

    def _set_status_pill(self, text: str, fg: str, bg: str, border: str) -> None:
        self._status_pill.setText(text)
        self._status_pill.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            "border-radius: 6px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )

    def _start_stream(self) -> None:
        if not self._bin.adb:
            QMessageBox.information(self, "Missing ADB", "adb binary not found. Open Binaries / Setup to install.")
            return
        if self._proc.state() != QProcess.ProcessState.NotRunning:
            return

        args: list[str] = []
        serial = self._get_adb_serial()
        if serial:
            args.extend(["-s", serial])
        args.extend(["logcat", "-v", "threadtime"])

        self._partial_line = ""
        self._pending.clear()
        self._btn_pause.setChecked(False)
        self._paused = False
        self._proc.setProcessEnvironment(self._bin.process_env())
        self._proc.start(self._bin.adb, args)

        self._btn_start.setEnabled(False)
        self._btn_stop.setEnabled(True)
        self._btn_pause.setEnabled(True)
        self._set_status_pill("STREAMING", "#34D399", "#0E2921", "#059669")
        self._flush_timer.start()
        self._log_to_main("[INFO] Started live logcat stream.\n", "info")

    def stop_stream(self) -> None:
        self._flush_timer.stop()
        if self._proc.state() != QProcess.ProcessState.NotRunning:
            self._proc.terminate()
            if not self._proc.waitForFinished(1200):
                self._proc.kill()
                self._proc.waitForFinished(500)
        self._btn_start.setEnabled(True)
        self._btn_stop.setEnabled(False)
        self._btn_pause.setEnabled(False)
        self._btn_pause.setChecked(False)
        self._paused = False
        self._set_status_pill("STOPPED", "#94A3B8", "#141B29", "#243146")

    def _toggle_pause(self, checked: bool) -> None:
        self._paused = checked
        self._btn_pause.setText("Resume" if checked else "Pause")
        if checked:
            self._set_status_pill("PAUSED", "#FBBF24", "#2B2110", "#B45309")
        else:
            if self._proc.state() != QProcess.ProcessState.NotRunning:
                self._set_status_pill("STREAMING", "#34D399", "#0E2921", "#059669")
            self._rebuild_view()

    def _on_proc_output(self) -> None:
        raw = bytes(self._proc.readAllStandardOutput())
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
        combined = self._partial_line + text
        lines = combined.split("\n")
        self._partial_line = lines.pop()
        for line in lines:
            if not line.strip():
                continue
            entry = _parse_log_line(line)
            self._history.append(entry)
            if not self._paused:
                self._pending.append(entry)

    def _on_proc_finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        self._flush_timer.stop()
        self._flush_pending()
        self._btn_start.setEnabled(True)
        self._btn_stop.setEnabled(False)
        self._btn_pause.setEnabled(False)
        self._btn_pause.setChecked(False)
        self._paused = False
        self._set_status_pill("STOPPED", "#94A3B8", "#141B29", "#243146")
        if code != 0:
            self._log_to_main(f"[WARN] Live logcat stream ended (exit {code}).\n", "warn")

    def _on_proc_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self.stop_stream()
            self._log_to_main("[ERROR] Failed to start adb logcat process.\n", "err")

    def _compile_matcher(self) -> tuple[int, str, str, set[str], re.Pattern[str] | None, str, bool]:
        min_code = str(self._level_combo.currentData() or "V")
        min_rank = LEVEL_RANK.get(min_code, 0)
        tag_q = self._tag_edit.text().strip().lower()
        pid_q = self._pid_edit.text().strip()
        resolved = self._resolved_pids if (pid_q and pid_q == self._resolved_pkg) else set()

        search_q = self._search_edit.text().strip()
        icase = self._chk_icase.isChecked()
        regex: re.Pattern[str] | None = None
        literal = ""
        if search_q:
            if self._chk_regex.isChecked():
                flags = re.IGNORECASE if icase else 0
                try:
                    regex = re.compile(search_q, flags)
                except re.error:
                    regex = None
                    literal = search_q.lower() if icase else search_q
            else:
                literal = search_q.lower() if icase else search_q

        return min_rank, tag_q, pid_q, resolved, regex, literal, icase

    def _entry_matches(
        self,
        entry: LogEntry,
        matcher: tuple[int, str, str, set[str], re.Pattern[str] | None, str, bool],
    ) -> bool:
        min_rank, tag_q, pid_q, resolved, regex, literal, icase = matcher

        if entry.level != "?" and LEVEL_RANK.get(entry.level, 0) < min_rank:
            return False

        if tag_q and tag_q not in entry.tag.lower():
            return False

        if pid_q:
            if resolved:
                if entry.pid not in resolved:
                    return False
            elif pid_q.isdigit():
                if entry.pid != pid_q:
                    return False
            else:
                low = pid_q.lower()
                if low not in entry.raw.lower():
                    return False

        if regex is not None:
            if not regex.search(entry.raw):
                return False
        elif literal:
            hay = entry.raw.lower() if icase else entry.raw
            if literal not in hay:
                return False

        return True

    def _append_entries(self, entries: list[LogEntry]) -> None:
        if not entries:
            return
        cursor = self._viewer.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.beginEditBlock()
        for entry in entries:
            fmt = QTextCharFormat()
            fmt.setForeground(LEVEL_COLORS.get(entry.level, LEVEL_COLORS["?"]))
            cursor.setCharFormat(fmt)
            cursor.insertText(entry.raw + "\n")
        cursor.endEditBlock()
        if self._chk_autoscroll.isChecked():
            self._viewer.setTextCursor(cursor)
            self._viewer.ensureCursorVisible()

    def _flush_pending(self) -> None:
        if self._paused or not self._pending:
            return
        matcher = self._compile_matcher()
        matched: list[LogEntry] = []
        # Drain up to 400 lines per tick to keep GUI responsive under heavy floods
        for _ in range(min(400, len(self._pending))):
            entry = self._pending.popleft()
            if self._entry_matches(entry, matcher):
                matched.append(entry)
        self._append_entries(matched)

    def _schedule_refilter(self) -> None:
        self._refilter_timer.start()

    def _rebuild_view(self) -> None:
        self._pending.clear()
        matcher = self._compile_matcher()
        matched = [e for e in self._history if self._entry_matches(e, matcher)]
        self._viewer.clear()
        self._append_entries(matched[-MAX_DISPLAY_BLOCKS:])

    def _on_pid_text_changed(self, txt: str) -> None:
        if txt.strip() != self._resolved_pkg:
            self._resolved_pids.clear()
            self._resolved_pkg = ""
        self._schedule_refilter()

    def _resolve_pid(self) -> None:
        pkg = self._pid_edit.text().strip()
        if not pkg or pkg.isdigit():
            self._schedule_refilter()
            return
        if not self._bin.adb:
            return
        self._pid_worker = _PidResolveWorker(self._bin.adb, self._get_adb_serial(), pkg)
        self._pid_worker.resolved.connect(self._on_pid_resolved)
        self._pid_worker.failed.connect(lambda err: self._log_to_main(f"[WARN] PID lookup failed: {err}\n", "warn"))
        self._pid_worker.start()

    def _on_pid_resolved(self, pkg: str, pids: list[str]) -> None:
        if pids:
            self._resolved_pkg = pkg
            self._resolved_pids = set(pids)
            self._log_to_main(f"[INFO] Logcat resolved {pkg} -> PID(s) {', '.join(pids)}\n", "info")
        else:
            self._resolved_pkg = ""
            self._resolved_pids.clear()
            self._log_to_main(f"[WARN] Process '{pkg}' not running; filtering by text match.\n", "warn")
        self._rebuild_view()

    def _clear_view(self) -> None:
        self._history.clear()
        self._pending.clear()
        self._viewer.clear()

    def _clear_device_buffer(self) -> None:
        if not self._bin.adb:
            return
        self._clear_worker = _BufferClearWorker(self._bin.adb, self._get_adb_serial())
        self._clear_worker.finished_clear.connect(self._on_device_buffer_cleared)
        self._clear_worker.start()

    def _on_device_buffer_cleared(self, ok: bool, msg: str) -> None:
        if ok:
            self._clear_view()
            self._log_to_main(f"[OK] {msg}\n", "ok")
        else:
            self._log_to_main(f"[ERROR] Failed to clear device logcat buffer: {msg}\n", "err")

    def _export_filtered(self) -> None:
        logs_dir = BASE_DIR / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = logs_dir / f"logcat_filtered_{ts}.txt"
        dest.write_text(self._viewer.toPlainText(), encoding="utf-8")
        self._log_to_main(f"[OK] Exported filtered logcat to {dest}\n", "ok")
        QMessageBox.information(self, "Logcat Exported", f"Saved filtered logs to:\n{dest}")

    def shutdown(self) -> None:
        self.stop_stream()
        for worker in (self._pid_worker, self._clear_worker):
            if worker is not None and worker.isRunning():
                worker.wait(1000)
