# Changelog

## v3.0.0 - 2026-12-01
- Replaced sidebar `QListWidget` with fixed-height `QButtonGroup` navigation to eliminate overlap glitches.
- Removed Qt `&` mnemonic underscores across tabs and cards.
- Added Telegram-style whole-window drag-and-drop overlay with auto-routing (`.apk`, `.img`/`.bin` with partition guessing, `.zip`, and push files).
- Added Terminal dropdown menu (CMD, Admin CMD, PowerShell, Admin PowerShell) with `bin/` preloaded on `PATH`.
- Added first-launch Binary Manager supporting Latest Official and SHA-256 verified pinned `scrcpy v5.0.1`.
- Added Windows MTP Explorer launcher, MTP scanner, and MTP folder puller.
- Added live searchable Package Browser/Debloater, `adb root`/`remount`/`disable-verity`, OEM-aware bootloader warnings, `pstore` bootloop log capture, and read-only root partition backup.