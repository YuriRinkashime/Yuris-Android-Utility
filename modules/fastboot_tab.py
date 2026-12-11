from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.binaries import BASE_DIR, format_cmd
from ui.common import Card, make_file_picker, make_scroll_page

PROFILES_DIR = BASE_DIR / "profiles"

COMMON_PARTITIONS = [
    "boot",
    "init_boot",
    "vendor_boot",
    "dtbo",
    "vbmeta",
    "vbmeta_system",
    "vbmeta_vendor",
    "recovery",
    "super",
    "system",
    "vendor",
    "product",
    "system_ext",
    "odm",
    "cust",
    "logo",
    "metadata",
    "userdata",
]

NON_SLOTTED_PARTITIONS = {
    "super",
    "userdata",
    "metadata",
    "cache",
    "persist",
    "misc",
    "frp",
    "cust",
}

CRITICAL_PARTITIONS = {
    "preloader",
    "preloader_a",
    "preloader_b",
    "lk",
    "lk2",
    "xbl",
    "abl",
    "sbl1",
    "tz",
    "gpt",
    "pgpt",
    "md1img",
}

LOGICAL_PARTITIONS = {"system", "vendor", "product", "system_ext", "odm"}

SLOT_MODES = [
    "Active (default)",
    "Slot A (_a)",
    "Slot B (_b)",
    "Both Slots (--slot=all)",
]


def _strip_slot_suffix(part: str) -> str:
    low = part.lower()
    if low.endswith("_a") or low.endswith("_b"):
        return part[:-2]
    return part


def _guess_partition_from_filename(path: str) -> str | None:
    stem = Path(path).stem.lower()
    # Check longest partition names first so init_boot / vendor_boot / vbmeta_system match before boot / vbmeta
    for part in sorted(COMMON_PARTITIONS, key=len, reverse=True):
        if stem == part or stem.startswith(f"{part}_") or stem.startswith(f"{part}-") or f"_{part}" in stem:
            return part
    return None


def _build_flash_args_from_spec(
    partition: str,
    slot_mode: str,
    image_path: str,
    disable_verity: bool,
    disable_verification: bool,
) -> tuple[list[str], str]:
    raw_part = partition.strip() or "<partition>"
    clean_base = _strip_slot_suffix(raw_part)
    is_non_slotted = clean_base.lower() in NON_SLOTTED_PARTITIONS
    is_vbmeta = clean_base.lower().startswith("vbmeta")

    args: list[str] = []
    target_part = raw_part

    if not is_non_slotted:
        if slot_mode == SLOT_MODES[1]:
            target_part = f"{clean_base}_a"
        elif slot_mode == SLOT_MODES[2]:
            target_part = f"{clean_base}_b"
        elif slot_mode == SLOT_MODES[3]:
            args.append("--slot=all")
            target_part = clean_base

    if is_vbmeta:
        if disable_verity:
            args.append("--disable-verity")
        if disable_verification:
            args.append("--disable-verification")

    img = image_path.strip() or "<image.img>"
    args.extend(["flash", target_part, img])
    return args, target_part


def _sanitize_profile_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()).strip("._")
    return cleaned or "profile"


