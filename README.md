# Yuri's Android Utility

<p align="left">
  <img src="https://img.shields.io/badge/Version-3.3.0-2563EB?style=for-the-badge" alt="Version 3.3.0">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/UI-PySide6-41CD52?style=for-the-badge&logo=qt&logoColor=white" alt="PySide6">
  <img src="https://img.shields.io/badge/Platform-Windows-0078D6?style=for-the-badge&logo=windows&logoColor=white" alt="Windows">
  <a href="https://github.com/YuriRinkashime/Yuris-Android-Utility/actions/workflows/ci.yml">
    <img src="https://github.com/YuriRinkashime/Yuris-Android-Utility/actions/workflows/ci.yml/badge.svg" alt="CI Status">
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-MIT-F59E0B?style=for-the-badge" alt="MIT License">
  </a>
</p>

Modular **PySide6** desktop GUI wrapping `adb`, `fastboot`, `scrcpy v5.x`, `payload-dumper-go`, `magiskboot`, and Windows MTP for fast Android ROM porting, flashing, debugging, and screen mirroring—without typing repetitive terminal commands.

---

## Key Features

| Module | Capabilities |
| :--- | :--- |
| **ADB** | One-click reboot targets (`system`, `recovery`, `bootloader`, `fastbootd`, `edl`, soft reboot), `adb root` / `remount` / `disable-verity`, single & split APK install, live searchable **Package Browser / Debloater**, Sideload, Push/Pull, Wireless ADB (`pair` / `connect` / `tcpip 5555`), and **Windows MTP Explorer / Pull**. |
| **Fastboot** | Explicit `_a`/`_b` slot flashing, AVB flags (`--disable-verity` / `--disable-verification`) locked strictly to `vbmeta*`, temporary `fastboot boot`, sequential **Batch Flash Queue** with **Saved Flash Profiles** (`profiles/*.json`, missing-file validation before execution), dynamic logical partition management (`fastbootd`), guarded `metadata`/`userdata` reset, and OEM-aware bootloader warnings. |
| **Scrcpy v5.x** | USB-to-Wi-Fi casting, saved wireless devices, optional Auto-Cast on connection, one-click presets (Balanced, 120 FPS, Low Latency, Virtual Desktop, Audio Only), hardware decoding (`auto`/`d3d11va`), audio forwarding/duplication/mic, MP4/MKV session recording, `--new-display` virtual displays, and detached concurrent sessions. |
| **Logcat** | Non-blocking real-time `adb logcat -v threadtime` viewer with color-coded severity (`V`/`D`/`I`/`W`/`E`/`F`), minimum level selector, tag filter, PID / package name resolution, keyword/regex search, Pause/Resume, Auto-Scroll, device buffer clear (`logcat -c`), and filtered export to `logs/`. |
| **ROM Tools** | **Payload Dumper** (`payload-dumper-go` for OTA `.zip` / `payload.bin`, partition listing, quick/custom extraction), **Boot / Recovery Image Tool** (pure-Python `ANDROID!` v0–v4 header inspector + local/ADB-root `magiskboot` unpack/repack/ramdisk inspection with automatic `.bak` backups), and **DSU / GSI Launcher** (background `gzip` compression, size calculation, `VerificationActivity` intent launch, `gsi_tool` controls). |
| **Extras** | ROM bring-up prop dumper, Magisk/KernelSU module inspection, timestamped `logcat` / `-b crash` / `dmesg` / `pstore` (`console-ramoops`) dumps, PNG screenshots, safe read-only root partition backups, DSU status/cleanup, and ADB daemon recovery. |
| **Core UX** | Windows 11 dark title bar, collapsible output console with inline CLI bar, non-blocking notifications, guided GitHub release updates, pipe-safe background device polling with manual Refresh diagnostics, context-aware drag-and-drop routing, **Terminal menu**, and **Binaries / Setup**. |

---

## Project Structure

