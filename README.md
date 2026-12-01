\# Yuri's Android Utility



Modular PySide6 desktop GUI for Android ROM porting, ADB, Fastboot, MTP, and scrcpy v5.x.



\## Features

\- \*\*ADB:\*\* Reboots, `adb root`/`remount`, drag-and-drop single \& split APK install, live searchable Package Browser/Debloater, MTP Explorer \& Shell pull, Push/Pull, Sideload, Wireless ADB.

\- \*\*Fastboot:\*\* Explicit `\_a`/`\_b` slot flashing, AVB flags restricted to `vbmeta\*`, `fastboot boot`, Batch Flash Queue (halt-on-error), dynamic logical partition controls, guarded Metadata/Userdata reset \& OEM-aware bootloader controls.

\- \*\*Scrcpy v5.x:\*\* Presets, HW decoding, audio routing, MP4/MKV recording, virtual displays, detached concurrent sessions.

\- \*\*Extras:\*\* Porting props, Magisk/KernelSU module check, `logcat`/`crash`/`dmesg`/`pstore` dumps, safe read-only root partition backups, DSU controls.

\- \*\*Built-in Binary Manager:\*\* Automatically downloads official Google Platform-Tools and scrcpy (Latest or Pinned `v5.0.1`) on first launch.



\## Setup

```cmd

py -m venv .venv

.venv\\Scripts\\activate

pip install -r requirements.txt

python main.py