class FastbootTab(QWidget):
    profile_saved = Signal(str)

    def __init__(
        self,
        run_fb: Callable[[list[str]], None],
        run_fb_queue: Callable[[list[list[str]]], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._run_fb = run_fb
        self._run_fb_queue = run_fb_queue
        self._batch_items: list[dict[str, object]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 6)
        root.setSpacing(8)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_flash_tab(), "Flash / Boot")
        self._tabs.addTab(self._build_batch_tab(), "Batch Flash Queue")
        self._tabs.addTab(self._build_controls_tab(), "Controls / Dynamic")
        self._tabs.addTab(self._build_danger_tab(), "Wipe / Bootloader")
        root.addWidget(self._tabs)

        self._refresh_profile_list()

    def load_dropped_image(self, path: str) -> str | None:
        self._tabs.setCurrentIndex(0)
        self._img_path.setText(path)
        guessed = _guess_partition_from_filename(path)
        if guessed:
            self._part_combo.setCurrentText(guessed)
        return guessed

    def _build_flash_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        flash_card = Card("Flash Partition or Temporary Boot")

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Partition:"))
        self._part_combo = QComboBox()
        self._part_combo.setEditable(True)
        self._part_combo.addItems(COMMON_PARTITIONS)
        self._part_combo.setMinimumWidth(165)

        row1.addWidget(self._part_combo)
        row1.addSpacing(8)
        row1.addWidget(QLabel("Slot:"))
        self._slot_combo = QComboBox()
        self._slot_combo.addItems(SLOT_MODES)
        self._slot_combo.setMinimumWidth(165)
        row1.addWidget(self._slot_combo)

        self._slot_hint = QLabel("")
        self._slot_hint.setObjectName("MutedLabel")
        row1.addWidget(self._slot_hint)
        row1.addStretch(1)
        flash_card.body.addLayout(row1)

        img_row, self._img_path = make_file_picker(
            self,
            "Drop .img / .bin anywhere on window or Browse...",
            "Images (*.img *.bin);;All Files (*)",
        )
        flash_card.body.addLayout(img_row)

        flags_row = QHBoxLayout()
        self._chk_verity = QCheckBox("--disable-verity")
        self._chk_verif = QCheckBox("--disable-verification")
        self._avb_hint = QLabel("AVB flags only apply to vbmeta* partitions")
        self._avb_hint.setObjectName("MutedLabel")
        flags_row.addWidget(self._chk_verity)
        flags_row.addWidget(self._chk_verif)
        flags_row.addSpacing(10)
        flags_row.addWidget(self._avb_hint)
        flags_row.addStretch(1)
        flash_card.body.addLayout(flags_row)

        self._preview = QLineEdit()
        self._preview.setObjectName("CmdPreview")
        self._preview.setReadOnly(True)
        self._preview.setAcceptDrops(False)
        flash_card.body.addWidget(self._preview)

        act_row = QHBoxLayout()
        btn_flash = QPushButton("Flash Partition")
        btn_flash.setObjectName("PrimaryBtn")
        btn_flash.clicked.connect(self._flash_partition)

        btn_boot = QPushButton("Temp Boot Image (fastboot boot)")
        btn_boot.setObjectName("AccentBtn")
        btn_boot.clicked.connect(self._temp_boot)

        btn_queue = QPushButton("+ Add to Batch Queue")
        btn_queue.clicked.connect(self._add_current_to_batch)

        act_row.addWidget(btn_flash)
        act_row.addWidget(btn_boot)
        act_row.addWidget(btn_queue)
        act_row.addStretch(1)
        flash_card.body.addLayout(act_row)
        layout.addWidget(flash_card)

        layout.addStretch(1)

        self._part_combo.currentTextChanged.connect(self._on_partition_changed)
        self._slot_combo.currentIndexChanged.connect(self._update_preview)
        self._img_path.textChanged.connect(self._update_preview)
        self._chk_verity.toggled.connect(self._update_preview)
        self._chk_verif.toggled.connect(self._update_preview)
        self._on_partition_changed(self._part_combo.currentText())
        return make_scroll_page(page)

    def _build_batch_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        prof_card = Card("Saved Flash Profiles (profiles/*.json)")
        p_row1 = QHBoxLayout()
        p_row1.addWidget(QLabel("Profile:"))
        self._profile_combo = QComboBox()
        self._profile_combo.setMinimumWidth(220)
        btn_load_prof = QPushButton("Load Profile")
        btn_load_prof.setObjectName("PrimaryBtn")
        btn_load_prof.clicked.connect(self._load_profile)

        btn_del_prof = QPushButton("Delete Profile")
        btn_del_prof.setObjectName("DangerBtn")
        btn_del_prof.clicked.connect(self._delete_profile)

        btn_reload_list = QPushButton("Reload List")
        btn_reload_list.clicked.connect(self._refresh_profile_list)

        p_row1.addWidget(self._profile_combo, 1)
        p_row1.addWidget(btn_load_prof)
        p_row1.addWidget(btn_del_prof)
        p_row1.addWidget(btn_reload_list)
        prof_card.body.addLayout(p_row1)

        p_row2 = QHBoxLayout()
        p_row2.addWidget(QLabel("Name:"))
        self._profile_name = QLineEdit()
        self._profile_name.setPlaceholderText("e.g. Pixel_Stock_Flash")
        self._profile_name.setAcceptDrops(False)

        p_row2.addWidget(self._profile_name, 1)
        p_row2.addWidget(QLabel("Device:"))
        self._profile_device = QLineEdit()
        self._profile_device.setPlaceholderText("Optional codename (e.g. cheetah)")
        self._profile_device.setAcceptDrops(False)
        self._profile_device.setMaximumWidth(210)

        btn_save_prof = QPushButton("Save Profile")
        btn_save_prof.setObjectName("AccentBtn")
        btn_save_prof.clicked.connect(self._save_profile)

        p_row2.addWidget(self._profile_device)
        p_row2.addWidget(btn_save_prof)
        prof_card.body.addLayout(p_row2)
        layout.addWidget(prof_card)

        card = Card("Batch Port Flash Queue")

        self._batch_table = QTableWidget(0, 4)
        self._batch_table.setHorizontalHeaderLabels(["Status", "Target", "Image File", "Exact Command"])
        self._batch_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._batch_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._batch_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._batch_table.setAlternatingRowColors(True)
        self._batch_table.verticalHeader().setVisible(False)
        self._batch_table.setMinimumHeight(180)
        hdr = self._batch_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        card.body.addWidget(self._batch_table)

        opt_row = QHBoxLayout()
        self._chk_batch_reboot = QCheckBox("Reboot to System after batch succeeds")
        opt_row.addWidget(self._chk_batch_reboot)
        opt_row.addStretch(1)
        card.body.addLayout(opt_row)

        btn_row = QHBoxLayout()
        btn_run = QPushButton("Run Batch Queue")
        btn_run.setObjectName("PrimaryBtn")
        btn_run.clicked.connect(self._run_batch)

        btn_up = QPushButton("Move Up")
        btn_down = QPushButton("Move Down")
        btn_rm = QPushButton("Remove Selected")
        btn_clear = QPushButton("Clear Queue")
        btn_clear.setObjectName("DangerBtn")

        btn_up.clicked.connect(lambda _=False: self._move_batch(-1))
        btn_down.clicked.connect(lambda _=False: self._move_batch(1))
        btn_rm.clicked.connect(self._remove_batch_row)
        btn_clear.clicked.connect(self._clear_batch)

        for b in (btn_run, btn_up, btn_down, btn_rm, btn_clear):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        card.body.addLayout(btn_row)
        layout.addWidget(card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _build_controls_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        ctrl_card = Card("Inspection, Slots and Reboots")
        grid = QGridLayout()
        grid.setSpacing(8)
        controls = [
            ("Check fastbootd", ["getvar", "is-userspace"]),
            ("Current Slot", ["getvar", "current-slot"]),
            ("Getvar All", ["getvar", "all"]),
            ("Set Slot A", ["--set-active=a"]),
            ("Set Slot B", ["--set-active=b"]),
            ("Cancel VAB Snapshot", ["snapshot-update", "cancel"]),
            ("Reboot System", ["reboot"]),
            ("Reboot Bootloader", ["reboot-bootloader"]),
            ("Reboot Fastbootd", ["reboot", "fastboot"]),
            ("Reboot Recovery", ["reboot", "recovery"]),
            ("Continue Boot", ["continue"]),
        ]
        for idx, (label, args) in enumerate(controls):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, a=args: self._run_fb(a))
            grid.addWidget(btn, idx // 4, idx % 4)
        ctrl_card.body.addLayout(grid)
        layout.addWidget(ctrl_card)

        dyn_card = Card("Dynamic Logical Partitions (Requires fastbootd)")
        row = QHBoxLayout()
        self._dyn_part = QLineEdit()
        self._dyn_part.setPlaceholderText("Logical partition (e.g. product_a, system_a)")
        self._dyn_part.setAcceptDrops(False)
        self._dyn_size = QLineEdit()
        self._dyn_size.setPlaceholderText("Size in bytes (for create/resize)")
        self._dyn_size.setMaximumWidth(210)
        self._dyn_size.setAcceptDrops(False)
        row.addWidget(self._dyn_part, 1)
        row.addWidget(self._dyn_size)
        dyn_card.body.addLayout(row)

        d_btns = QHBoxLayout()
        btn_del = QPushButton("Delete Logical Partition")
        btn_del.setObjectName("DangerBtn")
        btn_create = QPushButton("Create Logical Partition")
        btn_resize = QPushButton("Resize Logical Partition")

        btn_del.clicked.connect(self._delete_logical)
        btn_create.clicked.connect(self._create_logical)
        btn_resize.clicked.connect(self._resize_logical)

        d_btns.addWidget(btn_del)
        d_btns.addWidget(btn_create)
        d_btns.addWidget(btn_resize)
        d_btns.addStretch(1)
        dyn_card.body.addLayout(d_btns)
        layout.addWidget(dyn_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _build_danger_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 6, 8)
        layout.setSpacing(10)

        wipe_card = Card("Data / Metadata Reset (Destructive)", danger=True)
        wgrid = QGridLayout()
        wgrid.setSpacing(8)

        btn_meta = QPushButton("Erase Metadata")
        btn_user_meta = QPushButton("Erase Userdata + Metadata")
        btn_wipe = QPushButton("Format Userdata (-w)")
        btn_erase_sel = QPushButton("Erase Selected Partition")

        for idx, b in enumerate((btn_meta, btn_user_meta, btn_wipe, btn_erase_sel)):
            b.setObjectName("DangerBtn")
            wgrid.addWidget(b, idx // 2, idx % 2)

        btn_meta.clicked.connect(
            lambda _=False: self._confirm_and_run(
                ["erase", "metadata"],
                "Resets /metadata (FBE encryption keys and Virtual A/B snapshot state). Existing /data becomes unreadable until formatted.",
            )
        )
        btn_user_meta.clicked.connect(self._erase_userdata_metadata)
        btn_wipe.clicked.connect(
            lambda _=False: self._confirm_and_run(
                ["-w"],
                "Formats /userdata and wipes /metadata (all apps and internal storage). Back up personal files and stock images first.",
            )
        )
        btn_erase_sel.clicked.connect(self._erase_selected)
        wipe_card.body.addLayout(wgrid)
        layout.addWidget(wipe_card)

        bl_card = Card("Bootloader Lock State (OEM-Dependent)", danger=True)
        oem_note = QLabel(
            "OEM Compatibility: 'fastboot flashing unlock' only works on AOSP-compliant bootloaders (Pixel, Nothing, generic). "
            "Xiaomi/Redmi/POCO require official Mi Unlock + bound account; Samsung uses Download Mode (Odin); "
            "Motorola/Realme/Oppo/Vivo require OEM unlock keys or tools."
        )
        oem_note.setObjectName("WarnBanner")
        oem_note.setWordWrap(True)
        bl_card.body.addWidget(oem_note)

        bl_row = QHBoxLayout()
        btn_unlock = QPushButton("Unlock Bootloader (AOSP / Generic Only)")
        btn_lock = QPushButton("Lock Bootloader (Stock Firmware Only)")
        btn_unlock.setObjectName("DangerBtn")
        btn_lock.setObjectName("DangerBtn")

        btn_unlock.clicked.connect(
            lambda _=False: self._confirm_and_run(
                ["flashing", "unlock"],
                "AOSP/Generic fastboot unlock (does NOT work on Xiaomi/Samsung/locked OEMs). Triggers a full factory wipe if accepted.",
            )
        )
        btn_lock.clicked.connect(
            lambda _=False: self._confirm_and_run(
                ["flashing", "lock"],
                "SEVERE BRICK RISK: Locking the bootloader on a custom ROM, rooted boot, or disabled vbmeta will HARD-BRICK or bootloop the device. Only lock on 100% stock signed firmware.",
            )
        )
        bl_row.addWidget(btn_unlock)
        bl_row.addWidget(btn_lock)
        bl_row.addStretch(1)
        bl_card.body.addLayout(bl_row)
        layout.addWidget(bl_card)

        layout.addStretch(1)
        return make_scroll_page(page)

    def _on_partition_changed(self, part: str) -> None:
        clean = part.strip().lower()
        base = _strip_slot_suffix(clean)

        is_non_slotted = base in NON_SLOTTED_PARTITIONS
        self._slot_combo.setEnabled(not is_non_slotted)
        self._slot_hint.setText("Non-slotted partition" if is_non_slotted else "")

        is_vbmeta = base.startswith("vbmeta")
        self._chk_verity.setEnabled(is_vbmeta)
        self._chk_verif.setEnabled(is_vbmeta)
        self._chk_verity.setChecked(is_vbmeta)
        self._chk_verif.setChecked(is_vbmeta)
        self._avb_hint.setText(
            "Enabled for vbmeta AVB header" if is_vbmeta else "AVB flags only apply to vbmeta* partitions"
        )
        self._update_preview()

    def _build_flash_args(self) -> tuple[list[str], str]:
        return _build_flash_args_from_spec(
            self._part_combo.currentText(),
            self._slot_combo.currentText(),
            self._img_path.text(),
            self._chk_verity.isChecked(),
            self._chk_verif.isChecked(),
        )

    def _update_preview(self) -> None:
        args, _ = self._build_flash_args()
        self._preview.setText(format_cmd("fastboot", args))

    def _flash_partition(self) -> None:
        part = self._part_combo.currentText().strip()
        img = self._img_path.text().strip()
        if not part or not img or not Path(img).is_file():
            QMessageBox.information(self, "Missing Input", "Select a partition and a valid image file.")
            return

        args, target_part = self._build_flash_args()
        base = _strip_slot_suffix(part).lower()

        if base in CRITICAL_PARTITIONS or target_part.lower() in CRITICAL_PARTITIONS:
            self._confirm_and_run(
                args,
                f"Flashing '{target_part}' can HARD-BRICK the device if mismatched. Confirm you have a verified stock dump and BROM/EDL recovery path.",
            )
            return

        if base in LOGICAL_PARTITIONS:
            reply = QMessageBox.question(
                self,
                "Logical Partition Reminder",
                f"'{target_part}' is a dynamic/logical partition.\n\nConfirm the device is in fastbootd (Check fastbootd -> is-userspace: yes) before flashing:\n\n{format_cmd('fastboot', args)}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self._run_fb(args)

    def _temp_boot(self) -> None:
        img = self._img_path.text().strip()
        if not img or not Path(img).is_file():
            QMessageBox.information(self, "Missing Image", "Select a boot or recovery .img file first.")
            return
        self._run_fb(["boot", img])

    def _make_batch_entry(
        self,
        partition: str,
        slot_mode: str,
        image_path: str,
        disable_verity: bool,
        disable_verification: bool,
    ) -> dict[str, object]:
        args, target_part = _build_flash_args_from_spec(
            partition,
            slot_mode,
            image_path,
            disable_verity,
            disable_verification,
        )
        return {
            "partition": partition.strip(),
            "slot_mode": slot_mode,
            "image_path": image_path.strip(),
            "disable_verity": bool(disable_verity),
            "disable_verification": bool(disable_verification),
            "target": target_part,
            "base": _strip_slot_suffix(partition.strip()).lower(),
            "img_name": Path(image_path.strip()).name if image_path.strip() else "<missing>",
            "args": args,
        }

    def _add_current_to_batch(self) -> None:
        part = self._part_combo.currentText().strip()
        img = self._img_path.text().strip()
        if not part or not img or not Path(img).is_file():
            QMessageBox.information(self, "Missing Input", "Select a valid partition and image file to queue.")
            return
        entry = self._make_batch_entry(
            part,
            self._slot_combo.currentText(),
            img,
            self._chk_verity.isChecked(),
            self._chk_verif.isChecked(),
        )
        self._batch_items.append(entry)
        self._refresh_batch_table()

    def _refresh_batch_table(self) -> None:
        self._batch_table.setRowCount(len(self._batch_items))
        for row, item in enumerate(self._batch_items):
            args = item["args"]
            assert isinstance(args, list)
            img_path = str(item.get("image_path", ""))
            exists = bool(img_path) and Path(img_path).is_file()

            status_item = QTableWidgetItem("READY" if exists else "MISSING")
            status_item.setForeground(QColor("#34D399" if exists else "#F87171"))

            target_item = QTableWidgetItem(str(item["target"]))
            img_label = str(item["img_name"]) if exists else f"[MISSING] {item['img_name']}"
            img_item = QTableWidgetItem(img_label)
            img_item.setToolTip(img_path)
            cmd_item = QTableWidgetItem(format_cmd("fastboot", args))
            cmd_item.setToolTip(img_path)

            cells = (status_item, target_item, img_item, cmd_item)
            for col, cell in enumerate(cells):
                if not exists:
                    cell.setBackground(QColor("#2A1219"))
                    if col > 0:
                        cell.setForeground(QColor("#FCA5A5"))
                self._batch_table.setItem(row, col, cell)

    def _missing_batch_paths(self) -> list[str]:
        missing: list[str] = []
        for item in self._batch_items:
            p = str(item.get("image_path", ""))
            if not p or not Path(p).is_file():
                missing.append(f"{item.get('target', '?')}: {p or '(empty)'}")
        return missing

    def _refresh_profile_list(self) -> None:
        current_file = self._profile_combo.currentData() if hasattr(self, "_profile_combo") else None
        self._profile_combo.blockSignals(True)
        self._profile_combo.clear()
        if PROFILES_DIR.is_dir():
            files = sorted(PROFILES_DIR.glob("*.json"), key=lambda p: p.name.lower())
            for f in files:
                label = f.stem
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    prof_name = str(data.get("name", "")).strip() or f.stem
                    dev = str(data.get("device", "")).strip()
                    label = f"{prof_name} ({dev})" if dev else prof_name
                except (OSError, ValueError):
                    pass
                self._profile_combo.addItem(label, str(f))
        if self._profile_combo.count() == 0:
            self._profile_combo.addItem("No saved profiles", "")
        elif current_file:
            idx = self._profile_combo.findData(current_file)
            if idx >= 0:
                self._profile_combo.setCurrentIndex(idx)
        self._profile_combo.blockSignals(False)

    def _save_profile(self) -> None:
        if not self._batch_items:
            QMessageBox.information(self, "Empty Queue", "Add at least one item to the Batch Flash Queue first.")
            return
        name = self._profile_name.text().strip()
        if not name:
            QMessageBox.information(self, "Missing Profile Name", "Enter a profile name before saving.")
            return

        PROFILES_DIR.mkdir(parents=True, exist_ok=True)
        stem = _sanitize_profile_filename(name)
        dest = PROFILES_DIR / f"{stem}.json"
        if dest.exists():
            reply = QMessageBox.question(
                self,
                "Overwrite Profile",
                f"Profile file '{dest.name}' already exists.\n\nOverwrite it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        payload = {
            "name": name,
            "device": self._profile_device.text().strip(),
            "reboot_after": self._chk_batch_reboot.isChecked(),
            "items": [
                {
                    "partition": item["partition"],
                    "slot_mode": item["slot_mode"],
                    "image_path": item["image_path"],
                    "disable_verity": bool(item["disable_verity"]),
                    "disable_verification": bool(item["disable_verification"]),
                }
                for item in self._batch_items
            ],
        }
        dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        self._refresh_profile_list()
        idx = self._profile_combo.findData(str(dest))
        if idx >= 0:
            self._profile_combo.setCurrentIndex(idx)
        self.profile_saved.emit(str(dest))

    def _load_profile(self, profile_path: Path | None = None) -> None:
        if profile_path is None:
            raw = str(self._profile_combo.currentData() or "").strip()
            if not raw:
                QMessageBox.information(self, "No Profile Selected", "Select a saved profile to load.")
                return
            profile_path = Path(raw)

        if not profile_path.is_file():
            QMessageBox.warning(self, "Profile Not Found", f"Profile file no longer exists:\n{profile_path}")
            self._refresh_profile_list()
            return

        try:
            data = json.loads(profile_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Invalid Profile", f"Failed to parse {profile_path.name}:\n\n{exc}")
            return

        items_raw = data.get("items")
        if not isinstance(items_raw, list):
            QMessageBox.critical(self, "Invalid Profile", "Profile JSON is missing a valid 'items' list.")
            return

        loaded: list[dict[str, object]] = []
        for entry in items_raw:
            if not isinstance(entry, dict):
                continue
            slot_mode = str(entry.get("slot_mode", SLOT_MODES[0]))
            if slot_mode not in SLOT_MODES:
                slot_mode = SLOT_MODES[0]
            loaded.append(
                self._make_batch_entry(
                    str(entry.get("partition", "")),
                    slot_mode,
                    str(entry.get("image_path", "")),
                    bool(entry.get("disable_verity", False)),
                    bool(entry.get("disable_verification", False)),
                )
            )

        self._batch_items = loaded
        self._profile_name.setText(str(data.get("name", profile_path.stem)))
        self._profile_device.setText(str(data.get("device", "")))
        self._chk_batch_reboot.setChecked(bool(data.get("reboot_after", False)))
        self._refresh_batch_table()

        missing = self._missing_batch_paths()
        if missing:
            QMessageBox.warning(
                self,
                "Missing Profile Image(s)",
                "Profile loaded, but the following image file(s) are missing on disk and flagged in red.\n"
                "Execution is blocked until those rows are removed or replaced:\n\n" + "\n".join(missing),
            )

    def _delete_profile(self) -> None:
        raw = str(self._profile_combo.currentData() or "").strip()
        if not raw:
            QMessageBox.information(self, "No Profile Selected", "Select a saved profile to delete.")
            return
        path = Path(raw)
        if not path.is_file():
            self._refresh_profile_list()
            return

        reply = QMessageBox.warning(
            self,
            "Delete Flash Profile",
            f"Permanently delete saved profile '{path.name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            path.unlink(missing_ok=True)
            self._refresh_profile_list()

    def _move_batch(self, delta: int) -> None:
        row = self._batch_table.currentRow()
        new_row = row + delta
        if row < 0 or not (0 <= new_row < len(self._batch_items)):
            return
        self._batch_items[row], self._batch_items[new_row] = self._batch_items[new_row], self._batch_items[row]
        self._refresh_batch_table()
        self._batch_table.selectRow(new_row)

    def _remove_batch_row(self) -> None:
        row = self._batch_table.currentRow()
        if 0 <= row < len(self._batch_items):
            self._batch_items.pop(row)
            self._refresh_batch_table()

    def _clear_batch(self) -> None:
        self._batch_items.clear()
        self._refresh_batch_table()

    def _run_batch(self) -> None:
        if not self._batch_items:
            QMessageBox.information(self, "Empty Queue", "Add partitions from the Flash / Boot tab first.")
            return

        missing = self._missing_batch_paths()
        if missing:
            self._refresh_batch_table()
            QMessageBox.critical(
                self,
                "Missing Image Files",
                "Cannot run batch queue because one or more image files do not exist on disk:\n\n"
                + "\n".join(missing),
            )
            return

        cmds: list[list[str]] = []
        has_critical = False
        for item in self._batch_items:
            args = item["args"]
            assert isinstance(args, list)
            cmds.append(list(args))
            if str(item["base"]) in CRITICAL_PARTITIONS:
                has_critical = True

        if self._chk_batch_reboot.isChecked():
            cmds.append(["reboot"])

        preview_lines = "\n".join(f"{i + 1}. {format_cmd('fastboot', c)}" for i, c in enumerate(cmds))
        warn = "CRITICAL PARTITION IN QUEUE — verify stock dump before proceeding!\n\n" if has_critical else ""
        reply = QMessageBox.warning(
            self,
            "Confirm Batch Flash",
            f"{warn}Execute {len(cmds)} fastboot step(s) sequentially?\n(Halts immediately if any step fails.)\n\n{preview_lines}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_fb_queue(cmds)

    def _delete_logical(self) -> None:
        part = self._dyn_part.text().strip()
        if not part:
            return
        self._confirm_and_run(
            ["delete-logical-partition", part],
            f"Deletes dynamic logical partition '{part}' (requires fastbootd).",
        )

    def _create_logical(self) -> None:
        part = self._dyn_part.text().strip()
        size = self._dyn_size.text().strip()
        if not part or not size.isdigit():
            QMessageBox.information(self, "Invalid Input", "Enter a logical partition name and numeric byte size.")
            return
        self._run_fb(["create-logical-partition", part, size])

    def _resize_logical(self) -> None:
        part = self._dyn_part.text().strip()
        size = self._dyn_size.text().strip()
        if not part or not size.isdigit():
            QMessageBox.information(self, "Invalid Input", "Enter a logical partition name and numeric byte size.")
            return
        self._run_fb(["resize-logical-partition", part, size])

    def _erase_userdata_metadata(self) -> None:
        reply = QMessageBox.warning(
            self,
            "Confirm Userdata + Metadata Erase",
            "Erases BOTH /userdata and /metadata cleanly (full clean slate for ROM switching).\n\nCommands:\n1. fastboot erase userdata\n2. fastboot erase metadata",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_fb_queue([["erase", "userdata"], ["erase", "metadata"]])

    def _erase_selected(self) -> None:
        part = self._part_combo.currentText().strip()
        if not part:
            return
        self._confirm_and_run(
            ["erase", part],
            f"Permanently erases partition '{part}'. Make sure you have a stock backup of '{part}' before continuing.",
        )

    def _confirm_and_run(self, args: list[str], warning: str) -> None:
        reply = QMessageBox.warning(
            self,
            "Confirm Destructive Fastboot Command",
            f"{warning}\n\nCommand:\n{format_cmd('fastboot', args)}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_fb(args)
