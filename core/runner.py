from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from PySide6.QtCore import QObject, QProcess, Signal

from core.binaries import BASE_DIR, Binaries, format_cmd


@dataclass(frozen=True)
class CommandJob:
    executable: str | None
    args: list[str]
    output_file: Path | None = None
    display_label: str = ""
    working_dir: Path | None = None


class CommandRunner(QObject):
    log_chunk = Signal(str, str)  # (text, level: cmd|out|err|ok|warn|info)
    busy_changed = Signal(bool)
    sessions_changed = Signal(int)

    def __init__(self, binaries: Binaries, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._bin = binaries
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self._proc.readyReadStandardOutput.connect(self._on_stdout)
        self._proc.readyReadStandardError.connect(self._on_stderr)
        self._proc.finished.connect(self._on_finished)
        self._proc.errorOccurred.connect(self._on_error)

        self._queue: deque[CommandJob] = deque()
        self._total_steps = 0
        self._current_step = 0
        self._aborted = False

        self._output_file: Path | None = None
        self._file_handle: BinaryIO | None = None
        self._sessions: list[QProcess] = []

    @property
    def is_busy(self) -> bool:
        return self._proc.state() != QProcess.ProcessState.NotRunning

    def run(
        self,
        executable: str | None,
        args: list[str],
        output_file: Path | None = None,
        display_label: str = "",
        working_dir: Path | None = None,
    ) -> bool:
        return self.run_queue([CommandJob(executable, args, output_file, display_label, working_dir)])

    def run_queue(self, jobs: list[CommandJob]) -> bool:
        if not jobs:
            return False
        if self.is_busy:
            self.log_chunk.emit("[WARN] A task is already running. Abort or wait for it to finish.\n", "warn")
            return False
        for job in jobs:
            if not job.executable:
                self.log_chunk.emit("[ERROR] Required binary not found. Open Binaries / Setup to install.\n", "err")
                return False

        self._queue = deque(jobs)
        self._total_steps = len(jobs)
        self._current_step = 0
        self._aborted = False
        self.busy_changed.emit(True)
        self._start_next()
        return True

    def _start_next(self) -> None:
        if not self._queue:
            self.busy_changed.emit(False)
            return

        job = self._queue.popleft()
        self._current_step += 1
        self._output_file = job.output_file

        if job.output_file is not None:
            try:
                job.output_file.parent.mkdir(parents=True, exist_ok=True)
                self._file_handle = job.output_file.open("wb")
            except OSError as exc:
                self._output_file = None
                self._queue.clear()
                self.busy_changed.emit(False)
                self.log_chunk.emit(f"[ERROR] Cannot open output file: {exc}\n\n", "err")
                return

        assert job.executable is not None
        prefix = f"[{self._current_step}/{self._total_steps}] " if self._total_steps > 1 else ""
        shown = job.display_label or format_cmd(Path(job.executable).name, job.args)
        self.log_chunk.emit(f"{prefix}$ {shown}\n", "cmd")
        self._proc.setProcessEnvironment(self._bin.process_env())
        self._proc.setWorkingDirectory(str(job.working_dir) if job.working_dir else str(BASE_DIR))
        self._proc.start(job.executable, job.args)

    def abort(self) -> None:
        if not self.is_busy:
            return
        self._aborted = True
        self._queue.clear()
        self.log_chunk.emit("[WARN] Terminating active process...\n", "warn")
        self._proc.terminate()
        if not self._proc.waitForFinished(1500):
            self._proc.kill()

    def launch_session(
        self, executable: str | None, args: list[str], tag: str = "scrcpy",
        on_started: Callable[[], None] | None = None,
    ) -> bool:
        if not executable:
            self.log_chunk.emit(f"[ERROR] {tag} binary not found. Open Binaries / Setup to install.\n", "err")
            return False

        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setProcessEnvironment(self._bin.process_env())
        proc.setWorkingDirectory(str(Path(executable).parent))

        def cleanup() -> None:
            if proc in self._sessions:
                self._sessions.remove(proc)
                self.sessions_changed.emit(len(self._sessions))
            proc.deleteLater()

        def on_read() -> None:
            raw = bytes(proc.readAllStandardOutput())
            data = raw.decode("utf-8", errors="replace")
            for line in data.replace("\r\n", "\n").splitlines():
                if line.strip():
                    lvl = "err" if "ERROR:" in line else "out"
                    self.log_chunk.emit(f"[{tag}] {line}\n", lvl)

        def on_done(code: int, _status: QProcess.ExitStatus) -> None:
            self.log_chunk.emit(f"[{tag}] Session closed (exit {code}).\n", "ok" if code == 0 else "warn")
            cleanup()

        def on_err(error: QProcess.ProcessError) -> None:
            if error == QProcess.ProcessError.FailedToStart:
                self.log_chunk.emit(f"[{tag}] Failed to start (check binary path/permissions).\n", "err")
                cleanup()

        proc.readyReadStandardOutput.connect(on_read)
        proc.finished.connect(on_done)
        proc.errorOccurred.connect(on_err)
        if on_started is not None:
            proc.started.connect(on_started)

        self.log_chunk.emit(f"$ {format_cmd(Path(executable).name, args)}\n", "cmd")
        self._sessions.append(proc)
        self.sessions_changed.emit(len(self._sessions))
        proc.start(executable, args)
        return True

    def kill_sessions(self) -> None:
        for proc in list(self._sessions):
            proc.terminate()
            if not proc.waitForFinished(1000):
                proc.kill()

    def shutdown(self) -> None:
        self.abort()
        self.kill_sessions()

    def _close_output_file(self, report: bool) -> None:
        if self._file_handle is not None:
            self._file_handle.close()
            self._file_handle = None
        if report and self._output_file is not None:
            self.log_chunk.emit(f"[OK] Saved output to {self._output_file}\n", "ok")
        self._output_file = None

    def _on_stdout(self) -> None:
        raw = bytes(self._proc.readAllStandardOutput())
        if self._file_handle is not None:
            self._file_handle.write(raw)
            return
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        if text:
            self.log_chunk.emit(text, "out")

    def _on_stderr(self) -> None:
        raw = bytes(self._proc.readAllStandardError())
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        if not text:
            return
        low = text.lower()
        level = "err" if ("failed" in low or "error:" in low or "cannot load" in low) else "out"
        self.log_chunk.emit(text, level)

    def _on_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        ok = (exit_code == 0) and (status == QProcess.ExitStatus.NormalExit) and (not self._aborted)
        self._close_output_file(report=ok)

        if self._aborted or status == QProcess.ExitStatus.CrashExit:
            self._queue.clear()
            self.busy_changed.emit(False)
            self.log_chunk.emit("[WARN] Process was terminated.\n\n", "warn")
            return

        if ok:
            if self._queue:
                self.log_chunk.emit(f"[OK] Step {self._current_step}/{self._total_steps} succeeded.\n", "ok")
                self._start_next()
            else:
                self.busy_changed.emit(False)
                if self._total_steps > 1:
                    self.log_chunk.emit(f"[OK] Batch complete ({self._total_steps}/{self._total_steps}).\n\n", "ok")
                else:
                    self.log_chunk.emit("[OK] Done (exit 0).\n\n", "ok")
        else:
            remaining = len(self._queue)
            self._queue.clear()
            self.busy_changed.emit(False)
            extra = f" Halted batch ({remaining} remaining step(s) skipped)." if remaining else ""
            self.log_chunk.emit(f"[FAIL] Exited with code {exit_code}.{extra}\n\n", "err")

    def _on_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._close_output_file(report=False)
            self._queue.clear()
            self.busy_changed.emit(False)
            self.log_chunk.emit("[ERROR] Failed to start process (check binary path/permissions).\n\n", "err")
