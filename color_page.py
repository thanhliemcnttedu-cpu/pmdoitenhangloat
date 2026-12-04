"""Trang 'Chỉnh màu ảnh': máy tự chỉnh ảnh mẫu, người dùng tinh chỉnh, rồi dán cho cả loạt ảnh.

Luồng người dùng (thanh 5 bước ở đầu trang luôn chỉ bước đang làm):
1. Chọn thư mục ảnh, hoặc chọn thẳng một hay nhiều ảnh (kéo thả vào trang cũng được).
   Ảnh hiện thành lưới ảnh thu nhỏ ở cột trái.
2. Bấm một ảnh để lấy làm ảnh mẫu: máy tự phân tích (tối, ngả màu, nhạt màu, kém nét) và tự chỉnh.
   Kéo thanh trượt để tinh chỉnh thêm nếu muốn; ảnh xem trước đổi ngay, có chế độ so sánh đôi.
3. Bấm 'Lưu chỉnh sửa', rồi 'Sao chép chỉnh sửa'.
4. Tích các ảnh cần áp dụng (hoặc 'Chọn tất cả'), bấm 'Dán chỉnh sửa của ảnh mẫu'.
5. Bấm 'Xác nhận áp dụng cho N ảnh'. Thanh dưới hiện 'Đã xử lý ảnh i/N · x%'; xong thì mở thư mục xuất.
Chỉ cần một ảnh: chỉnh xong bấm 'Xuất ảnh đang xem' (lưu chỉnh sửa và xuất đúng ảnh đó, không cần tích).
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QEvent, QPointF, QRect, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QBoxLayout, QButtonGroup, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QComboBox, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QStackedWidget, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

import stamp
from adjust import (EXTRAS, GROUP_NAMES, TARGET_MEAN, AdjustParams, apply_adjust, auto_enhance, match_params,
                    params_from_dict, params_to_dict)
from adjust_panel import AdjustPanel
from run_view import RunView
import export_size
from workers import ColorWorker, ThumbWorker, check_outputs

OUT_DIR_NAME = "anh_da_chinh_mau"
EDITS_KEY = "color_edits"
THUMB_W, THUMB_H = 102, 68

STEPS = ["1  Chọn ảnh", "2  Chỉnh ảnh mẫu", "3  Lưu và sao chép", "4  Chọn ảnh và dán",
         "5  Xác nhận và xuất"]

# Chỉnh sửa đã sao chép (dùng trong phiên làm việc): {"params": dict, "name": tên ảnh mẫu}
_CLIP: dict | None = None


def _card(title: str = "") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame(objectName="card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(9)
    if title:
        lbl = QLabel(title)
        lbl.setProperty("role", "section")
        lay.addWidget(lbl)
    return frame, lay


def _scope(text: str) -> QLabel:
    """Dòng nói rõ một chế độ tác động lên ảnh nào."""
    lbl = QLabel("Áp dụng cho: " + text)
    lbl.setProperty("role", "scope")
    lbl.setWordWrap(True)
    return lbl


def _muted(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "muted")
    lbl.setWordWrap(True)
    return lbl


def _set_role(widget: QWidget, role: str) -> None:
    if widget.property("role") != role:
        widget.setProperty("role", role)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def _placeholder() -> QIcon:
    pm = QPixmap(THUMB_W, THUMB_H)
    pm.fill(QColor(148, 163, 184, 60))
    return QIcon(pm)


STATE_ROLE = Qt.ItemDataRole.UserRole + 1      # "" | "saved" | "done" | "warn" (trang Lọc ảnh)
GROUP_ROLE = Qt.ItemDataRole.UserRole + 2      # nhóm sáng tối: dark | bright | flat | ok
FILTERS = (("", "Tất cả ảnh"), ("dark", "Ảnh tối"), ("bright", "Ảnh cháy sáng"), ("flat", "Ảnh nhạt màu"),
           ("ok", "Ảnh sáng màu ổn"))
ACCENT = QColor("#2563EB")
GREEN = QColor("#16A34A")
ORANGE = QColor("#EA580C")


def _tick(qp: QPainter, box: QRect):
    """Vẽ dấu tích trắng trong ô (không phụ thuộc phông chữ)."""
    x, y, s = box.x(), box.y(), box.width()
    qp.setPen(QPen(QColor("#FFFFFF"), max(1.6, s / 9), Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    qp.drawPolyline([QPointF(x + s * 0.26, y + s * 0.53), QPointF(x + s * 0.44, y + s * 0.70),
                     QPointF(x + s * 0.75, y + s * 0.33)])


class ThumbDelegate(QStyledItemDelegate):
    """Ô ảnh thu nhỏ: ô tích lớn ở góc trên trái, dấu trạng thái ở góc trên phải, tên ở dưới.

    Bấm vào ô tích chỉ đổi dấu tích, không đổi ảnh mẫu đang xem.
    """

    @staticmethod
    def _check_rect(rect: QRect) -> QRect:
        return QRect(rect.left() + 9, rect.top() + 9, 22, 22)

    def sizeHint(self, option, index):
        return QSize(THUMB_W + 10, THUMB_H + 32)

    def paint(self, qp: QPainter, option, index):
        qp.save()
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        cell = option.rect.adjusted(2, 2, -2, -2)
        if option.state & QStyle.StateFlag.State_Selected:
            qp.setPen(QPen(ACCENT, 2))
            qp.setBrush(QColor(37, 99, 235, 28))
            qp.drawRoundedRect(cell, 9, 9)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        area = QRect(cell.left() + 4, cell.top() + 4, cell.width() - 8, THUMB_H)
        if isinstance(icon, QIcon):
            pm = icon.pixmap(QSize(THUMB_W, THUMB_H))
            qp.drawPixmap(area.center().x() - pm.width() // 2, area.center().y() - pm.height() // 2, pm)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        box = self._check_rect(option.rect)
        if index.data(Qt.ItemDataRole.CheckStateRole) in (Qt.CheckState.Checked, Qt.CheckState.Checked.value):
            qp.setPen(QPen(QColor("#FFFFFF"), 1.5))
            qp.setBrush(ACCENT if enabled else QColor("#94A3B8"))
            qp.drawRoundedRect(box, 6, 6)
            _tick(qp, box)
        else:
            qp.setPen(QPen(QColor(100, 116, 139), 1.5))
            qp.setBrush(QColor(255, 255, 255, 225))
            qp.drawRoundedRect(box, 6, 6)
        state = index.data(STATE_ROLE)
        if state:
            dot = QRect(option.rect.right() - 27, option.rect.top() + 10, 18, 18)
            qp.setPen(QPen(QColor("#FFFFFF"), 1.5))
            qp.setBrush(GREEN if state == "done" else ORANGE if state == "warn" else ACCENT)
            qp.drawEllipse(dot)
            if state == "done":
                _tick(qp, dot)
            elif state == "warn":                       # dấu chấm than
                qp.setPen(QPen(QColor("#FFFFFF"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                c = dot.center()
                qp.drawLine(c.x() + 1, c.y() - 4, c.x() + 1, c.y() + 1)
                qp.drawPoint(c.x() + 1, c.y() + 5)
        text_rect = QRect(cell.left() + 2, area.bottom() + 3, cell.width() - 4, cell.bottom() - area.bottom() - 4)
        qp.setPen(option.palette.color(QPalette.ColorRole.Text))
        qp.setFont(option.font)
        text = option.fontMetrics.elidedText(str(index.data(Qt.ItemDataRole.DisplayRole) or ""),
                                             Qt.TextElideMode.ElideLeft, text_rect.width())
        qp.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, text)
        qp.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                            QEvent.Type.MouseButtonDblClick):
            hit = self._check_rect(option.rect).adjusted(-6, -6, 6, 6)
            if event.button() == Qt.MouseButton.LeftButton and hit.contains(event.position().toPoint()):
                if event.type() == QEvent.Type.MouseButtonRelease:
                    checked = index.data(Qt.ItemDataRole.CheckStateRole) in (Qt.CheckState.Checked,
                                                                             Qt.CheckState.Checked.value)
                    model.setData(index, Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked,
                                  Qt.ItemDataRole.CheckStateRole)
                return True
        return False


class PreviewLabel(QLabel):
    """Khung xem trước: báo vị trí chuột khi bấm hoặc kéo để dời vạch chia Gốc / Sau chỉnh."""

    dragged = Signal(int)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragged.emit(int(event.position().x()))

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.dragged.emit(int(event.position().x()))


class ColorPage(QWidget):
    toast = Signal(str)

    def __init__(self, default_folder, settings=None):
        super().__init__()
        self._default_folder = default_folder
        self._settings = settings
        self.folder = ""
        self.worker: ColorWorker | None = None
        self._thumbs: ThumbWorker | None = None
        self._old_threads: list = []
        self._thumb_gen = 0
        self._items: dict[str, QListWidgetItem] = {}
        self._done: set[str] = set()
        self._mode = "edit"            # edit | confirm | busy | done
        self._pending = ""             # "paste" | "auto" | "match" khi đang chờ xác nhận
        self._base_path = ""
        self._base_img: QImage | None = None
        self._small: QImage | None = None
        self._small_key = None
        self._after: QImage | None = None      # ảnh xem trước đã chỉnh (nhớ lại để kéo vạch chia mượt)
        self._after_key = None
        self._split = 0.5                      # vị trí vạch chia Gốc / Sau chỉnh (0..1)
        self._previewing_match = False         # ảnh đang xem hiển thị kết quả "làm đều"
        self._last_out = ""
        self._started = 0.0
        self.saved: dict[str, dict] = self._load_saved()

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._render)

        self._build()
        self._connect()
        self.setAcceptDrops(True)
        self._refresh_state()
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown)

    # ------------------------------------------------------------------ dữ liệu
    def _load_saved(self) -> dict[str, dict]:
        if self._settings is None:
            return {}
        raw = self._settings.get(EDITS_KEY, {})
        if not isinstance(raw, dict):
            return {}
        return {p: dict(v) for p, v in raw.items() if isinstance(v, dict)}

    def _save_saved(self):
        if self._settings is not None:
            self._settings.set(EDITS_KEY, self.saved)

    # ------------------------------------------------------------------ giao diện
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        title = QLabel("CHỈNH MÀU ẢNH")
        title.setProperty("role", "title")
        v.addWidget(title)

        steps = QHBoxLayout()
        steps.setSpacing(6)
        self.step_labels = []
        for text in STEPS:
            lbl = QLabel(text)
            lbl.setProperty("role", "step")
            self.step_labels.append(lbl)
            steps.addWidget(lbl)
        steps.addStretch(1)
        v.addLayout(steps)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self._left(), 0)
        body.addWidget(self._center(), 1)
        body.addWidget(self._right(), 0)
        v.addLayout(body, 1)
        v.addWidget(self._action_bar())

    def _left(self) -> QFrame:
        f, lay = _card("1 · Ảnh cần chỉnh")
        f.setFixedWidth(292)
        self.btn_pick = QPushButton("Chọn thư mục ảnh…", objectName="primary")
        lay.addWidget(self.btn_pick)
        self.btn_files = QPushButton("Chọn một hoặc nhiều ảnh…")
        self.btn_files.setToolTip("Mở thẳng các ảnh cần chỉnh (giữ Ctrl hoặc Shift để chọn nhiều ảnh).\n"
                                  "Cũng có thể kéo ảnh hoặc thư mục rồi thả vào trang này.")
        lay.addWidget(self.btn_files)
        row = QHBoxLayout()
        self.folder_edit = QLineEdit(readOnly=True, placeholderText="Chưa chọn ảnh")
        self.folder_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_use_src = QPushButton("Dùng nguồn")
        self.btn_use_src.setToolTip("Dùng thư mục nguồn đang mở ở trang Đổi tên")
        row.addWidget(self.folder_edit, 1)
        row.addWidget(self.btn_use_src)
        lay.addLayout(row)

        self.count_label = QLabel("Chưa có ảnh nào")
        self.count_label.setProperty("role", "section")
        lay.addWidget(self.count_label)
        row = QHBoxLayout()
        self.btn_all = QPushButton("Chọn tất cả")
        self.btn_none = QPushButton("Bỏ chọn")
        row.addWidget(self.btn_all)
        row.addWidget(self.btn_none)
        lay.addLayout(row)

        self.filter_box = QComboBox()
        self.filter_box.setToolTip("Máy xếp ảnh theo sáng tối. Chọn một nhóm rồi bấm Chọn tất cả để chỉ tích nhóm đó.")
        for key, text in FILTERS:
            self.filter_box.addItem(text, key)
        lay.addWidget(self.filter_box)

        self.file_list = QListWidget(objectName="thumbs")
        self.file_list.setViewMode(QListView.ViewMode.IconMode)
        self.file_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.file_list.setMovement(QListView.Movement.Static)
        self.file_list.setIconSize(QSize(THUMB_W, THUMB_H))
        self.file_list.setGridSize(QSize(THUMB_W + 12, THUMB_H + 34))
        self.file_list.setUniformItemSizes(True)
        self.file_list.setWordWrap(False)
        self.file_list.setTextElideMode(Qt.TextElideMode.ElideLeft)
        self.file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.file_list.setItemDelegate(ThumbDelegate(self.file_list))
        lay.addWidget(self.file_list, 1)
        self.file_list.setToolTip("Bấm ảnh: lấy làm ảnh mẫu. Ô vuông ở góc trái: chọn ảnh cần áp dụng.\n"
                                  "Chấm xanh dương ở góc phải: ảnh đã lưu chỉnh sửa.\n"
                                  "Dấu tích xanh lá ở góc phải: ảnh đã xuất xong.")
        self.list_hint = _muted("Bấm ảnh: lấy làm ảnh mẫu. Ô vuông ở góc ảnh: chọn ảnh cần áp dụng.")
        lay.addWidget(self.list_hint)
        self.left_panel = f
        return f

    def _center(self) -> QFrame:
        f, outer = _card()
        self.centre_stack = QStackedWidget()          # 0: xem trước ảnh · 1: tiến độ và kết quả
        outer.addWidget(self.centre_stack)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(9)
        self.centre_stack.addWidget(page)
        self.run_view = RunView()
        self.run_view.open_file.connect(self._open_file)
        self.centre_stack.addWidget(self.run_view)
        head = QHBoxLayout()
        self.preview_title = QLabel("Xem trước")
        self.preview_title.setProperty("role", "section")
        self.preview_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.preview_title, 1)
        self.view_group = QButtonGroup(self)
        self.view_buttons = {}
        for key, text in (("split", "So sánh đôi"), ("after", "Sau chỉnh"), ("before", "Ảnh gốc")):
            b = QPushButton(text, objectName="seg")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if key == "split":
                b.setToolTip("Kéo vạch chia trên ảnh sang trái hoặc phải để so ảnh gốc với ảnh sau chỉnh")
            self.view_group.addButton(b)
            self.view_buttons[key] = b
            head.addWidget(b)
        self.view_buttons["split"].setChecked(True)
        lay.addLayout(head)
        self.info_label = _muted("")
        self.info_label.setWordWrap(False)
        self.info_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.info_label)
        self.preview = PreviewLabel("Chọn thư mục hoặc chọn ảnh ở cột bên trái để bắt đầu\n(hoặc kéo ảnh thả vào đây)")
        self.preview.dragged.connect(self._drag_split)
        self.preview.setProperty("role", "muted")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(190, 170)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        lay.addWidget(self.preview, 1)
        self.notes = QLabel("")
        self.notes.setProperty("role", "badge")
        self.notes.setWordWrap(True)
        self.notes.setVisible(False)
        lay.addWidget(self.notes)
        return f

    def _right(self) -> QScrollArea:
        col = QWidget()
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 4, 0)
        v.setSpacing(10)

        import vision
        vision_ready = vision.available()
        f, lay = _card("Làm nhanh: đều sáng, đều màu")
        lay.addWidget(_muted("Cách dễ nhất: tích ảnh ở cột trái rồi bấm nút xanh. Ảnh tối được kéo sáng, ảnh cháy "
                             "sáng được hạ, ảnh nhạt được làm tươi."))
        lay.addWidget(_scope("MỌI ẢNH ĐÃ TÍCH, máy tính riêng cho từng ảnh để cả bộ đều nhau."))
        row = QHBoxLayout()
        self.lb_target_name = QLabel("Mức sáng chung")
        row.addWidget(self.lb_target_name)
        self.sl_target = QSlider(Qt.Orientation.Horizontal)
        self.sl_target.setRange(105, 175)
        self.sl_target.setValue(round(TARGET_MEAN))
        self.lb_target = QLabel(str(round(TARGET_MEAN)))
        self.lb_target.setMinimumWidth(30)
        row.addWidget(self.sl_target, 1)
        row.addWidget(self.lb_target)
        lay.addLayout(row)
        extras = QGridLayout()
        extras.setHorizontalSpacing(8)
        extras.setVerticalSpacing(4)
        self.extra_boxes = {}
        for key, text, tip in (("skin", "Da mịn", "Làm mịn da trên các khuôn mặt máy tìm thấy; mắt, môi, tóc vẫn nét."),
                               ("subject", "Sáng người", "Làm sáng riêng người trong ảnh, nền gần như giữ nguyên."),
                               ("denoise", "Khử nhiễu", "Khử nhiễu màu và hạt nhiễu, giữ đường nét."),
                               ("sky", "Trời xanh", "Ảnh ngoài trời có bầu trời trắng xóa: nhuộm trời thành xanh. Ảnh không có bầu trời thì giữ nguyên.")):
            box = QCheckBox(text)
            box.setToolTip(tip + "\nDùng cho nút «Làm đều» và «Máy tự chỉnh tối ưu các ảnh đã chọn».")
            box.setChecked(vision_ready and key != "sky")      # trời xanh là lựa chọn thêm, mặc định tắt
            box.setEnabled(vision_ready)
            extras.addWidget(box, len(self.extra_boxes) // 2, len(self.extra_boxes) % 2)
            self.extra_boxes[key] = box
        lay.addLayout(extras)
        self.btn_try = QPushButton("Xem thử trên ảnh đang xem")
        self.btn_try.setToolTip("Chỉ xem thử trên ảnh mẫu đang mở, chưa lưu và chưa xuất gì.")
        lay.addWidget(self.btn_try)
        self.btn_match = QPushButton("Làm đều các ảnh đã chọn", objectName="primary")
        lay.addWidget(self.btn_match)
        v.addWidget(f)

        f, lay = _card("2 · Chỉnh ảnh mẫu")
        lay.addWidget(_scope("CHỈ ẢNH MẪU đang xem. Tích ảnh ở cột trái không làm các ảnh đó đổi theo."))
        lay.addWidget(_muted("Muốn các ảnh đã tích đổi theo ảnh mẫu: làm tiếp mục 3 (lưu, sao chép) rồi mục 4 (dán) "
                             "và bấm Xác nhận."))
        self.btn_auto = QPushButton("Tự động chỉnh tối ưu", objectName="primary")
        self.btn_auto.setToolTip("Máy tự tìm chỗ tối, ngả màu, nhạt màu, kém nét và chỉnh như nhiếp ảnh gia")
        lay.addWidget(self.btn_auto)
        self.chk_auto_pick = QCheckBox("Tự chỉnh ngay khi chọn ảnh mẫu")
        self.chk_auto_pick.setToolTip("Bấm vào ảnh nào thì máy tự chỉnh thử ảnh đó để xem trước.\n"
                                      "Chỉ là xem trước trên ảnh mẫu: chưa lưu, chưa áp cho ảnh khác.")
        self.chk_auto_pick.setChecked(True)
        lay.addWidget(self.chk_auto_pick)
        v.addWidget(f)

        self.adjust_panel = AdjustPanel("Tinh chỉnh bằng tay (nếu muốn)", flow_buttons=False,
                                        hint="Kéo thanh trượt, ảnh xem trước đổi ngay.")
        v.addWidget(self.adjust_panel)

        f, lay = _card("3 · Lưu, xuất hoặc sao chép")
        self.status = _muted("Chưa chọn ảnh mẫu.")
        lay.addWidget(self.status)
        row = self.save_row = QHBoxLayout()
        self.btn_save = QPushButton("Lưu chỉnh sửa", objectName="primary")
        self.btn_copy = QPushButton("Sao chép chỉnh sửa")
        row.addWidget(self.btn_save)
        row.addWidget(self.btn_copy)
        lay.addLayout(row)
        self.btn_export_card = QPushButton("Lưu và xuất riêng ảnh này", objectName="primary")
        self.btn_export_card.setToolTip("Xuất đúng ảnh đang xem với các thông số đang chỉnh.\n"
                                        "Không cần tích ảnh, không cần sao chép hay dán.")
        lay.addWidget(self.btn_export_card)
        v.addWidget(f)

        f, lay = _card("4 · Áp dụng cho nhiều ảnh")
        head = QLabel("Cách A · Giống ảnh mẫu")
        head.setProperty("role", "badge")
        lay.addWidget(head)
        lay.addWidget(_scope("MỌI ẢNH ĐÃ TÍCH, tất cả dùng chung đúng bộ chỉnh của ảnh mẫu."))
        self.clip_label = _muted("Chưa sao chép chỉnh sửa nào.")
        lay.addWidget(self.clip_label)
        self.btn_paste = QPushButton("Dán chỉnh sửa của ảnh mẫu", objectName="primary")
        lay.addWidget(self.btn_paste)
        head = QLabel("Cách B · Máy chỉnh riêng từng ảnh")
        head.setProperty("role", "badge")
        lay.addWidget(head)
        lay.addWidget(_scope("MỌI ẢNH ĐÃ TÍCH, mỗi ảnh một bộ chỉnh riêng do máy tính."))
        lay.addWidget(_muted("Không cần ảnh mẫu, không cần lưu hay sao chép. Khác «Làm đều»: không ép cả bộ về "
                             "cùng một mức sáng."))
        self.btn_auto_each = QPushButton("Máy tự chỉnh tối ưu các ảnh đã chọn")
        self.btn_auto_each.setToolTip("Không dùng ảnh mẫu: máy phân tích và chỉnh riêng cho từng ảnh đã tích.\n"
                                      "Hợp khi các ảnh sáng tối khác nhau nhiều.")
        lay.addWidget(self.btn_auto_each)
        v.addWidget(f)

        f, lay = _card("Nơi lưu ảnh đã chỉnh")
        row = QHBoxLayout()
        self.out_edit = QLineEdit(readOnly=True, placeholderText="Thư mục đầu ra")
        self.out_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_out = QPushButton("Đổi…")
        row.addWidget(self.out_edit, 1)
        row.addWidget(self.btn_out)
        lay.addLayout(row)
        self.suffix_edit = QLineEdit(placeholderText="Hậu tố tên file (để trống = giữ tên)")
        lay.addWidget(self.suffix_edit)
        self.chk_open = QCheckBox("Mở thư mục sau khi xong")
        self.chk_open.setChecked(True)
        lay.addWidget(self.chk_open)
        v.addWidget(f)
        v.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(col)
        scroll.setFixedWidth(356)
        self.right_panel = scroll
        return scroll

    def _action_bar(self) -> QFrame:
        bar = QFrame(objectName="card")
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 10, 16, 10)
        h.setSpacing(12)
        self.bar_label = QLabel("")
        self.bar_label.setProperty("role", "section")
        self.bar_label.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(12)
        self.progress.setMinimumWidth(220)
        self.eta_label = _muted("")
        self.eta_label.setWordWrap(False)
        self.btn_next = QPushButton("", objectName="primary")
        self.btn_cancel_paste = QPushButton("Hủy")
        self.btn_confirm = QPushButton("Xác nhận áp dụng", objectName="primary")
        self.btn_cancel = QPushButton("Dừng", objectName="danger")
        self.btn_open = QPushButton("Mở thư mục ảnh đã chỉnh", objectName="primary")
        self.btn_done = QPushButton("Xong")
        self.btn_export = QPushButton("Xuất ảnh đang xem", objectName="primary")
        self.btn_export.setToolTip(self.btn_export_card.toolTip())
        h.addWidget(self.bar_label, 2)
        h.addWidget(self.progress, 2)
        h.addWidget(self.eta_label)
        h.addWidget(self.btn_next)
        h.addWidget(self.btn_export)
        h.addWidget(self.btn_cancel)
        h.addWidget(self.btn_cancel_paste)
        h.addWidget(self.btn_confirm)
        h.addWidget(self.btn_done)
        h.addWidget(self.btn_open)
        bar.setMinimumHeight(60)
        return bar

    # ------------------------------------------------------------------ sự kiện
    def _connect(self):
        self.btn_pick.clicked.connect(self._pick_folder)
        self.btn_files.clicked.connect(self._pick_files)
        self.btn_export.clicked.connect(self._export_current)
        self.btn_export_card.clicked.connect(self._export_current)
        self.btn_use_src.clicked.connect(self._use_source)
        self.btn_all.clicked.connect(lambda: self._check_all(True))
        self.btn_none.clicked.connect(lambda: self._check_all(False))
        self.file_list.currentItemChanged.connect(lambda *_: self._on_selection())
        self.file_list.itemChanged.connect(lambda *_: self._touch())
        self.btn_auto.clicked.connect(self._auto)
        self.btn_save.clicked.connect(self._save_edit)
        self.btn_copy.clicked.connect(self._copy)
        self.btn_paste.clicked.connect(lambda: self._ask_confirm("paste"))
        self.btn_auto_each.clicked.connect(lambda: self._ask_confirm("auto"))
        self.btn_match.clicked.connect(lambda: self._ask_confirm("match"))
        self.btn_try.clicked.connect(self._try_match)
        self.sl_target.valueChanged.connect(lambda v: self.lb_target.setText(str(v)))
        self.sl_target.sliderReleased.connect(lambda: self._try_match() if self._previewing_match else None)
        self.filter_box.currentIndexChanged.connect(lambda *_: self._apply_filter())
        self.btn_cancel_paste.clicked.connect(self._leave_confirm)
        self.btn_confirm.clicked.connect(self._confirm_apply)
        self.btn_out.clicked.connect(self._pick_out)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_open.clicked.connect(self._open_out)
        self.btn_done.clicked.connect(self._leave_confirm)
        self.btn_next.clicked.connect(self._next)
        self.adjust_panel.changed.connect(self._on_adjust_changed)
        self.view_group.buttonClicked.connect(lambda *_: self.schedule())

    def schedule(self, delay: int = 10):
        self.timer.start(delay)

    def _current_path(self) -> str:
        item = self.file_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh", self.folder or "")
        if folder:
            self.set_folder(folder)

    def _pick_files(self):
        patterns = " ".join("*" + ext for ext in stamp.IMAGE_EXTS)
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn một hoặc nhiều ảnh", self.folder or "",
                                                f"Ảnh ({patterns})")
        if files:
            self.set_files(files)

    @staticmethod
    def _dropped_paths(event) -> list[str]:
        return [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]

    def dragEnterEvent(self, event):
        if self._mode != "busy" and any(os.path.isdir(p) or p.lower().endswith(stamp.IMAGE_EXTS)
                                        for p in self._dropped_paths(event)):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self._mode == "busy":
            return
        paths = self._dropped_paths(event)
        if len(paths) == 1 and os.path.isdir(paths[0]):
            self.set_folder(paths[0])
        else:
            self.set_files(paths)
        event.acceptProposedAction()

    def _use_source(self):
        src = self._default_folder()
        if src and os.path.isdir(src):
            self.set_folder(src)
        else:
            self.toast.emit("Trang Đổi tên chưa có thư mục nguồn.")

    def _pick_out(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục xuất ảnh", self.out_edit.text())
        if folder:
            self.out_edit.setText(folder)
            self._refresh_state()

    def set_folder(self, folder: str):
        folder = os.path.abspath(folder)
        try:
            names = sorted(n for n in os.listdir(folder)
                           if n.lower().endswith(stamp.IMAGE_EXTS)
                           and os.path.isfile(os.path.join(folder, n)))
        except OSError as exc:
            names = []
            self.toast.emit(f"Không mở được thư mục: {exc}")
        self.btn_pick.setToolTip(folder)
        self._load(folder, [os.path.join(folder, n) for n in names], checked=False,
                   empty="Thư mục không có ảnh phù hợp")

    def set_files(self, paths: list[str]):
        """Mở thẳng một hoặc nhiều ảnh (thư mục kèm theo thì lấy ảnh bên trong). Các ảnh được tích sẵn."""
        found: dict[str, str] = {}
        for path in map(os.path.abspath, paths):
            try:
                inside = [os.path.join(path, n) for n in sorted(os.listdir(path))] if os.path.isdir(path) else [path]
            except OSError:
                inside = []
            for p in inside:
                if p.lower().endswith(stamp.IMAGE_EXTS) and os.path.isfile(p):
                    found.setdefault(os.path.normcase(p), p)
        files = list(found.values())
        if not files:
            self.toast.emit("Không có ảnh phù hợp trong các file vừa chọn.")
            return
        self._load(os.path.dirname(files[0]), files, checked=True)

    def _load(self, folder: str, files: list[str], checked: bool, empty: str = ""):
        self.folder = folder
        self.folder_edit.setText(f"Đã chọn {len(files)} ảnh · {folder}" if checked else folder)
        self._mode, self._pending = "edit", ""
        self._done.clear()
        self.file_list.blockSignals(True)
        self.file_list.clear()
        self._items.clear()
        blank = _placeholder()
        for path in files:
            n = os.path.basename(path)
            item = QListWidgetItem(blank, n)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, path)
            item.setToolTip(n)
            item.setSizeHint(QSize(THUMB_W + 10, THUMB_H + 32))
            self.file_list.addItem(item)
            self._items[path] = item
        self.file_list.blockSignals(False)
        self.filter_box.setCurrentIndex(0)
        self.out_edit.setText(os.path.join(self.folder, OUT_DIR_NAME))
        self._refresh_all_items()
        self._apply_filter()
        self._base_path, self._base_img, self._small_key = "", None, None
        self._start_thumbs(files)
        if self.file_list.count():
            self.file_list.setCurrentRow(0)
        else:
            self.preview.setPixmap(QPixmap())
            self.preview.setText(empty)
            self.notes.setVisible(False)
        self._refresh_state()

    # ------------------------------------------------------------------ ảnh thu nhỏ
    def _start_thumbs(self, files: list[str]):
        self._stop_thread(self._thumbs)
        self._thumb_gen += 1
        self._thumbs = None
        if not files:
            return
        self._thumbs = ThumbWorker(self._thumb_gen, files, max(THUMB_W, THUMB_H) * 2)
        self._thumbs.ready.connect(self._on_thumb)
        self._thumbs.start()

    def _stop_thread(self, thread):
        if thread is None:
            return
        thread.cancel()
        if thread.isRunning():       # giữ tham chiếu tới khi luồng dừng hẳn
            self._old_threads.append(thread)
            thread.finished.connect(lambda t=thread: self._old_threads.remove(t)
                                    if t in self._old_threads else None)

    def _on_thumb(self, gen: int, path: str, img: QImage, group: str):
        item = self._items.get(path)
        if gen != self._thumb_gen or item is None:
            return
        pm = QPixmap.fromImage(img).scaled(THUMB_W, THUMB_H, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)
        self.file_list.blockSignals(True)
        item.setIcon(QIcon(pm))
        item.setData(GROUP_ROLE, group)
        self.file_list.blockSignals(False)
        self._refresh_item(item)
        self._apply_filter()

    def _apply_filter(self):
        """Ẩn ảnh ngoài nhóm đang lọc và ghi số ảnh của từng nhóm lên danh sách lọc."""
        want = self.filter_box.currentData()
        counts: dict[str, int] = {}
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            group = item.data(GROUP_ROLE) or ""
            counts[group] = counts.get(group, 0) + 1
            item.setHidden(bool(want) and group != want)
        for i, (key, text) in enumerate(FILTERS):
            self.filter_box.setItemText(i, f"{text} ({counts.get(key, 0) if key else self.file_list.count()})")

    def _shutdown(self):
        for t in [self._thumbs, self.worker, *self._old_threads]:
            if t is not None:
                t.cancel()
                t.wait(3000)

    # ------------------------------------------------------------------ danh sách và trạng thái
    def _refresh_item(self, item):
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        name = os.path.basename(path)
        self.file_list.blockSignals(True)
        item.setText(os.path.splitext(name)[0])
        item.setData(STATE_ROLE, "done" if path in self._done else "saved" if path in self.saved else "")
        group = item.data(GROUP_ROLE)
        item.setToolTip(name + (f"\nNhóm: ảnh {GROUP_NAMES[group]}" if group else "")
                        + ("\nĐã xuất ảnh đã chỉnh" if path in self._done
                                else "\nĐã lưu chỉnh sửa" if path in self.saved else ""))
        self.file_list.blockSignals(False)

    def _refresh_all_items(self):
        for i in range(self.file_list.count()):
            self._refresh_item(self.file_list.item(i))

    def _check_all(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.file_list.blockSignals(True)
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if not (checked and item.isHidden()):       # Chọn tất cả chỉ tích ảnh đang hiện theo bộ lọc
                item.setCheckState(state)
        self.file_list.blockSignals(False)
        self._touch()

    def _checked_files(self) -> list[str]:
        out = []
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return out

    def _on_selection(self):
        path = self._current_path()
        self._previewing_match = False
        if path and path != self._base_path:
            self._base_img = stamp.load_image(path)
            self._base_path, self._small_key = path, None
        if not path:
            self.adjust_panel.set_params(AdjustParams())
            self._show_notes([])
        elif path in self.saved:
            self.adjust_panel.set_params(params_from_dict(self.saved[path]))
            self._show_notes(["Ảnh này đã có chỉnh sửa đã lưu."])
        elif self.chk_auto_pick.isChecked() and self._base_img is not None:
            p, notes = auto_enhance(self._base_img)
            self.adjust_panel.set_params(p)
            self._show_notes(notes, auto=True)
        else:
            self.adjust_panel.set_params(AdjustParams())
            self._show_notes([])
        self._touch()
        self.schedule()

    def _show_notes(self, notes: list[str], auto: bool = False):
        self.notes.setVisible(bool(notes) and not getattr(self, "_tiny", False))
        head = "Máy đã phân tích và tự chỉnh:  " if auto else ""
        self.notes.setText(head + "  ·  ".join(n.rstrip(".") for n in notes))

    def _touch(self):
        """Người dùng làm tiếp sau khi xuất xong: bỏ thông báo hoàn tất, quay về chỉnh sửa."""
        if self._mode == "done":
            self._mode = "edit"
        self._refresh_state()

    def _on_adjust_changed(self):
        self._touch()
        self.schedule()

    def _is_unsaved(self) -> bool:
        path = self._current_path()
        if not path:
            return False
        current = params_to_dict(self.adjust_panel.params())
        stored = params_to_dict(params_from_dict(self.saved.get(path)))     # bản lưu cũ thiếu trường mới
        return current != stored

    def _step(self) -> int:
        """Bước người dùng đang ở (1..5)."""
        path = self._current_path()
        if not self.folder or not path:
            return 1
        if self._mode != "edit":
            return 5
        if self._is_unsaved() or path not in self.saved:
            return 2
        if _CLIP is None or _CLIP["params"] != self.saved[path]:
            return 3
        return 4

    def _refresh_state(self, *_):
        """Cập nhật thanh bước, nút bấm và thanh dưới theo trạng thái hiện tại."""
        step = self._step()
        for i, lbl in enumerate(self.step_labels, 1):
            _set_role(lbl, "stepActive" if i == step else "stepDone" if i < step else "step")

        path = self._current_path()
        n = len(self._checked_files())
        total = self.file_list.count()
        self.count_label.setText(f"{total} ảnh · đã chọn {n}" if total else "Chưa có ảnh nào")
        if not path:
            self.status.setText("Chưa chọn ảnh mẫu.")
        elif self._is_unsaved():
            self.status.setText("● Có chỉnh sửa chưa lưu. Vừa ý thì bấm Lưu chỉnh sửa.")
        elif path in self.saved:
            self.status.setText("✓ Đã lưu chỉnh sửa cho ảnh mẫu này.")
        else:
            self.status.setText("Ảnh chưa có chỉnh sửa.")
        if _CLIP:
            extra = (" Vì đang bật «Tự cân chỉnh theo từng ảnh», riêng mức sáng tối sẽ được tính lại cho từng ảnh."
                     if _CLIP["params"].get("auto") else "")
            self.clip_label.setText(f"Đang giữ chỉnh sửa của ảnh mẫu {_CLIP['name']}. Mọi ảnh đã tích sẽ nhận "
                                    f"đúng các thông số này.{extra}")
        else:
            self.clip_label.setText("Chưa sao chép chỉnh sửa nào: làm mục 3 trước.")
        self.btn_auto_each.setText(f"Máy tự chỉnh tối ưu {n} ảnh đã chọn" if n
                                   else "Máy tự chỉnh tối ưu các ảnh đã chọn")

        busy = self._mode == "busy"
        editing = self._mode == "edit"
        self.centre_stack.setCurrentIndex(1 if self._mode in ("busy", "done") else 0)
        self.left_panel.setEnabled(not busy)
        self.right_panel.setEnabled(editing or self._mode == "done")
        self.btn_auto.setEnabled(bool(path))
        self.btn_save.setEnabled(bool(path) and (self._is_unsaved() or path not in self.saved))
        self.btn_copy.setEnabled(bool(path) and path in self.saved and not self._is_unsaved())
        self.btn_paste.setEnabled(_CLIP is not None and total > 0)
        self.btn_auto_each.setEnabled(total > 0)
        self.btn_match.setText(f"Làm đều {n} ảnh đã chọn" if n else "Làm đều các ảnh đã chọn")
        self.btn_match.setEnabled(total > 0)
        self.btn_try.setEnabled(bool(path))
        can_export = bool(path) and not self.adjust_panel.params().is_identity()
        self.btn_export_card.setEnabled(can_export)
        self.btn_export.setEnabled(can_export)
        self.btn_export.setVisible(self._mode == "edit" and bool(path))

        confirm = self._mode == "confirm"
        done = self._mode == "done"
        self.progress.setVisible(busy)
        self.eta_label.setVisible(busy)
        self.btn_cancel.setVisible(busy)
        self.btn_cancel_paste.setVisible(confirm)
        self.btn_confirm.setVisible(confirm)
        self.btn_open.setVisible(done)
        self.btn_done.setVisible(done)
        self.btn_next.setVisible(editing)
        if confirm:
            if not n:
                self.bar_label.setText("Chưa chọn ảnh nào: hãy tích ảnh ở cột trái hoặc bấm Chọn tất cả.")
            elif self._pending == "match":
                self.bar_label.setText(f"Cách C: làm đều độ sáng (mức {self.sl_target.value()}) và độ tươi màu cho "
                                       f"{n} ảnh đang chọn, rồi xuất ảnh ra thư mục?")
            elif self._pending == "paste" and _CLIP:
                self.bar_label.setText(f"Cách A: dán thông số của ảnh mẫu «{_CLIP['name']}» cho {n} ảnh đang chọn "
                                       "(giống ảnh mẫu), lưu thông số và xuất ảnh ra thư mục?")
            else:
                self.bar_label.setText(f"Cách B: máy phân tích và tự chỉnh riêng từng ảnh cho {n} ảnh đang chọn, "
                                       "rồi xuất ảnh ra thư mục?")
            self.btn_confirm.setText(f"Xác nhận áp dụng cho {n} ảnh")
            self.btn_confirm.setEnabled(n > 0)
        elif editing:
            if step == 4 and not n:
                text, action = "Bước 4: tích các ảnh cần áp dụng ở cột trái, hoặc chọn hết một lần.", "Chọn tất cả ảnh"
            else:
                text, action = {
                    1: ("Bước 1: mở thư mục ảnh, hoặc chọn thẳng một hay nhiều ảnh cần chỉnh.", "Chọn thư mục ảnh…"),
                    2: ("Bước 2: tinh chỉnh ảnh mẫu. Vừa ý thì lưu, hoặc xuất riêng ảnh đang xem.", "Lưu chỉnh sửa"),
                    3: ("Bước 3: sao chép chỉnh sửa của ảnh mẫu để dùng cho các ảnh khác.", "Sao chép chỉnh sửa"),
                    4: (f"Bước 4: đang chọn {n} ảnh. Dán chỉnh sửa của ảnh mẫu cho các ảnh này.",
                        "Dán chỉnh sửa của ảnh mẫu"),
                }[step]
            self.bar_label.setText(text)
            self.btn_next.setText(action)

    def _next(self):
        """Nút ở thanh dưới: làm đúng việc của bước hiện tại."""
        step = self._step()
        if step == 1:
            self._pick_folder()
        elif step == 2:
            self._save_edit()
        elif step == 3:
            self._copy()
        elif not self._checked_files():
            self._check_all(True)
        else:
            self._ask_confirm("paste")

    # ------------------------------------------------------------------ tự động / lưu / sao chép
    def _auto(self):
        path = self._current_path()
        if not path or self._base_img is None:
            self.toast.emit("Hãy chọn một ảnh mẫu trước.")
            return
        p, notes = auto_enhance(self._base_img)
        self.adjust_panel.set_params(p)
        self._show_notes(notes, auto=True)
        self._refresh_state()
        self.schedule()

    def _save_edit(self):
        path = self._current_path()
        if not path:
            self.toast.emit("Hãy chọn một ảnh mẫu trước.")
            return
        p = self.adjust_panel.params()
        if p.is_identity():
            self.saved.pop(path, None)
            self.toast.emit("Ảnh mẫu chưa có chỉnh sửa nào: bấm Tự động chỉnh tối ưu hoặc kéo thanh trượt.")
        else:
            self.saved[path] = params_to_dict(p)
            self.toast.emit("Đã lưu chỉnh sửa. Tiếp theo: bấm Sao chép chỉnh sửa.")
        self._save_saved()
        self._refresh_item(self.file_list.currentItem())
        self._refresh_state()

    def _copy(self):
        global _CLIP
        path = self._current_path()
        if path not in self.saved or self._is_unsaved():
            self.toast.emit("Hãy bấm Lưu chỉnh sửa trước khi sao chép.")
            return
        _CLIP = {"params": dict(self.saved[path]), "name": os.path.basename(path)}
        self.toast.emit("Đã sao chép. Tích các ảnh cần áp dụng rồi bấm Dán chỉnh sửa của ảnh mẫu.")
        self._refresh_state()

    def _try_match(self):
        """Xem trước kết quả "làm đều" trên ảnh đang xem (chưa lưu, chưa xuất gì)."""
        if self._base_img is None:
            self.toast.emit("Hãy chọn một ảnh trước.")
            return
        p, group = match_params(self._base_img, float(self.sl_target.value()))
        for key, value in self._extras().items():
            setattr(p, key, max(getattr(p, key), value))
        self.adjust_panel.set_params(p)
        self._previewing_match = True
        self._show_notes([f"Đang xem thử Cách C (nhóm: ảnh {GROUP_NAMES[group]}). Chưa lưu và chưa xuất gì"])
        self._refresh_state()
        self.schedule()

    def _extras(self) -> dict:
        """Mức da mịn, sáng người, khử nhiễu đang được tích ở thẻ Làm nhanh."""
        return {key: EXTRAS[key] for key, box in self.extra_boxes.items() if box.isChecked()}

    # ------------------------------------------------------------------ dán và xác nhận
    def _ask_confirm(self, kind: str):
        if kind == "paste" and _CLIP is None:
            self.toast.emit("Chưa có chỉnh sửa nào được sao chép.")
            return
        if not self.file_list.count():
            self.toast.emit("Hãy chọn thư mục ảnh trước.")
            return
        self._mode, self._pending = "confirm", kind
        self._refresh_state()

    def _leave_confirm(self):
        self._mode, self._pending = "edit", ""
        self._refresh_state()

    def _confirm_apply(self):
        files = self._checked_files()
        if not files:
            self.toast.emit("Hãy tích ít nhất một ảnh cần áp dụng.")
            return
        target = self._output_target(files)
        if target is None:
            return
        out_dir, suffix = target
        size = self._ask_size(len(files), out_dir)
        if size is None:
            return
        auto_each = self._pending == "auto"
        match = float(self.sl_target.value()) if self._pending == "match" else None
        params_map = {}
        if self._pending == "paste":
            # Ghi nhớ chỉnh sửa cho các ảnh được dán, rồi xuất ra
            params_map = {f: dict(_CLIP["params"]) for f in files}
            self.saved.update(params_map)
            self._save_saved()
        title = {"match": "Làm đều sáng và màu", "auto": "Máy chỉnh riêng từng ảnh"}.get(
            self._pending, "Dán chỉnh sửa của ảnh mẫu")
        self._start_export(files, params_map, out_dir, suffix, title, size=size, auto_each=auto_each, match=match,
                           extras=self._extras() if (auto_each or match is not None) else None)

    def _export_current(self):
        """Lưu chỉnh sửa của ảnh đang xem rồi xuất riêng ảnh đó, không đụng tới ảnh khác."""
        path = self._current_path()
        if not path or self._base_img is None:
            self.toast.emit("Hãy chọn một ảnh đọc được trước.")
            return
        if self._mode not in ("edit", "done"):
            return
        p = self.adjust_panel.params()
        if p.is_identity():
            self.toast.emit("Ảnh này chưa có chỉnh sửa nào: bấm Tự động chỉnh tối ưu hoặc kéo thanh trượt.")
            return
        target = self._output_target([path])
        if target is None:
            return
        size = self._ask_size(1, target[0])
        if size is None:
            return
        self.saved[path] = params_to_dict(p)
        self._save_saved()
        self._start_export([path], {path: params_to_dict(p)}, *target, "Xuất ảnh đang xem", size=size)

    def _output_target(self, files: list[str]) -> tuple[str, str] | None:
        """(thư mục xuất, hậu tố) đã kiểm tra an toàn; None nếu phải dừng hoặc người dùng không đồng ý ghi đè."""
        out_dir = self.out_edit.text()
        suffix = self.suffix_edit.text().strip()
        if not out_dir:
            self.toast.emit("Hãy chọn thư mục xuất.")
            return None
        real = os.path.normcase(os.path.abspath(out_dir))
        if not suffix and any(real == os.path.normcase(os.path.dirname(f)) for f in files):
            QMessageBox.warning(self, "Tránh ghi đè",
                                "Thư mục xuất trùng thư mục ảnh gốc và không có hậu tố.\n"
                                "Hãy chọn thư mục khác hoặc thêm hậu tố để không ghi đè ảnh gốc.")
            return None
        error, overwrite = check_outputs(files, out_dir, suffix)
        if error:
            QMessageBox.warning(self, "Tránh ghi đè", error)
            return None
        if overwrite and QMessageBox.question(self, "Xác nhận ghi đè", overwrite.strip() + "\n\nTiếp tục?") \
                != QMessageBox.StandardButton.Yes:
            return None
        return out_dir, suffix

    def _ask_size(self, count: int, out_dir: str) -> str | None:
        """Hỏi độ phân giải (chọn sẵn mức mặc định); None nếu người dùng bấm Hủy."""
        return export_size.ask_export_size(self, "Xuất ảnh đã chỉnh màu", f"Xuất {count} ảnh vào:\n{out_dir}")

    def _start_export(self, files: list[str], params_map: dict, out_dir: str, suffix: str, title: str, **options):
        self._done.difference_update(files)
        self._refresh_all_items()
        self._last_out = out_dir
        self._started = time.monotonic()
        self.worker = ColorWorker(files, params_map, out_dir, suffix, **options)
        self.worker.progress.connect(self._on_progress)
        self.worker.item_done.connect(self._on_item_done)
        self.worker.completed.connect(self._on_done)
        self.run_view.reset(len(files), title, out_dir)
        self.worker.stage.connect(self.run_view.set_stage)
        self.worker.report.connect(self.run_view.add_result)
        self._mode = "busy"
        self._refresh_state()
        self.progress.setRange(0, len(files))
        self._on_progress(0, len(files))
        self.worker.start()

    # ------------------------------------------------------------------ xem trước
    def _view_mode(self) -> str:
        return next((k for k, b in self.view_buttons.items() if b.isChecked()), "after")

    def _render(self):
        path = self._current_path()
        if not path:
            return
        if self._base_img is None:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Không đọc được ảnh này")
            return
        w, h = self._base_img.width(), self._base_img.height()
        box = self.preview.size()
        key = (path, box.width(), box.height())
        if key != self._small_key:          # chỉ thu nhỏ lại khi đổi ảnh hoặc đổi cỡ khung
            self._small = self._base_img.scaled(max(200, box.width() - 8), max(160, box.height() - 8),
                                                Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation)
            self._small_key = key
        small = self._small
        mode = self._view_mode()
        if mode == "before":
            pm = QPixmap.fromImage(small)
        else:
            params = self.adjust_panel.params()
            after_key = (key, tuple(sorted(params_to_dict(params).items())))
            if after_key != self._after_key:
                self._after, self._after_key = apply_adjust(small, params), after_key
            if mode == "split":
                # vẽ lên một bản sao mới: QLabel bỏ qua setPixmap khi ảnh mới trùng khóa với ảnh đang hiện
                shown = self._after.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied).copy()
                self._draw_split(shown, small)
                pm = QPixmap.fromImage(shown)
            else:
                pm = QPixmap.fromImage(self._after)
        self.preview.setPixmap(pm)
        self.preview.setCursor(Qt.CursorShape.SplitHCursor if mode == "split" else Qt.CursorShape.ArrowCursor)
        tag = {"before": "ảnh gốc", "after": "sau khi chỉnh",
               "split": "kéo vạch chia sang trái, phải để so ảnh gốc với ảnh sau chỉnh"}[mode]
        self.preview_title.setText(os.path.basename(path))
        self.preview_title.setToolTip(f"Ảnh mẫu: {path}")
        self.info_label.setText(f"Ảnh mẫu · {w} × {h} px · {tag}")

    def _draw_split(self, pm: QImage, before: QImage):
        """Trái vạch chia là ảnh gốc, phải là ảnh sau chỉnh; vạch chia kéo được bằng chuột."""
        w, h = pm.width(), pm.height()
        x = max(0, min(w, round(w * self._split)))
        qp = QPainter(pm)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        if x > 0:
            qp.drawImage(QRect(0, 0, x, h), before, QRect(0, 0, x, h))
        qp.fillRect(x - 2, 0, 5, h, QColor(15, 23, 42, 110))
        qp.fillRect(x - 1, 0, 2, h, QColor(255, 255, 255))
        # tay nắm tròn có hai mũi tên ở giữa vạch chia
        cy = h // 2
        qp.setPen(QPen(QColor(15, 23, 42, 120), 1))
        qp.setBrush(QColor(255, 255, 255))
        qp.drawEllipse(QPointF(x, cy), 15, 15)
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(ACCENT)
        qp.drawPolygon([QPointF(x - 10, cy), QPointF(x - 4, cy - 5), QPointF(x - 4, cy + 5)])
        qp.drawPolygon([QPointF(x + 10, cy), QPointF(x + 4, cy - 5), QPointF(x + 4, cy + 5)])
        font = QFont(qp.font())
        font.setPixelSize(12)
        font.setBold(True)
        qp.setFont(font)
        fm = qp.fontMetrics()
        left_w, right_w = fm.horizontalAdvance("GỐC") + 18, fm.horizontalAdvance("SAU CHỈNH") + 18
        labels = []
        if x >= left_w + 20:                       # còn đủ chỗ ở phần ảnh gốc
            labels.append(("GỐC", QRect(10, 10, left_w, 24)))
        if w - x >= right_w + 20:                  # còn đủ chỗ ở phần sau chỉnh
            labels.append(("SAU CHỈNH", QRect(w - right_w - 10, 10, right_w, 24)))
        for text, rect in labels:
            qp.setPen(Qt.PenStyle.NoPen)
            qp.setBrush(QColor(15, 23, 42, 170))
            qp.drawRoundedRect(rect, 12, 12)
            qp.setPen(QColor(255, 255, 255))
            qp.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        qp.end()

    def _drag_split(self, x: int):
        """Chuột bấm hoặc kéo trên ảnh xem trước: dời vạch chia tới vị trí chuột."""
        pm = self.preview.pixmap()
        if self._view_mode() != "split" or pm is None or pm.isNull():
            return
        left = (self.preview.width() - pm.width()) / 2
        self._split = max(0.0, min(1.0, (x - left) / pm.width()))
        self._render()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Cửa sổ hẹp: lưới ảnh còn một cột và cột chỉnh hẹp lại để nhường chỗ cho ảnh xem trước
        narrow = self.width() < 1180
        tiny = self.width() < 900          # cửa sổ ở cỡ nhỏ nhất (1024 × 600)
        self.left_panel.setFixedWidth(184 if tiny else 200 if narrow else 292)
        self.lb_target_name.setText("Mức sáng" if tiny else "Mức sáng chung")
        for b in (self.btn_pick, self.btn_files, self.btn_all, self.btn_none):     # cỡ nhỏ nhất: bớt lề để chữ nút không bị cắt
            b.setStyleSheet("padding-left: 4px; padding-right: 4px;" if tiny else "")
        self.right_panel.setFixedWidth(316 if narrow else 356)     # hẹp hơn 316 thì nội dung cột phải bị cắt
        self._tiny = tiny
        self.notes.setVisible(bool(self.notes.text()) and not tiny)
        self.save_row.setDirection(QBoxLayout.Direction.TopToBottom if narrow
                                   else QBoxLayout.Direction.LeftToRight)
        self.folder_edit.setVisible(not narrow)
        self.list_hint.setVisible(not narrow)
        self.btn_pick.setText("Chọn thư mục…" if narrow else "Chọn thư mục ảnh…")
        self.btn_files.setText("Chọn ảnh…" if narrow else "Chọn một hoặc nhiều ảnh…")
        self.btn_export.setText("Xuất ảnh này" if narrow else "Xuất ảnh đang xem")
        self.btn_all.setText("Tất cả" if narrow else "Chọn tất cả")
        for key, text in (("split", ("So sánh", "So sánh đôi")), ("after", ("Sau", "Sau chỉnh")),
                          ("before", ("Gốc", "Ảnh gốc"))):
            self.view_buttons[key].setText(text[0] if narrow else text[1])
        self.schedule(120)

    # ------------------------------------------------------------------ xuất
    def _on_progress(self, done: int, total: int):
        total = max(total, 1)
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.bar_label.setText(f"Đã xử lý ảnh {done}/{total} · {done * 100 // total}%")
        if done and done < total:
            left = (time.monotonic() - self._started) / done * (total - done)
            self.eta_label.setText(f"còn khoảng {max(1, round(left))} giây")
        else:
            self.eta_label.setText("đang bắt đầu…" if not done else "")

    def _on_item_done(self, path: str, ok: bool):
        if ok:
            self._done.add(path)
            self._refresh_item(self._items.get(path))

    def _cancel(self):
        if self.worker:
            self.worker.cancel()
            self.eta_label.setText("đang dừng…")

    def _open_file(self, path: str):
        if os.path.isfile(path) and hasattr(os, "startfile"):
            os.startfile(path)

    def _open_out(self):
        if self._last_out and os.path.isdir(self._last_out) and hasattr(os, "startfile"):
            os.startfile(self._last_out)

    def _on_done(self, results: list):
        ok = [r for r in results if r[1]]
        stopped = [r for r in results if not r[1] and r[2] == "Đã hủy"]
        fail = [r for r in results if not r[1] and r[2] != "Đã hủy"]
        took = max(1, round(time.monotonic() - self._started))
        msg = f"✓ Hoàn tất: đã lưu {len(ok)}/{len(results)} ảnh trong {took} giây"
        if stopped:
            msg += f" · đã dừng, còn {len(stopped)} ảnh chưa xử lý"
        if fail:
            msg += f" · lỗi {len(fail)}"
        self.worker = None
        self._mode, self._pending = "done", ""
        self._refresh_state()
        self.bar_label.setText(msg)
        self.run_view.finish(msg)
        self.btn_open.setEnabled(bool(ok))
        self.toast.emit(msg)
        if fail:
            lines = [f"• {name}: {why}" for name, _, why in fail[:12]]
            QMessageBox.warning(self, "Một số ảnh lỗi", "\n".join(lines))
        if ok and self.chk_open.isChecked():
            self._open_out()
