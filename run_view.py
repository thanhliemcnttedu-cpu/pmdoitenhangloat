"""Khung theo dõi quá trình xử lý ảnh và bảng kết quả (dùng ở trang Chỉnh màu ảnh)."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QProgressBar, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import export_size
from adjust import STAGES

SLOTS = 4                       # số ảnh tối đa xử lý cùng lúc (xem workers._worker_count)


def _label(text: str = "", role: str = "muted", wrap: bool = True) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", role)
    lbl.setWordWrap(wrap)
    return lbl


def _duration(seconds: float) -> str:
    s = max(0, round(seconds))
    return f"{s // 60} phút {s % 60:02d} giây" if s >= 60 else f"{s} giây"


class RunView(QWidget):
    """Phần trăm tổng, ảnh nào đang ở bước nào, rồi kết quả từng ảnh và tổng kết."""

    open_file = Signal(str)

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        head = QHBoxLayout()
        self.percent = _label("0%", "title", False)
        head.addWidget(self.percent)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.heading = _label("", "section")
        self.timing = _label("")
        texts.addWidget(self.heading)
        texts.addWidget(self.timing)
        head.addLayout(texts, 1)
        v.addLayout(head)
        self.overall = QProgressBar()
        self.overall.setTextVisible(False)
        self.overall.setFixedHeight(14)
        v.addWidget(self.overall)

        self.active_box = QFrame()
        grid = QGridLayout(self.active_box)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        self.slots = []
        for r in range(SLOTS):
            name, what = _label("", "section", False), _label("")
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedSize(90, 8)
            bar.setRange(0, len(STAGES))
            grid.addWidget(name, r, 0)
            grid.addWidget(bar, r, 1)
            grid.addWidget(what, r, 2)
            self.slots.append((name, bar, what))
        grid.setColumnStretch(2, 1)
        v.addWidget(self.active_box)

        self.summary = _label("", "badge")
        v.addWidget(self.summary)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Ảnh", "Máy đã chỉnh gì", "Sáng · Nét", "Ảnh ra"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._open_row)
        v.addWidget(self.table, 1)
        self.hint = _label("Bấm đúp vào một dòng để mở ảnh đã chỉnh.")
        v.addWidget(self.hint)
        self.reset(0, "", "")

    def reset(self, total: int, title: str, out_dir: str):
        self.total, self.title, self.out_dir = total, title, out_dir
        self.done = 0
        self.running: dict[str, int] = {}       # ảnh đang làm -> chỉ số bước
        self.results: list[dict] = []
        self.started = time.monotonic()
        self.table.setRowCount(0)
        self.summary.setText(f"Ảnh đã chỉnh được lưu vào: {out_dir}" if out_dir else "")
        self.active_box.setVisible(True)
        self.timing.setText("đang bắt đầu…")
        self._update()

    # ------------------------------------------------------------------ cập nhật
    def set_stage(self, path: str, stage: int):
        self.running[path] = stage
        self._update()

    def add_result(self, path: str, ok: bool, info: dict):
        self.running.pop(path, None)
        self.done += 1
        self.results.append({"ok": ok, **info})
        row = self.table.rowCount()
        self.table.insertRow(row)
        if ok:
            size = info.get("bytes", 0) / 1048576
            a, b = info.get("sharp_in"), info.get("sharp_out")
            sharp = f"\nnét {a:.1f} → {b:.1f}" if a and b else ""
            cells = [os.path.basename(path), info["ops"], f"sáng {info['before']:.0f} → {info['after']:.0f}{sharp}",
                     f"{info['verdict']}\n{info['width']}×{info['height']}\n{size:.1f} MB"]
        else:
            cells = [os.path.basename(path), "Không xử lý được", "—", info.get("error", "Lỗi")]
        good = ok and info.get("verdict") == "Đạt"
        for col, text in enumerate(cells):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            item.setData(Qt.ItemDataRole.UserRole, info.get("out", ""))
            if col == 3:
                item.setForeground(QColor("#15803D" if good else "#B45309" if ok else "#DC2626"))
            self.table.setItem(row, col, item)
        self.table.resizeRowToContents(row)
        self.table.scrollToBottom()
        self._update()

    def _update(self):
        steps = len(STAGES)
        part = self.done * steps + sum(self.running.values())
        pct = int(part * 100 / (self.total * steps)) if self.total else 0
        self.overall.setRange(0, max(1, self.total * steps))
        self.overall.setValue(part)
        self.percent.setText(f"{pct}%")
        self.heading.setText(f"{self.title} · đã xong {self.done}/{self.total} ảnh" if self.total else "")
        if self.done and self.done < self.total:
            used = time.monotonic() - self.started
            self.timing.setText(f"đã chạy {_duration(used)} · còn khoảng "
                                f"{_duration(used / self.done * (self.total - self.done))}")
        shown = list(self.running.items())[:SLOTS]
        for i, (name, bar, what) in enumerate(self.slots):
            visible = i < len(shown)
            for w in (name, bar, what):
                w.setVisible(visible)
            if visible:
                path, stage = shown[i]
                name.setText(os.path.basename(path))
                bar.setValue(stage + 1)
                what.setText(f"bước {stage + 1}/{steps}: {STAGES[stage]}")

    def finish(self, message: str):
        """Tổng kết khi chạy xong (hoặc bị dừng)."""
        self.running.clear()
        self.active_box.setVisible(False)
        self._update()
        self.heading.setText(message)
        used = time.monotonic() - self.started
        ok = [r for r in self.results if r["ok"]]
        good = sum(1 for r in ok if r["verdict"] == "Đạt")
        self.timing.setText(f"thời gian {_duration(used)} · {good} ảnh đạt · {len(ok) - good} ảnh nên xem lại · "
                            f"{len(self.results) - len(ok)} ảnh lỗi")
        lines = [f"Ảnh đã chỉnh nằm trong thư mục: {self.out_dir}"]
        if len(ok) > 1:
            before, after = [r["before"] for r in ok], [r["after"] for r in ok]
            lines.append(f"Độ sáng giữa các ảnh: trước {min(before):.0f}–{max(before):.0f}, "
                         f"sau {min(after):.0f}–{max(after):.0f} (càng sát nhau càng đều).")
        key = next((r.get("size") for r in ok if r.get("size")), export_size.DEFAULT)
        lines.append(f"Độ phân giải xuất: {export_size.label(key)}, JPEG chất lượng 100. Ảnh gốc không bị thay đổi.")
        self.summary.setText("\n".join(lines))

    def _open_row(self, row: int, _col: int):
        path = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if path:
            self.open_file.emit(path)
