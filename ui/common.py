from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import QDir, QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.binaries import RESOURCE_DIR

QDir.addSearchPath("yau-assets", str(RESOURCE_DIR / "assets"))

DARK_QSS = """
QMainWindow, QWidget#CentralRoot, QWidget#PageBody, QDialog, QMessageBox {
    background-color: #060913;
    color: #E2E8F0;
    font-family: "SF Pro Display", "Segoe UI Variable", "Segoe UI", sans-serif;
    font-size: 13px;
}
QWidget#CentralRoot {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #060913, stop:1 #0D1528);
}
QWidget#PageBody {
    background-color: transparent;
}
QLabel, QCheckBox, QRadioButton {
    background-color: transparent;
    color: #CBD5E1;
}
QLabel#MutedLabel {
    color: #64748B;
    font-size: 12px;
}
QLabel#WarnBanner {
    background-color: #24190E;
    color: #FCD34D;
    border: 1px solid #78350F;
    border-radius: 7px;
    padding: 8px 10px;
    font-size: 12px;
}
QFrame#TopBar {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0B1120, stop:1 #0D1528);
    border-bottom: 1px solid #1E293B;
}
QFrame#SidebarWrap {
    background-color: #0B1120;
    border-right: 1px solid #1E293B;
}
QPushButton#NavBtn {
    background-color: transparent;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 7px;
    padding: 0px 14px;
    text-align: left;
    color: #94A3B8;
    font-weight: 600;
    font-size: 13px;
}
QPushButton#NavBtn:hover {
    background-color: #131C2D;
    color: #F1F5F9;
}
QPushButton#NavBtn:checked {
    background-color: #172B52;
    color: #BFDBFE;
    border-left: 3px solid #3B82F6;
}
QPushButton#BinStatusBtn {
    background-color: #101725;
    border: 1px solid #1E293B;
    border-radius: 7px;
    padding: 8px 10px;
    text-align: left;
    font-size: 11px;
    font-weight: 700;
}
QPushButton#BinStatusBtn:hover {
    border-color: #38BDF8;
    background-color: #152034;
}
QFrame#Card {
    background-color: #0F172A;
    border: 1px solid #1E293B;
    border-radius: 12px;
}
QFrame#DangerCard {
    background-color: #160E15;
    border: 1px solid #59202B;
    border-radius: 10px;
}
QLabel#CardTitle {
    color: #BFDBFE;
    font-size: 13px;
    font-weight: 700;
}
QLabel#DangerCardTitle {
    color: #F87171;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.7px;
}
QFrame#Divider {
    background-color: #1B2436;
    max-height: 1px;
    min-height: 1px;
}
QFrame#DangerDivider {
    background-color: #4A1C26;
    max-height: 1px;
    min-height: 1px;
}
QTabWidget::pane {
    border: none;
    background-color: transparent;
    margin-top: 6px;
}
QTabBar::tab {
    background-color: #0F1522;
    color: #94A3B8;
    border: 1px solid #1C273A;
    border-radius: 7px;
    padding: 7px 14px;
    margin-right: 6px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #13253D;
    color: #38BDF8;
    border-color: #0284C7;
}
QTabBar::tab:hover:!selected {
    background-color: #161F30;
    color: #E2E8F0;
}
QPushButton {
    background-color: #151F31;
    border: 1px solid #24334A;
    border-radius: 7px;
    padding: 7px 14px;
    color: #E2E8F0;
    font-weight: 600;
}
QPushButton:hover, QPushButton:focus {
    background-color: #1D2B42;
    border-color: #3B82F6;
}
QPushButton:pressed {
    background-color: #101826;
}
QPushButton:disabled {
    background-color: #0D121C;
    color: #475569;
    border-color: #182131;
}
QPushButton::menu-indicator {
    image: none;
    width: 0px;
}
QPushButton#PrimaryBtn:enabled {
    background-color: #2563EB;
    border-color: #3B82F6;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn:hover, QPushButton#PrimaryBtn:focus {
    background-color: #3B82F6;
    border-color: #93C5FD;
}
QPushButton#AccentBtn {
    background-color: #0E2738;
    border-color: #0EA5E9;
    color: #7DD3FC;
}
QPushButton#AccentBtn:hover {
    background-color: #13374F;
    color: #FFFFFF;
}
QPushButton#DangerBtn {
    background-color: #36141D;
    border-color: #7F1D1D;
    color: #FCA5A5;
}
QPushButton#DangerBtn:hover {
    background-color: #7F1D1D;
    color: #FFFFFF;
}
QMenu {
    background-color: #0E1524;
    border: 1px solid #253650;
    border-radius: 8px;
    padding: 6px;
    color: #E2E8F0;
}
QMenu::item {
    padding: 8px 18px;
    border-radius: 6px;
    font-weight: 600;
}
QMenu::item:selected {
    background-color: #142842;
    color: #38BDF8;
}
QMenu::separator {
    height: 1px;
    background-color: #1E293B;
    margin: 4px 8px;
}
QLineEdit, QComboBox, QSpinBox {
    background-color: #0A0E16;
    border: 1px solid #243146;
    border-radius: 7px;
    padding: 6px 10px;
    color: #F1F5F9;
    selection-background-color: #0284C7;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #38BDF8;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    color: #475569;
    background-color: #080B11;
    border-color: #172030;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #0E1420;
    border: 1px solid #25334A;
    selection-background-color: #14263E;
    selection-color: #38BDF8;
    color: #E2E8F0;
    outline: none;
}
QLineEdit#CmdPreview {
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
    color: #38BDF8;
    background-color: #070A10;
    border: 1px dashed #24344D;
    padding: 7px 10px;
}
QPlainTextEdit#Console {
    background-color: #06080D;
    border: 1px solid #1B2436;
    border-radius: 8px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
    padding: 8px;
}
QTextBrowser {
    background-color: #0F172A;
    color: #E2E8F0;
    border: 1px solid #1E293B;
    border-radius: 8px;
    padding: 12px;
}
QLabel#ToastBanner {
    background-color: #132341;
    border: 1px solid #3B82F6;
    border-radius: 10px;
    padding: 11px 14px;
    color: #EFF6FF;
    font-weight: 600;
}
QListWidget#PkgList {
    background-color: #080B11;
    border: 1px solid #1C273A;
    border-radius: 7px;
    padding: 4px;
    outline: none;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
}
QListWidget#PkgList::item {
    padding: 5px 8px;
    border-radius: 5px;
    color: #CBD5E1;
}
QListWidget#PkgList::item:selected {
    background-color: #142842;
    color: #38BDF8;
}
QRadioButton, QCheckBox {
    spacing: 8px;
}
QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border-radius: 8px;
}
QRadioButton::indicator:unchecked {
    border: 1px solid #475569;
    background-color: #0A0E16;
}
QRadioButton::indicator:unchecked:hover {
    border-color: #38BDF8;
}
QRadioButton::indicator:checked {
    width: 10px;
    height: 10px;
    border: 4px solid #2563EB;
    background-color: #E0F2FE;
    border-radius: 9px;
}
QRadioButton::indicator:disabled {
    border-color: #334155;
    background-color: #172030;
}
QRadioButton::indicator:checked:disabled {
    background-color: #94A3B8;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #334155;
    background-color: #0A0E16;
}
QCheckBox::indicator:hover {
    border-color: #38BDF8;
}
QCheckBox::indicator:checked {
    image: url(yau-assets:checkbox-check.png);
    background-color: #2563EB;
    border-color: #38BDF8;
}
QCheckBox::indicator:disabled {
    background-color: #0C1018;
    border-color: #1E293B;
}
QCheckBox::indicator:checked:disabled {
    background-color: #334155;
    border-color: #475569;
}
QCheckBox:disabled {
    color: #475569;
}
QLabel#WizardTitle {
    color: #F1F5F9;
    font-size: 24px;
    font-weight: 700;
}
QLabel#WizardStep, QLabel#WizardBadge {
    color: #94A3B8;
    background: #111827;
    border: 1px solid #25334A;
    border-radius: 10px;
    padding: 6px 9px;
    font-weight: 600;
}
QLabel#WizardStep[active="true"], QLabel#WizardBadge[next="true"] {
    color: #E0F2FE;
    background: #132A45;
    border-color: #38BDF8;
}
QRadioButton#ProfileOption {
    background: #0D1524;
    border: 1px solid #25334A;
    border-radius: 9px;
    padding: 12px;
}
QRadioButton#ProfileOption:hover, QRadioButton#ProfileOption:focus {
    border-color: #38BDF8;
}
QRadioButton#ProfileOption:checked {
    background: #132341;
    border-color: #3B82F6;
}
QProgressBar {
    background-color: #0A0E16;
    border: 1px solid #1E293B;
    border-radius: 6px;
    text-align: center;
    color: #E2E8F0;
    height: 18px;
    font-size: 11px;
    font-weight: 700;
}
QProgressBar::chunk {
    background-color: #0284C7;
    border-radius: 5px;
}
QTableWidget {
    background-color: #0A0E16;
    alternate-background-color: #0D121D;
    border: 1px solid #1D283A;
    border-radius: 7px;
    gridline-color: #182132;
    color: #E2E8F0;
    selection-background-color: #162942;
}
QHeaderView::section {
    background-color: #111827;
    color: #94A3B8;
    border: none;
    border-bottom: 1px solid #1E293B;
    border-right: 1px solid #182132;
    padding: 6px 8px;
    font-weight: 700;
    font-size: 12px;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QScrollBar:vertical {
    background: #080B11;
    width: 8px;
    margin: 0px;
}
QScrollBar::handle:vertical {
    background: #233046;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #38BDF8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0px;
}
QScrollBar:horizontal {
    background: #080B11;
    height: 8px;
    margin: 0px;
}
QScrollBar::handle:horizontal {
    background: #233046;
    border-radius: 4px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: #38BDF8;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0px;
}
QSplitter::handle {
    background-color: #161F30;
    height: 3px;
}
QSplitter::handle:hover {
    background-color: #38BDF8;
}
"""


