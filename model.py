"""Mô hình dữ liệu cho bảng xem trước: model ảo, lọc, và hiển thị khác biệt ký tự."""

from __future__ import annotations

import difflib
import html

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QTextDocument
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

ROLE_HTML = Qt.ItemDataRole.UserRole + 1
COLS = ["", "STT", "Tên gốc", "Tên mới", "Trạng thái"]

STATUS_LABEL = {
    "ok": "Sẵn sàng",
    "renamed_dup": "Trùng (đã đổi tên)",
    "unchanged": "Không đổi",
    "error": "Lỗi",
}
STATUS_COLOR = {
    "ok": "#1E8E3E",
    "renamed_dup": "#B26A00",
    "unchanged": "#7A8294",
    "error": "#C0392B",
}

# Bộ lọc hiển thị trên thanh công cụ.
FILTERS = [
    ("all", "Tất cả"),
    ("change", "Sẽ đổi"),
    ("dup", "Trùng"),
    ("same", "Không đổi"),
    ("error", "Lỗi"),
    ("disabled", "Bỏ chọn"),
]


def _esc(text: str) -> str:
    return html.escape(text).replace(" ", "&nbsp;")


def diff_html(old: str, new: str, is_new: bool) -> str:
    """Tô màu phần khác nhau: phần mới (xanh) hoặc phần bị xóa (đỏ gạch ngang)."""
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    parts: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if is_new:
            seg = new[j1:j2]
            if tag == "equal":
                parts.append(_esc(seg))
            elif tag in ("insert", "replace"):
                parts.append(f'<span style="background-color:#CDEFD8;color:#14532D;'
                             f'font-weight:600">{_esc(seg)}</span>')
        else:
            seg = old[i1:i2]
            if tag == "equal":
                parts.append(_esc(seg))
            elif tag in ("delete", "replace"):
                parts.append(f'<span style="background-color:#F8D0CA;color:#7A1F16;'
                             f'text-decoration:line-through">{_esc(seg)}</span>')
    return "".join(parts)


class PlanModel(QAbstractTableModel):
    """Giữ danh sách PlanItem. Cột 0 là ô chọn để bỏ qua từng file."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.items: list = []
        self._html_cache: dict[tuple[int, int], str] = {}

    def set_items(self, items: list) -> None:
        self.beginResetModel()
        self.items = items
        self._html_cache = {}
        self.endResetModel()
        self.changed.emit()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLS[section]
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        item = self.items[row]

        if role == Qt.ItemDataRole.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if item.enabled else Qt.CheckState.Unchecked
        if role == ROLE_HTML and col in (2, 3):
            key = (row, col)
            if key not in self._html_cache:
                self._html_cache[key] = diff_html(item.old_name, item.new_name, col == 3)
            return self._html_cache[key]
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 1:
                return str(row + 1)
            if col == 2:
                return item.old_name
            if col == 3:
                return item.new_name
            if col == 4:
                return STATUS_LABEL.get(item.status, item.status)
        if role == Qt.ItemDataRole.ForegroundRole and col == 4:
            return QColor(STATUS_COLOR.get(item.status, "#1C2233"))
        if role == Qt.ItemDataRole.ToolTipRole:
            return item.message
        if role == Qt.ItemDataRole.TextAlignmentRole and col in (0, 1):
            return int(Qt.AlignmentFlag.AlignCenter)
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            checked = value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value, 2)
            self.items[index.row()].enabled = checked
            self.dataChanged.emit(index, index)
            self.changed.emit()
            return True
        return False

    def summary(self) -> dict:
        counts = {"total": len(self.items), "change": 0, "dup": 0, "same": 0,
                  "error": 0, "disabled": 0}
        for it in self.items:
            if not it.enabled:
                counts["disabled"] += 1
                continue
            if it.status == "error":
                counts["error"] += 1
            elif it.status == "unchanged":
                counts["same"] += 1
            elif it.status == "renamed_dup":
                counts["dup"] += 1
                counts["change"] += 1
            else:
                counts["change"] += 1
        return counts


class PlanProxy(QSortFilterProxyModel):
    """Lọc theo trạng thái và theo chữ trong tên gốc."""

    def __init__(self):
        super().__init__()
        self.status = "all"
        self.text = ""

    def set_status(self, status: str) -> None:
        self.status = status
        self.invalidateFilter()

    def set_text(self, text: str) -> None:
        self.text = text.strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        model = self.sourceModel()
        if model is None or source_row >= len(model.items):
            return False
        it = model.items[source_row]
        if self.status == "change" and not (it.enabled and it.status in ("ok", "renamed_dup")):
            return False
        if self.status == "dup" and not (it.enabled and it.status == "renamed_dup"):
            return False
        if self.status == "same" and not (it.enabled and it.status == "unchanged"):
            return False
        if self.status == "error" and not (it.enabled and it.status == "error"):
            return False
        if self.status == "disabled" and it.enabled:
            return False
        if self.text and self.text not in it.old_name.lower():
            return False
        return True


class DiffDelegate(QStyledItemDelegate):
    """Vẽ ô tên bằng HTML để tô màu phần khác nhau."""

    def paint(self, painter, option, index):
        markup = index.data(ROLE_HTML)
        if not markup:
            return super().paint(painter, option, index)

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        color = (opt.palette.highlightedText() if selected else opt.palette.text()).color().name()
        doc = QTextDocument()
        doc.setDefaultFont(opt.font)
        doc.setHtml(f'<span style="color:{color}">{markup}</span>')

        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        painter.save()
        painter.translate(rect.topLeft())
        doc.setTextWidth(rect.width())
        doc.drawContents(painter, QRectF(0, 0, rect.width(), rect.height()))
        painter.restore()
