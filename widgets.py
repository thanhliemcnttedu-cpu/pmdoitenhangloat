"""Ô số có nút + và − tự vẽ, không phụ thuộc cách Qt vẽ nút gốc trên từng máy."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractSpinBox, QDoubleSpinBox, QSpinBox, QToolButton

_BTN_STYLE = """
QToolButton { background: transparent; border: none; border-radius: 5px;
              color: palette(text); font-weight: 700; font-size: 12px; padding: 0px; }
QToolButton:hover { background: rgba(127,127,127,0.18); }
QToolButton:pressed { background: rgba(127,127,127,0.32); }
"""


class _StepMixin:
    BTN_W = 22

    def _init_steps(self) -> None:
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self._btn_up = QToolButton(self)
        self._btn_down = QToolButton(self)
        for btn, text in ((self._btn_up, "+"), (self._btn_down, "−")):
            btn.setText(text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAutoRepeat(True)
            btn.setAutoRepeatInterval(90)
            btn.setStyleSheet(_BTN_STYLE)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_up.clicked.connect(self.stepUp)
        self._btn_down.clicked.connect(self.stepDown)
        self._place_steps()

    def _place_steps(self) -> None:
        h = self.height()
        x = self.width() - self.BTN_W - 3
        half = (h - 6) // 2
        self._btn_up.setGeometry(x, 3, self.BTN_W, half)
        self._btn_down.setGeometry(x, 3 + half, self.BTN_W, h - 6 - half)
        # Ô nhập giữ nguyên vùng bên trái, chừa chỗ cho hai nút bên phải.
        edit = self.lineEdit()
        if edit is not None:
            edit.setGeometry(4, 2, max(10, self.width() - self.BTN_W - 10), max(10, h - 4))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_steps()


class IntBox(_StepMixin, QSpinBox):
    """QSpinBox có nút + / − rõ ràng."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._init_steps()


class FloatBox(_StepMixin, QDoubleSpinBox):
    """QDoubleSpinBox có nút + / − rõ ràng."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._init_steps()
