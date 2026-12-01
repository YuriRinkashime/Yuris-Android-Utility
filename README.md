# Yuri's Android Utility

<p align="left">
  <img src="https://img.shields.io/badge/Version-3.0.0-0EA5E9?style=for-the-badge" alt="Version 3.0.0">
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

Modular **PySide6** desktop GUI wrapping `adb`, `fastboot`, `scrcpy v5.x`, and Windows MTP for fast Android ROM porting, flashing, debugging, and screen mirroring—without typing repetitive terminal commands.

---

## Key Features

| Module | Capabilities |
| :--- | :--- |
| **ADB** | One-click reboot targets (`system`, `recovery`, `bootloader`, `fastbootd`, `edl`, soft reboot), `adb root` / `remount` / `disable-verity`, single & split APK install, live searchable **Package Browser / Debloater**, Sideload, Push/Pull, Wireless ADB (`pair` / `connect` / `tcpip 5555`), and **Windows MTP Explorer / Pull**. |
| **Fastboot** | Explicit `_a`/`_b` slot flashing, AVB flags (`--disable-verity` / `--disable-verification`) locked strictly to `vbmeta*`, temporary `fastboot boot`, sequential **Batch Flash Queue** (halts immediately on error), dynamic logical partition management (`fastbootd`), guarded `metadata`/`userdata` reset, and OEM-aware bootloader warnings. |
| **Scrcpy v5.x** | One-click presets (Balanced, 120 FPS, Low Latency, Virtual Desktop, Audio Only), hardware decoding (`auto`/`d3d11va`), audio forwarding/duplication/mic, MP4/MKV session recording, `--new-display` virtual displays, and detached concurrent sessions. |
| **Extras** | ROM bring-up prop dumper, Magisk/KernelSU module inspection, timestamped `logcat` / `-b crash` / `dmesg` / `pstore` (`console-ramoops`) dumps, PNG screenshots, safe read-only root partition backups, DSU status/cleanup, and ADB daemon recovery. |
| **Core UX** | Background auto-detect device polling (auto-pauses during active jobs), whole-window drag-and-drop routing (`.apk`, `.img`, `.bin`, `.zip`, push files), live color-coded output console with inline CLI bar, **Terminal menu** (CMD / Admin CMD / PowerShell / Admin PowerShell with binaries preloaded on `PATH`), and built-in **Binary Manager** on first launch. |

---

## Project Structure

```text
Yuris-Android-Utility/
├── main.py                  # Main window, device routing, drag-and-drop overlay, terminal menu
├── core/
│   ├── binaries.py          # Resolves local bin/ executables and shared ADB environment
│   ├── device_monitor.py    # Background ADB + Fastboot device poller
│   ├── downloader.py        # Official Platform-Tools & scrcpy downloader (SHA-256 verified pinned option)
│   └── runner.py            # Non-blocking QProcess sequential queue & detached session runner
├── ui/
│   ├── common.py            # Dark terminal QSS, Card component, whole-window DropOverlay
│   └── binary_dialog.py     # First-launch & on-demand Binary Manager dialog
├── modules/
│   ├── adb_tab.py           # Power/Shell, Apps/Packages, Files/MTP/Sideload, Wireless ADB
│   ├── fastboot_tab.py      # Flash/Boot, Batch Queue, Dynamic Partitions, Wipe/Bootloader
│   ├── scrcpy_tab.py        # Presets, video/audio/HW-decode, recording, virtual display
│   └── extras_tab.py        # Porting diagnostics, logs/captures, root backups, DSU, daemon tools
├── setup.bat                # One-click Windows venv setup & launch
└── launch.bat               # Silent launcher (pythonw.exe)
```

---

## Quick Start (Windows)

### Option 1: One-Click Setup
1. Install **Python 3.11+** from [python.org](https://www.python.org/downloads/).
2. Clone or download this repository.
3. Double-click **`setup.bat`** — it creates `.venv`, installs `PySide6-Essentials`, and launches the app.
4. On first launch, the **Binary Manager** automatically downloads official Google Platform-Tools and `scrcpy` into `bin/`.

### Option 2: Manual CLI
```cmd
git clone [https://github.com/YuriRinkashime/Yuris-Android-Utility.git](https://github.com/YuriRinkashime/Yuris-Android-Utility.git)
cd Yuris-Android-Utility
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

After initial setup, use **`launch.bat`** anytime to open the GUI without a console window.

---

## Safety & Disclaimer

* Flashing custom images, erasing `metadata`/`userdata`, or changing bootloader lock state carries inherent risk of data loss or hard-bricking.
* Always keep a verified stock dump (`boot`, `init_boot`, `vendor_boot`, `vbmeta`) and a working recovery path before flashing.
* `fastboot flashing unlock` only applies to AOSP-compliant bootloaders; Xiaomi/Redmi/POCO, Samsung, and other OEM-locked devices require their respective official unlock workflows.

---

## License

Released under the [MIT License](LICENSE). Third-party binaries (`adb`, `fastboot`, `scrcpy`) and `PySide6-Essentials` (LGPLv3) are distributed under their own respective licenses.