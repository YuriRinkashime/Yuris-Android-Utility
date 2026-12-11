from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PySide6.QtCore import QThread, Signal

from core.binaries import APP_VERSION, IS_FROZEN

REPO = "YuriRinkashime/Yuris-Android-Utility"
LATEST_RELEASE_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
STABLE_VERSION = re.compile(
    r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
    re.ASCII,
)
NETWORK_TIMEOUT = 10


def version_key(tag: str) -> tuple[int, ...]:
    match = STABLE_VERSION.fullmatch(tag)
    if not match:
        raise ValueError(f"Expected a stable release version, got {tag!r}.")
    return tuple(map(int, match.groups()))


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int


@dataclass(frozen=True)
class Release:
    tag: str
    page: str
    notes: str
    executable: Asset | None
    checksums: Asset | None
    published_at: str = ""


class _GitHubRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if parts.scheme != "https" or parts.netloc not in {
            "github.com", "api.github.com", "objects.githubusercontent.com",
            "release-assets.githubusercontent.com",
        }:
            raise ValueError("GitHub returned an unexpected redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _request(url: str, accept: str = "*/*"):
    return build_opener(_GitHubRedirectHandler()).open(Request(url, headers={
        "User-Agent": f"YurisAndroidUtility/{APP_VERSION}",
        "Accept": accept,
    }), timeout=NETWORK_TIMEOUT)


def _asset(raw: dict, tag: str) -> Asset:
    url = raw["browser_download_url"]
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != "github.com" or not parts.path.startswith(
        f"/{REPO}/releases/download/{tag}/"
    ):
        raise ValueError("Release asset URL is outside the official repository.")
    return Asset(raw["name"], url, raw["size"])


def check_release() -> Release | None:
    try:
        with _request(LATEST_RELEASE_URL, "application/vnd.github+json") as response:
            data = json.loads(response.read(2 * 1024 * 1024))
    except HTTPError as exc:
        if exc.code == 404:  # The public repository has no published releases yet.
            exc.close()
            return None
        raise
    tag = data["tag_name"]
    if version_key(tag) <= version_key(APP_VERSION):
        return None
    assets = data.get("assets", [])
    executable = next((a for a in assets if re.fullmatch(r".*win64.*\.exe", a["name"], re.I)), None)
    sums = next((a for a in assets if a["name"].casefold() == "sha256sums.txt"), None)
    return Release(
        tag, f"https://github.com/{REPO}/releases/tag/{tag}", data.get("body") or "",
        _asset(executable, tag) if executable else None, _asset(sums, tag) if sums else None,
        data.get("published_at") or "",
    )


class UpdateCheckWorker(QThread):
    checked = Signal(object)
    failed = Signal(str)

    def run(self) -> None:
        try:
            self.checked.emit(check_release())
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.failed.emit(str(exc))


def _expected_digest(text: str, filename: str) -> str | None:
    for line in text.splitlines():
        fields = line.split(maxsplit=1)
        if len(fields) == 2 and fields[1].lstrip("*") == filename:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", fields[0]):
                raise ValueError("Invalid SHA-256 entry for the selected executable.")
            return fields[0].lower()
    return None


class UpdateDownloadWorker(QThread):
    downloaded = Signal(object, bool)
    progress = Signal(object, object)
    stage_changed = Signal(int, str)
    failed = Signal(str)

    def __init__(self, release: Release, parent=None, *, export_folder: Path | None = None) -> None:
        super().__init__(parent)
        self._release = release
        self._export_folder = export_folder

    def run(self) -> None:
        asset = self._release.executable
        install = self._export_folder is None
        if asset is None or (install and not (IS_FROZEN and os.name == "nt")):
            self.failed.emit("A packaged Windows release is required for this action.")
            return
        folder = None
        keep_for_installer = False
        try:
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]*\.exe", asset.name, re.I):
                raise ValueError("The release executable has an invalid filename.")
            if install and self._release.checksums is None:
                raise ValueError("Automatic updates require a release SHA-256 checksum.")
            if not install:
                exported = self._export_folder / asset.name
                if exported.exists():
                    raise FileExistsError(f"Choose a folder without an existing copy of {asset.name}.")
            folder = Path(tempfile.mkdtemp(prefix="yau-update-", dir=self._export_folder))
            destination = folder / "download.exe"
            self.stage_changed.emit(0, "Downloading the Windows executable…")
            digest = hashlib.sha256()
            received = 0
            with _request(asset.url) as response, destination.open("xb") as output:
                while chunk := response.read(256 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
                    if asset.size and received > asset.size:
                        raise ValueError("Download is larger than the release asset.")
                    self.progress.emit(received, asset.size)
            if received == 0 or (asset.size and received != asset.size):
                raise ValueError("Download size does not match the release asset.")
            expected = None
            if self._release.checksums:
                self.stage_changed.emit(1, "Verifying the release SHA-256 checksum…")
                with _request(self._release.checksums.url) as response:
                    contents = response.read(128 * 1024 + 1)
                    if len(contents) > 128 * 1024:
                        raise ValueError("The release checksum file is too large.")
                    expected = _expected_digest(contents.decode("utf-8-sig"), asset.name)
                if not expected or digest.hexdigest() != expected:
                    raise ValueError("SHA-256 verification failed for the release executable.")
            if install:
                self.stage_changed.emit(2, "SHA-256 verified. Running headless --self-check…")
                _run_self_check(destination)
                keep_for_installer = True
            else:
                # Windows rename refuses to overwrite a file created during the download.
                destination.rename(exported)
                destination = exported
            self.downloaded.emit(destination, bool(expected))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.failed.emit(str(exc))
        finally:
            if folder is not None and not keep_for_installer:
                shutil.rmtree(folder, ignore_errors=True)


def _run_self_check(executable: Path) -> None:
    try:
        result = subprocess.run(
            [str(executable), "--self-check"], cwd=executable.parent, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("The downloaded executable timed out during its self-check.") from exc
    if result.returncode:
        raise ValueError(f"The downloaded executable failed its self-check (exit {result.returncode}).")


def cleanup_update_backup() -> None:
    if IS_FROZEN:
        target = Path(sys.executable).resolve()
        try:
            target.with_name(target.name + ".bak").unlink(missing_ok=True)
        except OSError:
            # A locked backup can be retried on the next startup.
            pass


def launch_installer(download: Path) -> None:
    if not IS_FROZEN or os.name != "nt":
        raise OSError("In-app installation requires a packaged Windows executable.")

    target = Path(sys.executable).resolve()
    script = download.with_name("yau_update.bat")
    helper = download.with_name("yau_update.ps1")
    log = download.with_name("yau_update.log")
    payload = {"source": str(download), "target": str(target), "log": str(log),
               "batch": str(script), "ownerId": os.getpid()}
    arguments = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    # Encode paths as data so cmd metacharacters and Unicode cannot alter the script.
    command = f"""
$ErrorActionPreference = 'Stop'
$update = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString(
    [Convert]::FromBase64String('{arguments}')))
$source = $update.source
$target = $update.target
$log = $update.log
$backup = $target + '.bak'
$installDir = [IO.Path]::GetDirectoryName($target)
$owner = Get-Process -Id $update.ownerId -ErrorAction SilentlyContinue
if ($owner -and !$owner.WaitForExit(60000)) {{
    Set-Content -LiteralPath $log -Value 'The app did not exit within 60 seconds.'
    exit 1
}}
function Move-WithRetry($from, $to) {{
    for ($attempt = 0; ; $attempt++) {{
        try {{
            [IO.File]::Move($from, $to)
            return
        }} catch [IO.IOException] {{
            if ([IO.File]::Exists($to)) {{ throw }}
            if ($attempt -ge 39) {{ throw }}
            Start-Sleep -Milliseconds 500
        }}
    }}
}}

$env:PYINSTALLER_RESET_ENVIRONMENT = '1'
try {{
    $probe = Start-Process -FilePath $source -ArgumentList '--self-check' -WindowStyle Hidden -PassThru
    if (!$probe.WaitForExit(45000)) {{
        $probe.Kill()
        throw 'The updated executable timed out during its self-check.'
    }}
    if ($probe.ExitCode -ne 0) {{
        throw "The updated executable failed its self-check (exit $($probe.ExitCode))."
    }}

    $staged = [IO.Path]::Combine($installDir, '.yau-' + [guid]::NewGuid() + '.exe')
    [IO.File]::Copy($source, $staged)
    Move-WithRetry $target $backup
    try {{
        [IO.File]::Move($staged, $target)
    }} catch {{
        Move-WithRetry $backup $target
        throw
    }}
}} catch {{
    Set-Content -LiteralPath $log -Value $_
    if ($staged) {{
        try {{ [IO.File]::Delete($staged) }} catch {{ Add-Content -LiteralPath $log -Value $_ }}
    }}
}}
try {{
    $next = if ([IO.File]::Exists($target)) {{ $target }} else {{ $backup }}
    Start-Process -FilePath $next -WorkingDirectory $installDir
    if (![IO.File]::Exists($log)) {{
        [IO.File]::Delete($source)
        [IO.File]::Delete($update.batch)
        [IO.File]::Delete($PSCommandPath)
        [IO.Directory]::Delete([IO.Path]::GetDirectoryName($source))
    }}
}} catch {{
    Add-Content -LiteralPath $log -Value $_
}}
"""
    helper.write_text(command, encoding="ascii")
    script.write_text(
        '@echo off\n"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" '
        '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0yau_update.ps1"\n',
        encoding="ascii",
    )
    # Keep the batch path out of cmd.exe's command line, where percent signs expand.
    env = {**os.environ, "YAU_UPDATE_BATCH": str(script)}
    cmd = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
    subprocess.Popen(
        f'"{cmd}" /d /v:off /c ""%YAU_UPDATE_BATCH%""',
        executable=cmd, env=env, cwd=target.parent, creationflags=subprocess.CREATE_NO_WINDOW,
    )