class Card(QFrame):
    """Elevated modern panel."""

    def __init__(self, title: str, danger: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DangerCard" if danger else "Card")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(9)

        lbl = QLabel(title.upper() if danger else title)
        lbl.setObjectName("DangerCardTitle" if danger else "CardTitle")
        outer.addWidget(lbl)

        div = QFrame()
        div.setObjectName("DangerDivider" if danger else "Divider")
        outer.addWidget(div)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 2, 0, 0)
        self.body.setSpacing(8)
        outer.addLayout(self.body)


class ToastBanner(QLabel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ToastBanner")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)
        parent.installEventFilter(self)
        self.hide()

    def show_message(self, text: str) -> None:
        self.setText(text)
        self._position()
        self.raise_()
        self.show()
        self._timer.start(4200)

    def _position(self) -> None:
        parent = self.parentWidget()
        width = min(380, max(1, parent.width() - 32), self.sizeHint().width())
        self.resize(width, self.heightForWidth(width))
        self.move(parent.width() - self.width() - 16, parent.height() - self.height() - 16)

    def eventFilter(self, watched, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize and self.isVisible():
            self._position()
        return super().eventFilter(watched, event)


class DropOverlay(QWidget):
    """Telegram/Messenger-style whole-window drag-and-drop overlay."""

    files_dropped = Signal(list)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.hide()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("background-color: rgba(8, 11, 17, 215);")

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        box = QFrame()
        box.setFixedSize(460, 200)
        box.setStyleSheet(
            "QFrame { background-color: #0F1828; border: 2px dashed #38BDF8; border-radius: 16px; }"
        )
        bl = QVBoxLayout(box)
        bl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bl.setSpacing(8)

        self._badge = QLabel("DROP FILE ANYWHERE")
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._badge.setStyleSheet(
            "background-color: #132A45; color: #38BDF8; border: 1px solid #0284C7; "
            "border-radius: 6px; padding: 4px 12px; font-size: 11px; font-weight: 800; letter-spacing: 1px;"
        )

        self._title = QLabel("Release to Load")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setStyleSheet("color: #F8FAFC; font-size: 18px; font-weight: 700; border: none;")

        self._detail = QLabel("")
        self._detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._detail.setWordWrap(True)
        self._detail.setStyleSheet("color: #94A3B8; font-size: 13px; border: none;")

        bl.addWidget(self._badge, alignment=Qt.AlignmentFlag.AlignCenter)
        bl.addWidget(self._title)
        bl.addWidget(self._detail)
        outer.addWidget(box)

    def show_for_files(self, files: list[str], context_hint: str = "") -> None:
        paths = [Path(f) for f in files]
        exts = {p.suffix.lower() for p in paths}

        if paths[0].name.lower() == "payload.bin":
            self._badge.setText("OTA PAYLOAD")
            self._title.setText("Load into Payload Dumper")
            self._detail.setText(paths[0].name)
        elif exts == {".gz"}:
            self._badge.setText("GSI / DSU IMAGE")
            self._title.setText("Load into DSU / GSI Launcher")
            self._detail.setText(paths[0].name)
        elif exts == {".apk"}:
            if len(paths) > 1:
                self._badge.setText("SPLIT APKS DETECTED")
                self._title.setText(f"Install {len(paths)} Split APKs")
                self._detail.setText(", ".join(p.name for p in paths[:3]))
            else:
                self._badge.setText("APK PACKAGE")
                self._title.setText("Load into APK Installer")
                self._detail.setText(paths[0].name)
        elif exts <= {".img", ".bin"}:
            if context_hint == "rom_boot":
                self._badge.setText("BOOT / RECOVERY IMAGE")
                self._title.setText("Inspect in ROM Tools")
            elif context_hint == "rom_dsu":
                self._badge.setText("GSI / DSU IMAGE")
                self._title.setText("Load into DSU / GSI Launcher")
            else:
                self._badge.setText("PARTITION IMAGE")
                self._title.setText("Load into Fastboot Flasher")
            self._detail.setText(paths[0].name)
        elif exts == {".zip"}:
            if context_hint == "rom_payload":
                self._badge.setText("OTA ARCHIVE")
                self._title.setText("Load into Payload Dumper")
            else:
                self._badge.setText("ZIP ARCHIVE")
                self._title.setText("ADB Sideload or Payload Dumper")
            self._detail.setText(paths[0].name)
        else:
            self._badge.setText("ADB FILE PUSH")
            self._title.setText("Stage for Push to /sdcard/Download/")
            self._detail.setText(paths[0].name)

        self.resize(self.parentWidget().size())
        self.raise_()
        self.show()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragLeaveEvent(self, _event: QDragLeaveEvent) -> None:
        self.hide()

    def dropEvent(self, event: QDropEvent) -> None:
        self.hide()
        if event.mimeData().hasUrls():
            files = [u.toLocalFile() for u in event.mimeData().urls() if Path(u.toLocalFile()).is_file()]
            if files:
                event.acceptProposedAction()
                self.files_dropped.emit(files)


def make_file_picker(
    parent: QWidget,
    placeholder: str,
    dialog_filter: str,
) -> tuple[QHBoxLayout, QLineEdit]:
    row = QHBoxLayout()
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    edit.setAcceptDrops(False)
    btn = QPushButton("Browse")

    def browse() -> None:
        path, _ = QFileDialog.getOpenFileName(parent, "Select File", "", dialog_filter)
        if path:
            edit.setText(path)

    btn.clicked.connect(browse)
    row.addWidget(edit, 1)
    row.addWidget(btn)
    return row, edit


def make_folder_picker(parent: QWidget, default_dir: Path) -> tuple[QHBoxLayout, QLineEdit]:
    row = QHBoxLayout()
    edit = QLineEdit(str(default_dir))
    edit.setAcceptDrops(False)
    btn = QPushButton("Folder")

    def browse() -> None:
        folder = QFileDialog.getExistingDirectory(parent, "Select Folder", edit.text())
        if folder:
            edit.setText(folder)

    btn.clicked.connect(browse)
    row.addWidget(edit, 1)
    row.addWidget(btn)
    return row, edit


def make_scroll_page(content: QWidget) -> QWidget:
    content.setObjectName("PageBody")
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    return scroll
