"""Trang "Đóng dấu ảnh": chọn ảnh, nhập chữ / chèn logo PNG, xem trước và xuất hàng loạt.

Người dùng có thể:
- chọn màu chữ, màu viền (kể cả pha màu tùy ý), màu nền chữ;
- chọn chữ đặc màu, hoặc chữ trong suốt chỉ có viền, hoặc chữ trên nền màu;
- đặt vị trí cố định (9 vị trí) hoặc kéo thả tự do chữ/logo trên ảnh xem trước;
- tự động nhớ toàn bộ cấu hình đóng dấu, mẫu tự lưu, phông chữ đã nạp và vị trí riêng từng ảnh.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontDatabase, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import stamp
from store import SettingsStore
from widgets import FloatBox, IntBox
import export_size
from workers import StampWorker, check_outputs

POS_ORDER = ["tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br"]
OUT_DIR_NAME = "anh_da_dong_dau"
NO_PRESET = "— Tùy chỉnh —"
_POS_KEYS = ("text_pos", "text_x", "text_y", "logo_pos", "logo_x", "logo_y")


def _card(title: str = "") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame(objectName="card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    if title:
        lbl = QLabel(title)
        lbl.setProperty("role", "section")
        lay.addWidget(lbl)
    return frame, lay


def _muted(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "muted")
    lbl.setWordWrap(True)
    return lbl


def _style_color_button(btn: QPushButton, color: str) -> None:
    btn.setText(color.upper())
    text_color = "#0F172A" if QColor(color).lightness() > 140 else "#FFFFFF"
    btn.setStyleSheet(f"QPushButton {{ background: {color}; color: {text_color}; }}")


class StampPage(QWidget):
    """Giao diện đóng dấu. Tự động nhớ cấu hình và vị trí đóng dấu."""

    toast = Signal(str)

    def __init__(self, default_folder, settings: SettingsStore | None = None):
        super().__init__()
        self._default_folder = default_folder
        self.settings = settings
        self.folder = ""
        self.worker: StampWorker | None = None
        self._base_path = ""
        self._base_img: QImage | None = None
        self._scaled_cache: tuple[str, int, int, QImage | None] = ("", 0, 0, None)
        self._logo_cache: tuple[str, QImage | None] = ("", None)
        self._current_logo = ""
        self.custom_fonts: list[str] = []
        # Vị trí tự do (tỷ lệ 0..1, góc trên-trái) cho chữ và logo
        self.free = {"text": (0.25, 0.80), "logo": (0.80, 0.80)}
        # Vị trí chung cho cả lô (dùng khi ảnh không có vị trí riêng)
        self._global_pos: dict = {
            "text_pos": "bc", "text_x": 0.25, "text_y": 0.80,
            "logo_pos": "br", "logo_x": 0.80, "logo_y": 0.80,
        }
        # Vị trí riêng từng ảnh: đường dẫn -> dict vị trí
        self.overrides: dict[str, dict] = {}
        self._restoring = False
        self._loading_item = False
        self._geom: dict | None = None      # thông tin hình xem trước: để đổi tọa độ chuột
        self._drag: tuple | None = None     # (tên, dx, dy) khi đang kéo
        self._hover_name: str | None = None

        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(80)
        self.preview_timer.timeout.connect(self._render_preview)

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(250)
        self.save_timer.timeout.connect(self.save_state)

        self._build()
        self._connect()
        self._refresh_presets()
        self._restore_state()

    # ------------------------------------------------------------------ giao diện
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        title = QLabel("ĐÓNG DẤU ẢNH")
        title.setProperty("role", "title")
        v.addWidget(title)
        v.addWidget(_muted("Chữ hoặc logo PNG được đóng lên ảnh, xuất ra tối thiểu 2K, ảnh lớn giữ nguyên cỡ. "
                           "Kéo thả chữ/logo trực tiếp trên ảnh xem trước; mọi thiết lập được tự động ghi nhớ."))
        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._left(), 0)
        body.addWidget(self._right(), 1)
        v.addLayout(body, 1)
        v.addWidget(self._action_bar())

    def _action_bar(self) -> QFrame:
        """Thanh hành động cố định ở đáy trang: luôn nhìn thấy, không phải cuộn tới."""
        bar = QFrame(objectName="card")
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 10, 16, 10)
        h.setSpacing(12)
        self.chk_open_out = QCheckBox("Mở thư mục sau khi xong")
        self.chk_open_out.setChecked(True)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setMinimumWidth(200)
        self.btn_cancel = QPushButton("Hủy", objectName="danger")
        self.btn_cancel.setVisible(False)
        self.btn_run = QPushButton("Đóng dấu ảnh", objectName="primary")
        self.btn_reset = QPushButton("Khôi phục mặc định")
        self.btn_reset.setToolTip("Đưa chữ, màu, vị trí và logo về mẫu mặc định, xóa vị trí riêng từng ảnh")
        self.btn_reset.clicked.connect(self._reset_defaults)
        h.addWidget(self.chk_open_out)
        h.addStretch(1)
        h.addWidget(self.progress, 1)
        h.addWidget(self.btn_cancel)
        h.addWidget(self.btn_reset)
        h.addWidget(self.btn_run)
        return bar

    def _left(self) -> QScrollArea:
        col = QWidget()
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 4, 0)
        v.setSpacing(12)

        # 1 · Ảnh
        f, lay = _card("1 · Ảnh")
        row = QHBoxLayout()
        self.folder_edit = QLineEdit(readOnly=True, placeholderText="Chưa chọn thư mục ảnh")
        self.folder_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_pick = QPushButton("Chọn…")
        self.btn_use_src = QPushButton("Dùng nguồn")
        self.btn_use_src.setToolTip("Dùng thư mục nguồn của trang Đổi tên")
        row.addWidget(self.folder_edit, 1)
        row.addWidget(self.btn_pick)
        row.addWidget(self.btn_use_src)
        lay.addLayout(row)
        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.file_list.setMinimumHeight(150)
        lay.addWidget(self.file_list)
        row2 = QHBoxLayout()
        self.btn_all = QPushButton("Chọn tất cả")
        self.btn_none = QPushButton("Bỏ chọn")
        self.count_label = _muted("Chưa có ảnh nào")
        row2.addWidget(self.count_label, 1)
        row2.addWidget(self.btn_all)
        row2.addWidget(self.btn_none)
        lay.addLayout(row2)
        v.addWidget(f)

        # 2 · Chữ
        f, lay = _card("2 · Chữ và kiểu chữ")
        prow = QHBoxLayout()
        self.preset_combo = QComboBox()
        self.btn_save_preset = QPushButton("Lưu mẫu…")
        self.btn_del_preset = QPushButton("Xóa")
        prow.addWidget(self.preset_combo, 1)
        prow.addWidget(self.btn_save_preset)
        prow.addWidget(self.btn_del_preset)
        lay.addLayout(prow)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText("Nhập chữ cần đóng dấu (có thể nhiều dòng)")
        self.text_edit.setFixedHeight(74)
        lay.addWidget(self.text_edit)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.font_combo = QComboBox()
        self.font_combo.setMaxVisibleItems(20)
        self._refresh_fonts()
        self.btn_add_font = QPushButton("Thêm…")
        self.btn_add_font.setToolTip("Nạp thêm phông từ file .ttf / .otf của bạn")
        font_row = QHBoxLayout()
        font_row.addWidget(self.font_combo, 1)
        font_row.addWidget(self.btn_add_font)
        self.font_pct = self._dspin(0.5, 30, 0.5, 4.0)
        self.fill_combo = QComboBox()
        self.fill_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for key, label in stamp.FILLS.items():
            self.fill_combo.addItem(label, key)
        self.color_btn = QPushButton()
        self.text_opacity = IntBox(); self.text_opacity.setRange(0, 100); self.text_opacity.setSuffix(" %")
        self.margin_pct = self._dspin(0, 20, 0.5, 3.0)
        form.addRow("Phông:", font_row)
        form.addRow("Cỡ chữ (%):", self.font_pct)
        form.addRow("Kiểu chữ:", self.fill_combo)
        form.addRow("Màu chữ:", self.color_btn)
        form.addRow("Độ mờ chữ:", self.text_opacity)
        form.addRow("Lề (%):", self.margin_pct)
        lay.addLayout(form)
        self.bold = QCheckBox("In đậm"); self.bold.setChecked(True)
        self.shadow = QCheckBox("Đổ bóng (chữ đặc)"); self.shadow.setChecked(True)
        lay.addWidget(self.bold)
        lay.addWidget(self.shadow)
        v.addWidget(f)

        # 3 · Viền
        f, lay = _card("3 · Viền chữ")
        self.outline = QCheckBox("Có viền")
        self.outline.setChecked(True)
        self.outline_btn = QPushButton()
        self.outline_pct = self._dspin(0.05, 2.0, 0.05, 0.20)
        form = QFormLayout()
        form.addRow("Màu viền:", self.outline_btn)
        form.addRow("Độ dày viền:", self.outline_pct)
        lay.addWidget(self.outline)
        lay.addLayout(form)
        lay.addWidget(_muted("Bấm nút màu để mở bảng chọn màu (có thể pha màu tùy ý với Define Custom Colors)."))
        v.addWidget(f)

        # 4 · Nền sau chữ
        f, lay = _card("4 · Nền sau chữ")
        self.box = QCheckBox("Đặt chữ trên một nền màu")
        self.box_btn = QPushButton()
        self.box_opacity = IntBox(); self.box_opacity.setRange(0, 100); self.box_opacity.setSuffix(" %")
        self.box_opacity.setValue(85)
        self.box_pad = self._dspin(0, 10, 0.2, 1.2)
        form = QFormLayout()
        form.addRow("Màu nền:", self.box_btn)
        form.addRow("Độ mờ nền:", self.box_opacity)
        form.addRow("Khoảng đệm:", self.box_pad)
        lay.addWidget(self.box)
        lay.addLayout(form)
        v.addWidget(f)

        # 5 · Vị trí chữ & Nhớ vị trí riêng
        f, lay = _card("5 · Vị trí chữ")
        pos_w, self.text_pos_btns = self._pos_grid()
        lay.addWidget(pos_w)
        lay.addWidget(_muted("Chọn một vị trí cố định, hoặc chọn “Tự do” rồi kéo chữ trên ảnh xem trước."))
        v.addWidget(f)

        # 5b · Vị trí riêng từng ảnh
        f, lay = _card("5b · Nhớ vị trí riêng từng ảnh")
        self.chk_per_image = QCheckBox("Tự nhớ vị trí riêng khi kéo/chỉnh từng ảnh")
        self.override_count = _muted("Chưa ảnh nào có vị trí riêng")
        lay.addWidget(self.chk_per_image)
        lay.addWidget(self.override_count)
        self.btn_pin_one = QPushButton("Lưu vị trí riêng cho ảnh này")
        self.btn_apply_pos = QPushButton("Áp vị trí này cho các ảnh đã chọn")
        row_clear = QHBoxLayout()
        self.btn_clear_one = QPushButton("Xóa ảnh này")
        self.btn_clear_all = QPushButton("Xóa tất cả")
        row_clear.addWidget(self.btn_clear_one)
        row_clear.addWidget(self.btn_clear_all)
        lay.addWidget(self.btn_pin_one)
        lay.addWidget(self.btn_apply_pos)
        lay.addLayout(row_clear)
        lay.addWidget(_muted("Khi bật tự nhớ (hoặc bấm Lưu), ảnh sẽ giữ vị trí riêng (dấu ✎) kể cả khi chuyển ảnh hoặc mở lại phần mềm."))
        v.addWidget(f)

        # 6 · Logo / ảnh ký PNG
        f, lay = _card("6 · Logo / ảnh ký (PNG)")
        row = QHBoxLayout()
        self.logo_edit = QLineEdit(readOnly=True, placeholderText="Chưa chọn logo")
        self.logo_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_logo = QPushButton("Chọn PNG…")
        self.btn_logo_clear = QPushButton("Bỏ")
        row.addWidget(self.logo_edit, 1)
        row.addWidget(self.btn_logo)
        row.addWidget(self.btn_logo_clear)
        lay.addLayout(row)
        form = QFormLayout()
        self.logo_pct = self._dspin(1, 100, 1, 14.0)
        self.logo_opacity = IntBox(); self.logo_opacity.setRange(0, 100); self.logo_opacity.setSuffix(" %")
        self.logo_opacity.setValue(90)
        form.addRow("Rộng (%):", self.logo_pct)
        form.addRow("Độ mờ:", self.logo_opacity)
        lay.addLayout(form)
        logo_w, self.logo_pos_btns = self._pos_grid()
        lay.addWidget(logo_w)
        v.addWidget(f)

        # Chỉnh sáng/tương phản cho ảnh nền (chữ đóng dấu không bị ảnh hưởng)

        # 7 · Xuất
        f, lay = _card("7 · Xuất")
        row = QHBoxLayout()
        self.out_edit = QLineEdit(readOnly=True, placeholderText="Thư mục đầu ra")
        self.out_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_out = QPushButton("Chọn…")
        row.addWidget(self.out_edit, 1)
        row.addWidget(self.btn_out)
        lay.addLayout(row)
        self.suffix_edit = QLineEdit(placeholderText="Hậu tố tên file (để trống = giữ tên)")
        lay.addWidget(self.suffix_edit)
        v.addWidget(f)
        v.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(col)
        scroll.setFixedWidth(416)
        self.left_scroll = scroll
        for combo in col.findChildren(QComboBox):
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.font_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.font_combo.setMinimumWidth(120)
        return scroll

    def _right(self) -> QFrame:
        f, lay = _card()
        head = QHBoxLayout()
        self.preview_title = QLabel("Xem trước")
        self.preview_title.setProperty("role", "section")
        self.info_label = _muted("")
        head.addWidget(self.preview_title)
        head.addStretch(1)
        head.addWidget(self.info_label)
        lay.addLayout(head)
        self.preview = QLabel("Chọn một ảnh ở danh sách bên trái để xem trước")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(480, 360)
        self.preview.setMouseTracking(True)
        self.preview.installEventFilter(self)
        lay.addWidget(self.preview, 1)
        lay.addWidget(_muted("Bản xem trước là ảnh thu nhỏ, nhưng mọi tỷ lệ vẽ giống hệt bản xuất ra. "
                             "Kéo chữ hoặc logo để đặt vị trí tự do."))
        return f

    def _dspin(self, lo, hi, step, value) -> QDoubleSpinBox:
        s = FloatBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(2)
        s.setValue(value)
        s.setSuffix(" %")
        return s

    def _pos_grid(self):
        w = QWidget()
        g = QGridLayout(w)
        g.setSpacing(4)
        g.setContentsMargins(0, 0, 0, 0)
        group = QButtonGroup(w)
        group.setExclusive(True)
        btns: dict[str, QPushButton] = {}
        for i, key in enumerate(POS_ORDER):
            b = QPushButton("•", objectName="seg")
            b.setCheckable(True)
            b.setToolTip(stamp.POSITIONS[key])
            b.setFixedSize(56, 30)
            group.addButton(b)
            g.addWidget(b, i // 3, i % 3)
            btns[key] = b
        free = QPushButton("Tự do (kéo thả trên ảnh)", objectName="seg")
        free.setCheckable(True)
        free.setToolTip(stamp.POSITIONS["free"])
        group.addButton(free)
        g.addWidget(free, 3, 0, 1, 3)
        btns["free"] = free
        return w, btns

    # ------------------------------------------------------------------ sự kiện
    def _connect(self):
        self.btn_pick.clicked.connect(self._pick_folder)
        self.btn_use_src.clicked.connect(self._use_source)
        self.file_list.currentItemChanged.connect(lambda *_: self._on_current_image_changed())
        self.file_list.itemChanged.connect(lambda *_: self._update_count())
        self.btn_all.clicked.connect(lambda: self._check_all(True))
        self.btn_none.clicked.connect(lambda: self._check_all(False))
        self.preset_combo.activated.connect(self._on_preset)
        self.btn_save_preset.clicked.connect(self._save_preset)
        self.btn_del_preset.clicked.connect(self._delete_preset)
        self.color_btn.clicked.connect(lambda: self._pick_color(self.color_btn, "Màu chữ"))
        self.outline_btn.clicked.connect(lambda: self._pick_color(self.outline_btn, "Màu viền"))
        self.box_btn.clicked.connect(lambda: self._pick_color(self.box_btn, "Màu nền chữ"))
        self.btn_logo.clicked.connect(self._pick_logo)
        self.btn_logo_clear.clicked.connect(self._clear_logo)
        self.btn_out.clicked.connect(self._pick_out)
        self.btn_add_font.clicked.connect(self._add_font)
        self.btn_run.clicked.connect(self.run_stamp)
        self.btn_cancel.clicked.connect(self._cancel)
        self.text_edit.textChanged.connect(self._on_style_edited)
        self.font_combo.currentIndexChanged.connect(lambda *_: self._on_style_edited())
        self.fill_combo.currentIndexChanged.connect(self._on_fill_changed)
        for w in (self.font_pct, self.margin_pct, self.logo_pct, self.outline_pct, self.box_pad):
            w.valueChanged.connect(self._on_style_edited)
        for w in (self.text_opacity, self.logo_opacity, self.box_opacity):
            w.valueChanged.connect(self._on_style_edited)
        for w in (self.bold, self.outline, self.shadow, self.box):
            w.toggled.connect(self._on_style_edited)
        for b in list(self.text_pos_btns.values()) + list(self.logo_pos_btns.values()):
            b.clicked.connect(self._on_position_button_clicked)

        self.chk_per_image.toggled.connect(lambda *_: self._schedule_save())
        self.btn_pin_one.clicked.connect(self._pin_current)
        self.btn_apply_pos.clicked.connect(self._apply_pos_to_checked)
        self.btn_clear_one.clicked.connect(self._clear_current_override)
        self.btn_clear_all.clicked.connect(self._clear_all_overrides)

        self.suffix_edit.textChanged.connect(lambda *_: self._schedule_save())
        self.chk_open_out.toggled.connect(lambda *_: self._schedule_save())

    def _on_style_edited(self, *_):
        self.schedule_preview()
        self._schedule_save()

    def _on_position_button_clicked(self, *_):
        self._commit_position()
        self.schedule_preview()
        self._schedule_save()

    def _on_fill_changed(self, *_):
        # Chữ trong suốt cần viền để nhìn thấy; tự bật viền khi chọn kiểu này.
        if self.fill_combo.currentData() == "hollow":
            self.outline.setChecked(True)
        self._on_style_edited()

    # ------------------------------------------------------------------ mẫu đóng dấu & lưu trạng thái
    def _custom_presets(self) -> dict[str, dict]:
        if not self.settings:
            return {}
        data = self.settings.get("stamp_presets", {})
        return dict(data) if isinstance(data, dict) else {}

    def _refresh_presets(self, select: str = NO_PRESET):
        custom = self._custom_presets()
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem(NO_PRESET, "")
        for name in stamp.PRESETS:
            self.preset_combo.addItem(name, name)
        for name in custom:
            self.preset_combo.addItem(f"★ {name}", name)
        idx = self.preset_combo.findData(select)
        self.preset_combo.setCurrentIndex(max(idx, 0))
        self.preset_combo.blockSignals(False)
        cur = self.preset_combo.currentData()
        self.btn_del_preset.setEnabled(bool(cur) and cur in custom)

    def _on_preset(self, index: int):
        name = self.preset_combo.itemData(index)
        custom = self._custom_presets()
        self.btn_del_preset.setEnabled(bool(name) and name in custom)
        if name:
            self.apply_preset(name)

    def _save_preset(self):
        if not self.settings:
            return
        name, ok = QInputDialog.getText(self, "Lưu mẫu đóng dấu", "Tên mẫu:")
        name = name.strip()
        if not ok or not name:
            return
        if name in stamp.PRESETS:
            self.toast.emit("Tên này trùng với mẫu có sẵn, hãy đặt tên khác.")
            return
        presets = self._custom_presets()
        presets[name] = stamp.config_to_dict(self.collect_global_config())
        self.settings.set("stamp_presets", presets)
        self._refresh_presets(select=name)
        self._schedule_save()
        self.toast.emit(f"Đã lưu mẫu đóng dấu “{name}”.")

    def _delete_preset(self):
        if not self.settings:
            return
        name = self.preset_combo.currentData()
        presets = self._custom_presets()
        if not name or name not in presets:
            return
        if QMessageBox.question(self, "Xóa mẫu", f"Xóa mẫu “{name}”?") != QMessageBox.StandardButton.Yes:
            return
        del presets[name]
        self.settings.set("stamp_presets", presets)
        self._refresh_presets()
        self._schedule_save()

    def apply_preset(self, name: str):
        custom = self._custom_presets()
        if name in custom:
            data = custom[name]
            is_custom = True
        else:
            data = stamp.PRESETS.get(name, {})
            is_custom = False
        idx = self.preset_combo.findData(name)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.btn_del_preset.setEnabled(is_custom)
        base = stamp.config_to_dict(stamp.StampConfig())
        base.update(data)
        cfg = stamp.config_from_dict(base)
        self._apply_config(cfg, preserve_existing_logo=not is_custom)
        self.schedule_preview()
        self._schedule_save()

    def _apply_config(self, cfg: stamp.StampConfig, preserve_existing_logo: bool = False):
        self._restoring = True
        try:
            self.text_edit.setPlainText(cfg.text)
            self._select_font(cfg.font_family)
            self.font_pct.setValue(cfg.font_pct)
            self.bold.setChecked(cfg.bold)
            _style_color_button(self.color_btn, cfg.color)
            self.fill_combo.setCurrentIndex(max(self.fill_combo.findData(cfg.fill), 0))
            self.outline.setChecked(cfg.outline)
            _style_color_button(self.outline_btn, cfg.outline_color)
            self.outline_pct.setValue(cfg.outline_pct)
            self.shadow.setChecked(cfg.shadow)
            self.text_opacity.setValue(cfg.text_opacity)
            self.margin_pct.setValue(cfg.margin_pct)
            self.box.setChecked(cfg.box)
            _style_color_button(self.box_btn, cfg.box_color)
            self.box_opacity.setValue(cfg.box_opacity)
            self.box_pad.setValue(cfg.box_pad_pct)
            self.logo_pct.setValue(cfg.logo_pct)
            self.logo_opacity.setValue(cfg.logo_opacity)
            self._set_pos_ui(cfg.text_pos, cfg.text_x, cfg.text_y, cfg.logo_pos, cfg.logo_x, cfg.logo_y)
            self._global_pos = {
                "text_pos": cfg.text_pos, "text_x": cfg.text_x, "text_y": cfg.text_y,
                "logo_pos": cfg.logo_pos, "logo_x": cfg.logo_x, "logo_y": cfg.logo_y,
            }
            if cfg.logo_path:
                self._set_logo(cfg.logo_path)
            elif not preserve_existing_logo:
                self._current_logo = ""
                self.logo_edit.clear()
        finally:
            self._restoring = False

    def _set_pos_ui(self, text_pos: str, tx: float, ty: float,
                    logo_pos: str, lx: float, ly: float):
        if text_pos in self.text_pos_btns:
            self.text_pos_btns[text_pos].setChecked(True)
        if logo_pos in self.logo_pos_btns:
            self.logo_pos_btns[logo_pos].setChecked(True)
        self.free["text"] = (tx, ty)
        self.free["logo"] = (lx, ly)

    def _reset_defaults(self):
        """Khôi phục cấu hình mặc định (mẫu đầu tiên) và xóa vị trí riêng từng ảnh."""
        self.overrides.clear()
        self.apply_preset(next(iter(stamp.PRESETS)))
        self._refresh_all_items()
        self._schedule_save()
        self.toast.emit("Đã khôi phục cấu hình mặc định.")

    def _schedule_save(self):
        if self._restoring or self._loading_item or not self.settings:
            return
        self.save_timer.start()

    def save_state(self):
        if self._restoring or not self.settings:
            return
        # Chỉ giữ lại đường dẫn ảnh và phông còn tồn tại để file settings gọn nhẹ.
        valid_overrides = {p: pos for p, pos in self.overrides.items() if os.path.isfile(p)}
        self.overrides = valid_overrides
        self.custom_fonts = [p for p in self.custom_fonts if os.path.isfile(p)]
        state = {
            "config": stamp.config_to_dict(self.collect_global_config()),
            "preset": self.preset_combo.currentData() or "",
            "folder": self.folder,
            "out_dir": self.out_edit.text(),
            "suffix": self.suffix_edit.text(),
            "open_out": self.chk_open_out.isChecked(),
            "per_image_auto": self.chk_per_image.isChecked(),
            "custom_fonts": self.custom_fonts,
            "overrides": valid_overrides,
        }
        self.settings.set("stamp", state)

    def _restore_state(self):
        state = self.settings.get("stamp", None) if self.settings else None
        if not isinstance(state, dict) or "config" not in state:
            self.apply_preset(next(iter(stamp.PRESETS)))
            return
        self._restoring = True
        try:
            saved_fonts = state.get("custom_fonts", [])
            if isinstance(saved_fonts, list):
                reloaded = []
                for fp in saved_fonts:
                    if isinstance(fp, str) and os.path.isfile(fp):
                        if QFontDatabase.addApplicationFont(fp) >= 0:
                            reloaded.append(fp)
                self.custom_fonts = reloaded
                if reloaded:
                    self._refresh_fonts()

            cfg = stamp.config_from_dict(state["config"])
            self._apply_config(cfg, preserve_existing_logo=False)

            preset = state.get("preset", "")
            if preset:
                idx = self.preset_combo.findData(preset)
                if idx >= 0:
                    self.preset_combo.setCurrentIndex(idx)
                    self.btn_del_preset.setEnabled(preset in self._custom_presets())

            self.suffix_edit.setText(str(state.get("suffix", "")))
            self.chk_open_out.setChecked(bool(state.get("open_out", True)))
            self.chk_per_image.setChecked(bool(state.get("per_image_auto", False)))

            raw_ov = state.get("overrides", {})
            if isinstance(raw_ov, dict):
                self.overrides = {
                    p: {k: v for k, v in d.items() if k in _POS_KEYS}
                    for p, d in raw_ov.items()
                    if isinstance(p, str) and isinstance(d, dict) and os.path.isfile(p)
                }

            saved_folder = state.get("folder", "")
            saved_out = state.get("out_dir", "")
            if isinstance(saved_folder, str) and os.path.isdir(saved_folder):
                self.set_folder(saved_folder, out_dir=saved_out if isinstance(saved_out, str) else "")
            elif isinstance(saved_out, str) and saved_out:
                self.out_edit.setText(saved_out)
            self._update_override_count()
        finally:
            self._restoring = False

    # ------------------------------------------------------------------ vị trí riêng từng ảnh
    def _current_pos_dict(self) -> dict:
        text_pos = next((k for k, b in self.text_pos_btns.items() if b.isChecked()), "bc")
        logo_pos = next((k for k, b in self.logo_pos_btns.items() if b.isChecked()), "br")
        tx, ty = self.free["text"]
        lx, ly = self.free["logo"]
        return {
            "text_pos": text_pos, "text_x": tx, "text_y": ty,
            "logo_pos": logo_pos, "logo_x": lx, "logo_y": ly,
        }

    def _commit_position(self):
        """Lưu vị trí đang chỉnh vào ảnh hiện tại (nếu bật nhớ riêng/đã có riêng) hoặc vào vị trí chung."""
        if self._restoring or self._loading_item:
            return
        pos_data = self._current_pos_dict()
        path = self._current_path()
        if path and (self.chk_per_image.isChecked() or path in self.overrides):
            self.overrides[path] = pos_data
            self._refresh_item(self.file_list.currentItem())
            self._update_override_count()
        else:
            self._global_pos = pos_data

    def _on_current_image_changed(self):
        path = self._current_path()
        pos = self.overrides.get(path, self._global_pos) if path else self._global_pos
        self._loading_item = True
        try:
            self._set_pos_ui(
                pos.get("text_pos", "bc"), pos.get("text_x", 0.25), pos.get("text_y", 0.80),
                pos.get("logo_pos", "br"), pos.get("logo_x", 0.80), pos.get("logo_y", 0.80),
            )
        finally:
            self._loading_item = False
        self.schedule_preview()

    def _refresh_item(self, item):
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        name = os.path.basename(path)
        tags = ""
        if path in self.overrides:
            tags += "    ✎ vị trí riêng"
        item.setText(name + tags)

    def _refresh_all_items(self):
        for i in range(self.file_list.count()):
            self._refresh_item(self.file_list.item(i))
        self._update_override_count()

    def _update_override_count(self):
        n = sum(1 for p in self.overrides if os.path.isfile(p))
        self.override_count.setText(f"{n} ảnh có vị trí riêng" if n else "Chưa ảnh nào có vị trí riêng")

    def _pin_current(self):
        path = self._current_path()
        if not path:
            self.toast.emit("Hãy chọn một ảnh trong danh sách trước.")
            return
        self.overrides[path] = self._current_pos_dict()
        self._refresh_item(self.file_list.currentItem())
        self._update_override_count()
        self.save_state()
        self.toast.emit(f"Đã lưu vị trí riêng cho “{os.path.basename(path)}”.")

    def _apply_pos_to_checked(self):
        files = self.checked_files()
        if not files:
            self.toast.emit("Hãy chọn ít nhất một ảnh để áp vị trí.")
            return
        pos_data = self._current_pos_dict()
        for f in files:
            self.overrides[f] = dict(pos_data)
        self._refresh_all_items()
        self.save_state()
        self.toast.emit(f"Đã áp vị trí hiện tại cho {len(files)} ảnh.")

    def _clear_current_override(self):
        path = self._current_path()
        if path in self.overrides:
            del self.overrides[path]
            self._refresh_item(self.file_list.currentItem())
            self._update_override_count()
            self._on_current_image_changed()
            self.save_state()

    def _clear_all_overrides(self):
        if not self.overrides:
            return
        self.overrides.clear()
        self._refresh_all_items()
        self._on_current_image_changed()
        self.save_state()

    # ------------------------------------------------------------------ điều khiển chữ/màu/logo/thư mục
    def _pick_color(self, btn: QPushButton, title: str):
        current = QColor(btn.text() or "#FFFFFF")
        color = QColorDialog.getColor(current, self, f"Chọn {title.lower()}")
        if color.isValid():
            _style_color_button(btn, color.name())
            self._on_style_edited()

    def _refresh_fonts(self, select: str = "Be Vietnam Pro"):
        """Nạp lại danh sách phông (gồm cả phông đã thêm từ file) và chọn phông cần thiết."""
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        for family in sorted(QFontDatabase.families(), key=str.lower):
            self.font_combo.addItem(family, family)
        self.font_combo.blockSignals(False)
        self._select_font(select)

    def _select_font(self, family: str):
        if self.font_combo.findData(family) < 0 and family in QFontDatabase.families():
            self.font_combo.blockSignals(True)
            self.font_combo.addItem(family, family)
            self.font_combo.blockSignals(False)
        idx = self.font_combo.findData(family)
        if idx >= 0:
            self.font_combo.setCurrentIndex(idx)

    def _add_font(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file phông", "", "Phông chữ (*.ttf *.otf)")
        if not path:
            return
        fid = QFontDatabase.addApplicationFont(path)
        families = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if not families:
            self.toast.emit("Không nạp được file phông này.")
            return
        if path not in self.custom_fonts:
            self.custom_fonts.append(path)
        family = max(families, key=len)
        self._refresh_fonts(select=family)
        self._on_style_edited()
        self.toast.emit(f"Đã thêm phông “{family}”.")

    def _pick_logo(self):
        start_dir = os.path.dirname(self._current_logo) if self._current_logo else (self.folder or "")
        path, _ = QFileDialog.getOpenFileName(self, "Chọn logo / ảnh ký (PNG)", start_dir, "PNG (*.png)")
        if path:
            self._set_logo(path)
            self._on_style_edited()

    def _set_logo(self, path: str):
        self.logo_edit.setText(path)
        self._current_logo = path

    def _clear_logo(self):
        self.logo_edit.clear()
        self._current_logo = ""
        self._on_style_edited()

    def _pick_out(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục xuất ảnh", self.out_edit.text())
        if folder:
            self.out_edit.setText(folder)
            self._schedule_save()

    def _use_source(self):
        src = self._default_folder()
        if src and os.path.isdir(src):
            self.set_folder(src)
        else:
            self.toast.emit("Trang Đổi tên chưa có thư mục nguồn.")

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh", self.folder or "")
        if folder:
            self.set_folder(folder)

    def set_folder(self, folder: str, out_dir: str = ""):
        self.folder = os.path.abspath(folder)
        self.folder_edit.setText(self.folder)
        self.file_list.blockSignals(True)
        self.file_list.clear()
        names = sorted(n for n in os.listdir(self.folder)
                       if n.lower().endswith(stamp.IMAGE_EXTS)
                       and os.path.isfile(os.path.join(self.folder, n)))
        for n in names:
            item = QListWidgetItem(n)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, os.path.join(self.folder, n))
            self.file_list.addItem(item)
            self._refresh_item(item)
        self.file_list.blockSignals(False)
        self.out_edit.setText(out_dir or os.path.join(self.folder, OUT_DIR_NAME))
        self._update_count()
        self._update_override_count()
        self._scaled_cache = ("", 0, 0, None)
        if self.file_list.count():
            self.file_list.setCurrentRow(0)
            self._on_current_image_changed()
        else:
            self._base_path, self._base_img = "", None
            self.preview.setText("Thư mục không có ảnh phù hợp")
        self._schedule_save()

    def _check_all(self, on: bool):
        self.file_list.blockSignals(True)
        for i in range(self.file_list.count()):
            self.file_list.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.file_list.blockSignals(False)
        self._update_count()

    def _update_count(self):
        self.count_label.setText(f"Đã chọn {len(self.checked_files())} / {self.file_list.count()} ảnh")

    def checked_files(self) -> list[str]:
        out = []
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return out

    def _current_path(self) -> str:
        item = self.file_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    # ------------------------------------------------------------------ cấu hình
    def _build_config(self, pos: dict) -> stamp.StampConfig:
        return stamp.StampConfig(
            text=self.text_edit.toPlainText(),
            font_family=self.font_combo.currentData() or "Be Vietnam Pro",
            font_pct=self.font_pct.value(),
            bold=self.bold.isChecked(),
            color=self.color_btn.text(),
            fill=self.fill_combo.currentData(),
            outline=self.outline.isChecked(),
            outline_color=self.outline_btn.text(),
            outline_pct=self.outline_pct.value(),
            shadow=self.shadow.isChecked(),
            text_opacity=self.text_opacity.value(),
            text_pos=pos.get("text_pos", "bc"),
            text_x=pos.get("text_x", 0.25),
            text_y=pos.get("text_y", 0.80),
            box=self.box.isChecked(),
            box_color=self.box_btn.text(),
            box_opacity=self.box_opacity.value(),
            box_pad_pct=self.box_pad.value(),
            logo_path=self._current_logo,
            logo_pct=self.logo_pct.value(),
            logo_opacity=self.logo_opacity.value(),
            logo_pos=pos.get("logo_pos", "br"),
            logo_x=pos.get("logo_x", 0.80),
            logo_y=pos.get("logo_y", 0.80),
            margin_pct=self.margin_pct.value(),
        )

    def collect_config(self) -> stamp.StampConfig:
        """Cấu hình hiển thị cho ảnh đang chọn."""
        return self._build_config(self._current_pos_dict())

    def collect_global_config(self) -> stamp.StampConfig:
        """Cấu hình chung cho cả lô (dùng vị trí mặc định nếu ảnh đang chọn có vị trí riêng)."""
        path = self._current_path()
        pos = self._global_pos if (path and path in self.overrides) else self._current_pos_dict()
        return self._build_config(pos)

    # ------------------------------------------------------------------ xem trước
    def schedule_preview(self, *_):
        self.preview_timer.start()

    def _get_scaled_preview(self, path: str, max_w: int, max_h: int) -> QImage | None:
        if path != self._base_path:
            self._base_img = stamp.load_image(path)
            self._base_path = path
            self._scaled_cache = ("", 0, 0, None)
        if self._base_img is None:
            return None
        c_path, c_w, c_h, c_img = self._scaled_cache
        if c_img is None or c_path != path or c_w != max_w or c_h != max_h:
            c_img = self._base_img.scaled(
                max_w, max_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._scaled_cache = (path, max_w, max_h, c_img)
        return c_img

    def _render_preview(self):
        path = self._current_path()
        if not path:
            return
        box = self.preview.size()
        max_w, max_h = max(200, box.width() - 8), max(160, box.height() - 8)
        small = self._get_scaled_preview(path, max_w, max_h)
        if small is None or self._base_img is None:
            self.preview.setText("Không đọc được ảnh này")
            return
        cfg = self.collect_config()
        if cfg.logo_path != self._logo_cache[0]:
            self._logo_cache = (cfg.logo_path, stamp.load_logo(cfg.logo_path))
        logo = self._logo_cache[1]

        w, h = self._base_img.width(), self._base_img.height()
        tag = " · ✎ vị trí riêng" if path in self.overrides else ""
        ow, oh = export_size.target_size(w, h)
        self.info_label.setText(f"Ảnh gốc {w} × {h} px · xuất mặc định: {ow} × {oh} px{tag}")

        out = stamp.render(small, cfg, logo)
        lay = stamp.layout(cfg, small.width(), small.height(), logo)
        pm = QPixmap.fromImage(out)

        active = self._drag[0] if self._drag else self._hover_name
        if active and lay.get(active) is not None:
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pen = QPen(QColor("#3B82F6"), 1.6, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawRect(lay[active].adjusted(-2, -2, 2, 2))
            p.end()

        self.preview.setPixmap(pm)
        self._geom = {
            "ox": (self.preview.width() - pm.width()) / 2,
            "oy": (self.preview.height() - pm.height()) / 2,
            "w": float(small.width()), "h": float(small.height()),
            "rects": {k: v for k, v in lay.items() if v is not None},
        }

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.schedule_preview()

    # ------------------------------------------------------------------ kéo thả trên xem trước
    def eventFilter(self, obj, ev):
        if obj is self.preview and self._geom and self.preview.pixmap() and not self.preview.pixmap().isNull():
            kind = ev.type()
            if kind == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                return self._press(ev.position())
            if kind == QEvent.Type.MouseMove:
                return self._move(ev.position())
            if kind == QEvent.Type.MouseButtonRelease and self._drag:
                self._drag = None
                self.preview.setCursor(QCursor(Qt.CursorShape.OpenHandCursor if self._hover_name else Qt.CursorShape.ArrowCursor))
                self._commit_position()
                self._render_preview()
                self.save_state()
                return True
            if kind == QEvent.Type.Leave and not self._drag and self._hover_name is not None:
                self._hover_name = None
                self._render_preview()
        return super().eventFilter(obj, ev)

    def _to_image(self, pos: QPointF) -> QPointF:
        return QPointF(pos.x() - self._geom["ox"], pos.y() - self._geom["oy"])

    def _hit(self, p: QPointF) -> str | None:
        for name in ("text", "logo"):
            rect = self._geom["rects"].get(name)
            if rect is not None and rect.contains(p):
                return name
        return None

    def _press(self, pos: QPointF) -> bool:
        p = self._to_image(pos)
        name = self._hit(p)
        if name is None:
            return False
        rect = self._geom["rects"][name]
        self._drag = (name, p.x() - rect.x(), p.y() - rect.y())
        self.preview.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
        self._render_preview()
        return True

    def _move(self, pos: QPointF) -> bool:
        p = self._to_image(pos)
        if not self._drag:
            hover = self._hit(p)
            self.preview.setCursor(QCursor(Qt.CursorShape.OpenHandCursor if hover else Qt.CursorShape.ArrowCursor))
            if hover != self._hover_name:
                self._hover_name = hover
                self._render_preview()
            return False
        name, dx, dy = self._drag
        rect = self._geom["rects"][name]
        W, H = self._geom["w"], self._geom["h"]
        nx = min(max(p.x() - dx, 0.0), max(0.0, W - rect.width()))
        ny = min(max(p.y() - dy, 0.0), max(0.0, H - rect.height()))
        self.free[name] = (nx / W, ny / H)
        btns = self.text_pos_btns if name == "text" else self.logo_pos_btns
        btns["free"].setChecked(True)
        self._render_preview()
        return True

    # ------------------------------------------------------------------ xuất hàng loạt
    def run_stamp(self):
        if self.worker and self.worker.isRunning():
            return
        files = self.checked_files()
        if not files:
            self.toast.emit("Hãy chọn ít nhất một ảnh.")
            return
        out_dir = self.out_edit.text()
        if not out_dir:
            self.toast.emit("Hãy chọn thư mục đầu ra.")
            return
        suffix = self.suffix_edit.text().strip()
        if os.path.normcase(os.path.abspath(out_dir)) == os.path.normcase(os.path.abspath(self.folder)) and not suffix:
            QMessageBox.warning(self, "Tránh ghi đè",
                                "Thư mục đầu ra trùng thư mục ảnh gốc và không có hậu tố.\n"
                                "Hãy chọn thư mục khác hoặc thêm hậu tố để không ghi đè ảnh gốc.")
            return
        cfg = self.collect_global_config()
        if not cfg.text.strip() and not cfg.logo_path:
            self.toast.emit("Hãy nhập chữ hoặc chọn logo PNG trước khi đóng dấu.")
            return
        if cfg.logo_path and stamp.load_logo(cfg.logo_path) is None:
            QMessageBox.warning(self, "Không đọc được logo",
                                f"Không mở được file logo:\n{cfg.logo_path}\n\nHãy chọn lại logo hoặc bỏ logo.")
            return
        error, overwrite = check_outputs(files, out_dir, suffix)
        if error:
            QMessageBox.warning(self, "Tránh ghi đè", error)
            return
        chosen = set(files)
        overrides = {f: ov for f, ov in self.overrides.items() if f in chosen}
        extra = f"\nTrong đó {len(overrides)} ảnh dùng vị trí riêng." if overrides else ""
        extra += overwrite
        size = export_size.ask_export_size(self, "Xác nhận đóng dấu",
                                           f"Đóng dấu {len(files)} ảnh và lưu vào:\n{out_dir}{extra}")
        if size is None:
            return
        self.save_state()
        self._last_out = out_dir
        self.worker = StampWorker(files, cfg, out_dir, suffix, overrides=overrides, size=size)
        self.worker.progress.connect(self._on_progress)
        self.worker.current.connect(self._on_current)
        self.worker.completed.connect(self._on_done)
        self._set_busy(True)
        self.worker.start()

    def _set_busy(self, busy: bool):
        self.left_scroll.setEnabled(not busy)
        self.progress.setVisible(busy)
        self.progress.setRange(0, 0 if busy else 1)
        self.btn_cancel.setVisible(busy)
        self.btn_run.setEnabled(not busy)

    def _on_progress(self, done: int, total: int):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)

    def _on_current(self, path: str, index: int, total: int):
        self.progress.setTextVisible(True)
        self.progress.setMinimumHeight(22)
        self.progress.setFormat(f"Đang đóng dấu ảnh {index}/{total} · {(index - 1) * 100 // max(total, 1)}% · "
                                f"{os.path.basename(path)}: chèn chữ và logo")

    def _cancel(self):
        if self.worker:
            self.worker.cancel()

    def _on_done(self, results: list):
        self._set_busy(False)
        ok = [r for r in results if r[1]]
        if ok and self.chk_open_out.isChecked() and hasattr(os, "startfile"):
            os.startfile(self._last_out)
        fail = [r for r in results if not r[1] and r[2] != "Đã hủy"]
        cancelled = len(results) - len(ok) - len(fail)
        msg = f"Đã đóng dấu {len(ok)} ảnh"
        if fail:
            msg += f" · lỗi {len(fail)}"
        if cancelled:
            msg += f" · đã hủy {cancelled}"
        if ok:
            msg += f" · lưu tại {self._last_out}"
        self.progress.setVisible(True)               # giữ lại kết quả trên thanh dưới
        self.progress.setRange(0, max(len(results), 1))
        self.progress.setValue(len(ok))
        self.progress.setTextVisible(True)
        self.progress.setMinimumHeight(22)
        self.progress.setFormat(msg)
        self.progress.setToolTip(msg + "\nGiữ chất lượng cao (JPEG 100), ảnh gốc không bị thay đổi.")
        self.toast.emit(msg)
        if fail:
            lines = [f"• {name}: {why}" for name, _, why in fail[:12]]
            QMessageBox.warning(self, "Một số ảnh lỗi", "\n".join(lines))
        self.worker = None
