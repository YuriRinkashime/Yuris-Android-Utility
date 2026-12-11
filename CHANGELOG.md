# Changelog

## v3.3.0 - 2026-12-11

- Added a five-step setup wizard with a configurable binaries folder, live destination and permissions preview, and per-component install progress.
- Added a guided updater with Markdown release notes, verified Windows downloads, a headless self-check before restart, and the existing rollback-safe executable swap.
- Made checked and unchecked radio buttons and checkboxes distinct across the dark theme.

## v3.2.1 - 2026-12-11

- Keep one wireless bookmark per device serial and update it in place when the address changes.
- Discover and reconnect to paired Android Wireless Debugging endpoints with mDNS. Use Wi-Fi routes when the primary interface lookup fails.
- Self-check Windows updates before replacement, restore the previous EXE if the swap fails, and remove the backup after a normal launch.
- Run CI and release actions on Node.js 24 and require the frozen EXE to pass its self-check before publishing.

## v3.2.0 - 2026-12-11

- Added portable Windows x64 builds with settings and runtime folders beside the executable, plus GitHub Release builds and SHA-256 manifests.
- Refreshed the interface with a midnight-navy theme, native Windows 11 caption tint, vector icons, a collapsible console, and toast notifications.
- Added Scrcpy USB-to-Wi-Fi handoff, saved wireless devices, optional Auto-Cast on connection, and persistent preset selection.
- Added background GitHub release checks, Markdown release notes, version skipping, and in-place updating for packaged Windows builds.

## v3.1.0 - 2026-12-02
- Fixed Windows ADB daemon pipe-inheritance hang in `DeviceMonitor` by launching `adb start-server` with `DEVNULL` and `close_fds=True`, raising poll timeouts to 5.0s with `stdin=DEVNULL`, and emitting manual Refresh diagnostics and troubleshooting hints to the Live Output Console.
- Added **Saved Flash Profiles** (`profiles/*.json`) inside Fastboot Batch Flash Queue with Save/Load/Delete controls and missing-image validation prior to execution.
- Added **Live Logcat Viewer** (`modules/logcat_tab.py`) with non-blocking `QProcess` streaming (`logcat -v threadtime`), severity color-coding, level/tag/PID-or-package/regex filters, Pause/Resume, Auto-Scroll, device buffer clear, and export to `logs/`.
- Added **ROM Tools** (`modules/rom_tools_tab.py`) featuring:
  - **Payload Dumper** (`payload-dumper-go` integration + dynamic GitHub release installer in Binary Manager).
  - **Boot / Recovery Image Tool** with pure-Python stdlib `ANDROID!` v0–v4 header inspector (`core/boot_inspector.py`) and local/ADB-root `magiskboot` unpack/repack/ramdisk inspection (with automatic `.bak` backups).
  - **DSU / GSI Launcher** with background stdlib `gzip` compression, uncompressed byte calculation, `VerificationActivity` intent launch, and `gsi_tool` status/disable/wipe controls.
- Updated whole-window `DropOverlay` and routing in `main.py` for `payload.bin`, `.gz`/`.img.gz`, context-aware `.img`/`.bin`, and `.zip` (ADB Sideload vs Payload Dumper prompt).

## v3.0.0 - 2026-12-01
- Replaced sidebar `QListWidget` with fixed-height `QButtonGroup` navigation to eliminate overlap glitches.
- Removed Qt `&` mnemonic underscores across tabs and cards.
- Added Telegram-style whole-window drag-and-drop overlay with auto-routing (`.apk`, `.img`/`.bin` with partition guessing, `.zip`, and push files).
- Added Terminal dropdown menu (CMD, Admin CMD, PowerShell, Admin PowerShell) with `bin/` preloaded on `PATH`.
- Added first-launch Binary Manager supporting Latest Official and SHA-256 verified pinned `scrcpy v5.0.1`.
- Added Windows MTP Explorer launcher, MTP scanner, and MTP folder puller.
- Added live searchable Package Browser/Debloater, `adb root`/`remount`/`disable-verity`, OEM-aware bootloader warnings, `pstore` bootloop log capture, and read-only root partition backup.