```text
Yuris-Android-Utility/
├── main.py                  # Main window, device routing, drag-and-drop overlay, terminal menu
├── build_exe.py              # One-file Windows build and release checksums
├── core/
│   ├── binaries.py          # Resolves executables from the configured binaries directory or PATH
│   ├── boot_inspector.py    # Pure-Python stdlib ANDROID! v0-v4 / VNDRBOOT header inspector
│   ├── device_monitor.py    # Windows-safe ADB + Fastboot poller with manual refresh diagnostics
│   ├── downloader.py        # Platform-Tools, scrcpy (pinned SHA-256), & payload-dumper-go downloader
│   ├── runner.py            # Non-blocking QProcess sequential queue and session runner
│   ├── settings.py          # Portable JSON preferences
│   ├── updater.py           # GitHub release check and Windows update handoff
│   └── wireless.py          # Background USB-to-Wi-Fi handoff
├── ui/
│   ├── common.py            # Theme, cards, toast notifications, and drag-and-drop overlay
│   ├── setup_wizard.py      # First-launch and on-demand binary setup
│   ├── icons.py             # Vector app and navigation icons
│   ├── update_dialog.py     # Release notes and update preferences
│   └── win_dwm.py           # Native Windows 11 caption styling
├── modules/
│   ├── adb_tab.py           # Power/Shell, Apps/Packages, Files/MTP/Sideload, Wireless ADB
│   ├── fastboot_tab.py      # Flash/Boot, Batch Queue + JSON Profiles, Dynamic Partitions, Wipe
│   ├── scrcpy_tab.py        # Presets, video/audio/HW-decode, recording, virtual display
│   ├── logcat_tab.py        # Real-time color-coded Logcat stream with filters & export
│   ├── rom_tools_tab.py     # Payload Dumper, Boot/Recovery Image Tool, DSU/GSI Launcher
│   └── extras_tab.py        # Porting diagnostics, logs/captures, root backups, DSU, daemon tools
├── setup.bat                # One-click Windows venv setup & launch
└── launch.bat               # Silent launcher (pythonw.exe)
```

---

## Quick Start (Windows)

### Option 1: Portable EXE

1. Download `YurisAndroidUtility-v3.3.0-win64.exe` or the portable ZIP from the [v3.3.0 release](https://github.com/YuriRinkashime/Yuris-Android-Utility/releases/tag/v3.3.0). Release downloads include `SHA256SUMS.txt`.
2. Put the EXE in a writable folder and launch it. **Binaries / Setup** can install the required Android tools into the portable `bin/` folder or a custom location.
3. Keep `bin/`, `logs/`, `pulls/`, `recordings/`, `profiles/`, and `settings.json` beside the EXE if you move the installation. A custom binaries folder is stored as an absolute path in `settings.json`. Use **Binaries / Setup** to select its new location if you move it.

Use **Check Updates** in the sidebar to view release notes or change the startup check preference. Automatic replacement requires a matching SHA-256 checksum and a successful headless self-check. The updater keeps a backup until the updated app starts normally. Source installs can download the Windows EXE to a folder.

### Option 2: One-Click Source Setup
1. Install **Python 3.11+** from [python.org](https://www.python.org/downloads/).
2. Clone or download this repository.
3. Double-click **`setup.bat`** — it creates `.venv`, installs `PySide6-Essentials`, and launches the app.
4. On first launch, use **Binaries / Setup** to install Google Platform-Tools, `scrcpy`, and optional `payload-dumper-go`.

### Option 3: Manual Source Setup
```cmd
git clone https://github.com/YuriRinkashime/Yuris-Android-Utility.git
cd Yuris-Android-Utility
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

After initial setup, use **`launch.bat`** anytime to open the GUI without a console window.

## Wireless Casting

On a trusted Wi-Fi network, authorize the Android device over USB and select it in the top bar. Open **Scrcpy → Auto Wireless Cast → Auto Connect / Cast Wirelessly**. Keep USB connected until the app confirms the wireless cast. Use **Cast** or **Reconnect** to reuse a saved address.

For Android 11 and later, pair the phone once through **Wireless Debugging** using the ADB module. In Scrcpy, choose **mDNS Scan**, select the discovered device, and choose **Connect** to save its current address. If a USB-only bookmark goes stale, repeat the USB handoff to refresh it.

## Build the Windows EXE

From the repository root on Windows x64, create the virtual environment and install the runtime and build dependencies. GitHub Actions uses Python 3.13 for release builds.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-build.txt
.\.venv\Scripts\python.exe build_exe.py --portable
```

The build writes the windowed EXE, portable ZIP, and `SHA256SUMS.txt` to `dist/`. Omit `--portable` to build the EXE and its checksum only.

---

## Safety & Disclaimer

* Flashing custom images, erasing `metadata`/`userdata`, modifying boot images, or changing bootloader lock state carries inherent risk of data loss or hard-bricking.
* Always keep a verified stock dump (`boot`, `init_boot`, `vendor_boot`, `vbmeta`) and a working recovery path before flashing.
* `fastboot flashing unlock` only applies to AOSP-compliant bootloaders; Xiaomi/Redmi/POCO, Samsung, and other OEM-locked devices require their respective official unlock workflows.

---

## License

Released under the [MIT License](LICENSE). Third-party binaries (`adb`, `fastboot`, `scrcpy`, `payload-dumper-go`) and `PySide6-Essentials` (LGPLv3) are distributed under their own respective licenses.
