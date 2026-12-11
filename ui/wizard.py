from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget


def wizard_label(text: str = "", *, role: str = "", selectable: bool = False) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    if role:
        label.setObjectName(role)
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def wizard_button(text: str, action, *, primary: bool = False) -> QPushButton:
    button = QPushButton(text)
    if primary:
        button.setObjectName("PrimaryBtn")
    button.clicked.connect(action)
    return button


class StepDialog(QDialog):
    def __init__(self, title: str, steps: tuple[str, ...], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{title} — Yuri's Android Utility")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(15)
        layout.addWidget(wizard_label(title, role="WizardTitle"))
        step_row = QHBoxLayout()
        step_row.setSpacing(6)
        self._pills = []
        for step in steps:
            pill = wizard_label(step, role="WizardStep")
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            step_row.addWidget(pill, 1)
            self._pills.append(pill)
        if steps:
            layout.addLayout(step_row)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

    def page(self, title: str) -> QVBoxLayout:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(wizard_label(title, role="WizardTitle"))
        self.stack.addWidget(widget)
        return layout

    def show_step(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for position, pill in enumerate(self._pills):
            pill.setProperty("active", position == index)
            pill.style().unpolish(pill)
            pill.style().polish(pill)
