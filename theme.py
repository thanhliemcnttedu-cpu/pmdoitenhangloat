"""Bảng màu và kiểu giao diện hiện đại (Light / Dark), tối ưu cho Be Vietnam Pro."""

from __future__ import annotations

import os
from string import Template

LIGHT = {
    "bg": "#F4F6FB",
    "card": "#FFFFFF",
    "card_hover": "#F8FAFF",
    "sidebar_bg": "#FFFFFF",
    "border": "#E3E8F2",
    "border_strong": "#CBD5E1",
    "text": "#1E293B",
    "title": "#0F172A",
    "muted": "#64748B",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_soft": "#EFF6FF",
    "input": "#FFFFFF",
    "hover": "#F1F5F9",
    "row_alt": "#F8FAFC",
    "header": "#F8FAFC",
    "seg_bg": "#E6ECF5",
    "btn_bg": "#F8FAFC",
    "btn_hover": "#EFF4FB",
    "toast": "rgba(15, 23, 42, 0.94)",
    "scroll": "rgba(100, 116, 139, 0.30)",
    "scroll_hover": "rgba(100, 116, 139, 0.55)",
}

DARK = {
    "bg": "#12151C",
    "card": "#1B1F29",
    "card_hover": "#222836",
    "sidebar_bg": "#171B24",
    "border": "#2B3140",
    "border_strong": "#3C4457",
    "text": "#E2E8F0",
    "title": "#F8FAFC",
    "muted": "#94A3B8",
    "accent": "#3B82F6",
    "accent_hover": "#60A5FA",
    "accent_soft": "#1D3457",
    "input": "#141821",
    "hover": "#252B39",
    "row_alt": "#1F2430",
    "header": "#222734",
    "seg_bg": "#0E1117",
    "btn_bg": "#232937",
    "btn_hover": "#2B3242",
    "toast": "rgba(248, 250, 252, 0.95)",
    "scroll": "rgba(148, 163, 184, 0.28)",
    "scroll_hover": "rgba(148, 163, 184, 0.52)",
}

_TEMPLATE = Template("""
* {
    font-family: "Be Vietnam Pro", "Segoe UI", sans-serif;
}
QMainWindow, QWidget#root, QScrollArea, QScrollArea > QWidget > QWidget {
    background: $bg;
    color: $text;
}
QFrame#card, QGroupBox {
    background: $card;
    border: 1px solid $border;
    border-radius: 14px;
}
QFrame#heroCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 $card, stop:1 $accent_soft);
    border: 1px solid $border;
    border-radius: 16px;
}
QFrame#homeCard {
    background: $card;
    border: 1px solid $border;
    border-radius: 16px;
}
QFrame#homeCard:hover {
    background: $card_hover;
    border: 1px solid $accent;
}
QFrame#sidebarShell {
    background: $sidebar_bg;
    border: 1px solid $border;
    border-radius: 16px;
}
QGroupBox {
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
    color: $title;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 6px;
    color: $accent;
}

QLabel {
    color: $text;
    font-size: 13px;
}
QLabel[role="muted"] {
    color: $muted;
    font-size: 12.5px;
}
QLabel[role="title"] {
    font-size: 24px;
    font-weight: 700;
    color: $title;
}
QLabel[role="heroTitle"] {
    font-size: 26px;
    font-weight: 700;
    color: $title;
}
QLabel[role="section"] {
    font-size: 14px;
    font-weight: 700;
    color: $title;
}
QLabel[role="scope"] {
    color: $accent;
    font-size: 12px;
    font-weight: 700;
}
QLabel[role="badge"] {
    background: $accent_soft;
    color: $accent;
    border-radius: 8px;
    padding: 3px 9px;
    font-size: 11.5px;
    font-weight: 600;
}
QLabel[role="step"], QLabel[role="stepDone"], QLabel[role="stepActive"] {
    background: $seg_bg;
    color: $muted;
    border-radius: 13px;
    padding: 5px 13px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[role="stepDone"] {
    background: $accent_soft;
    color: $accent;
}
QLabel[role="stepActive"] {
    background: $accent;
    color: #FFFFFF;
}
QLabel#brandTitle {
    font-size: 14.5px;
    font-weight: 700;
    color: $title;
}
QLabel#brandSub {
    font-size: 11.5px;
    color: $muted;
}
QLabel#statusBar {
    background: $input;
    border: 1px solid $border;
    border-radius: 10px;
    padding: 9px 13px;
    color: $muted;
    font-size: 12.5px;
    font-weight: 500;
}

QLineEdit, QComboBox, QPlainTextEdit {
    background: $input;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 9px;
    padding: 6px 10px;
    min-height: 22px;
    font-size: 13px;
    selection-background-color: $accent;
    selection-color: #FFFFFF;
}
QSpinBox, QDoubleSpinBox {
    background: $input;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 9px;
    padding: 4px 4px 4px 10px;
    min-height: 28px;
    font-size: 13px;
    selection-background-color: $accent;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1.5px solid $accent;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background: $card;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: $accent_soft;
    selection-color: $title;
    outline: none;
}

QPushButton {
    background: $btn_bg;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 10px;
    padding: 7px 14px;
    font-size: 12.5px;
    font-weight: 600;
    min-height: 18px;
}
QPushButton:hover {
    background: $btn_hover;
    border-color: $accent;
}
QPushButton:pressed {
    background: $accent_soft;
    padding-top: 8px;
    padding-bottom: 6px;
}
QPushButton:focus {
    outline: none;
    border: 1.5px solid $accent;
}
QPushButton:disabled {
    color: $muted;
    background: $bg;
    border-color: $border;
}
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3B82F6, stop:1 #2563EB);
    color: #FFFFFF;
    border: 1px solid #1D4ED8;
    border-radius: 11px;
    padding: 9px 24px;
    font-size: 13.5px;
    font-weight: 700;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #60A5FA, stop:1 #2563EB);
    border-color: #2563EB;
}
QPushButton#primary:pressed {
    background: #1D4ED8;
    padding-top: 10px;
    padding-bottom: 8px;
}
QPushButton#primary:disabled {
    background: $seg_bg;
    border-color: $border;
    color: $muted;
}
QPushButton#danger {
    color: #DC2626;
    border-color: rgba(220, 38, 38, 0.35);
}
QPushButton#danger:hover {
    background: rgba(220, 38, 38, 0.08);
    border-color: #DC2626;
}

QPushButton#seg {
    background: $seg_bg;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 6px 13px;
    color: $muted;
    font-size: 12.5px;
    font-weight: 600;
}
QPushButton#seg:checked {
    background: $card;
    color: $accent;
    border: 1px solid $border_strong;
}
QPushButton#seg:hover:!checked {
    color: $text;
}

QCheckBox, QRadioButton {
    color: $text;
    spacing: 8px;
    font-size: 13px;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1.5px solid $border_strong;
    background: $input;
}
QCheckBox::indicator:hover {
    border-color: $accent;
}
QCheckBox::indicator:checked {
    background: $accent;
    border-color: $accent;
    $check_image
}
QRadioButton::indicator {
    width: 17px;
    height: 17px;
    border-radius: 8px;
    border: 1px solid $border_strong;
    background: $input;
}
QRadioButton::indicator:checked {
    width: 9px;
    height: 9px;
    border: 5px solid $accent;
    background: $input;
}

QListWidget#sidebar {
    background: transparent;
    border: none;
    padding: 4px;
    outline: none;
}
QListWidget#sidebar::item {
    padding: 10px 12px;
    border-radius: 10px;
    color: $text;
    margin: 2px 0;
    font-size: 13px;
    font-weight: 500;
}
QListWidget#sidebar::item:hover {
    background: $hover;
}
QListWidget#sidebar::item:selected {
    background: $accent_soft;
    color: $accent;
    font-weight: 700;
}

QListWidget {
    background: $input;
    color: $text;
    border: 1px solid $border;
    border-radius: 10px;
    padding: 4px;
    outline: none;
    font-size: 12.5px;
}
QListWidget::item {
    padding: 6px 8px;
    border-radius: 6px;
}
QListWidget::item:selected {
    background: $accent_soft;
    color: $title;
    font-weight: 600;
}

QListWidget#thumbs::item {
    padding: 4px 2px;
    border: 2px solid transparent;
    border-radius: 9px;
}
QListWidget#thumbs::item:selected {
    border: 2px solid $accent;
}
QListWidget#thumbs {
    font-size: 11.5px;
}

QTableWidget, QTableView {
    background: $card;
    color: $text;
    border: 1px solid $border;
    border-radius: 12px;
    gridline-color: $border;
    alternate-background-color: $row_alt;
    selection-background-color: $accent_soft;
    selection-color: $title;
    font-size: 13px;
    outline: none;
}
QTableWidget::item, QTableView::item {
    padding: 5px 8px;
}
QHeaderView::section {
    background: $header;
    border: none;
    border-bottom: 1px solid $border;
    padding: 9px 10px;
    font-size: 12px;
    font-weight: 700;
    color: $muted;
}

QSlider::groove:horizontal {
    height: 6px;
    background: $seg_bg;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: $accent;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: $card;
    border: 2px solid $accent;
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 9px;
}

QProgressBar {
    background: $seg_bg;
    border: none;
    border-radius: 5px;
    height: 10px;
    text-align: center;
    color: $muted;
    font-size: 11px;
}
QProgressBar::chunk {
    background: $accent;
    border-radius: 5px;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 4px 1px 4px 1px;
}
QScrollBar::handle:vertical {
    background: $scroll;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: $scroll_hover;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 1px 4px 1px 4px;
}
QScrollBar::handle:horizontal {
    background: $scroll;
    border-radius: 4px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: $scroll_hover;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0px;
}

QLabel#toast {
    background: $toast;
    color: $bg;
    border-radius: 12px;
    padding: 10px 18px;
    font-size: 13px;
    font-weight: 600;
}
QMessageBox, QDialog {
    background: $card;
}
QMessageBox QLabel, QDialog QLabel {
    color: $text;
}
QToolTip {
    background: $card;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 8px;
    padding: 6px 8px;
    font-size: 12px;
}
""")


def _check_icon_rule() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    # Ưu tiên PNG: plugin SVG của Qt không phải máy nào cũng nạp được, khi đó ô chọn mất dấu tích.
    for name in ("check.png", "check.svg"):
        icon = os.path.join(here, "assets", name)
        if os.path.isfile(icon):
            return f'image: url("{icon.replace(os.sep, "/")}");'
    return ""


def build_style(dark: bool) -> str:
    palette = dict(DARK if dark else LIGHT)
    palette["check_image"] = _check_icon_rule()
    return _TEMPLATE.substitute(palette)
