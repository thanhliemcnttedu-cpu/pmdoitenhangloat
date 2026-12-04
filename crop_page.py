"""Trang "Crop ảnh": đưa cả thư mục về cùng một tỷ lệ.

- Khung cắt mặc định ở giữa ảnh, để không cắt lệch vào chủ thể.
- Kéo khung để chọn vùng; lăn chuột hoặc kéo thanh zoom để phóng to / thu nhỏ khung.
- Chọn tỷ lệ có sẵn (vuông, dọc/ngang 3:4, 4:3, 9:16, 16:9, 16:10) hoặc tự nhập a:b.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

import crop
import stamp
from store import SettingsStore
from widgets import IntBox
from adjust import apply_adjust
from adjust_flow import AdjustFlow
from adjust_panel import AdjustPanel
import export_size
from workers import CropWorker, check_outputs

OUT_DIR_NAME = "anh_da_crop"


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


class CropPage(QWidget):
    toast = Signal(str)

    def __init__(self, default_folder, settings: SettingsStore | None = None):
        super().__init__()
        self._default_folder = default_folder
        self.settings = settings
        self.folder = ""
        self.worker: CropWorker | None = None
        self.cx, self.cy, self.zoom = 0.5, 0.5, 1.0
        # Vùng cắt riêng từng ảnh: đường dẫn -> (cx, cy, zoom). Ảnh không có mục này dùng mặc định.
        self.regions: dict[str, tuple[float, float, float]] = {}
        self._loading = False
        self._restoring = False
        self._base_path = ""
        self._base_img = None
        self._scaled_cache: tuple[str, int, int, object] = ("", 0, 0, None)
        self._geom: dict | None = None
        self._drag = None  # (dx, dy) khi đang kéo khung

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self._render)

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(250)
        self.save_timer.timeout.connect(self.save_state)

        self._build()
        self._connect()
        self._restore_state()

    # ---------------------------------------------------------------- giao diện
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        title = QLabel("CROP ẢNH VỀ CÙNG TỶ LỆ")
        title.setProperty("role", "title")
        v.addWidget(title)
        v.addWidget(_muted("Chọn tỷ lệ, kéo khung và zoom để chọn vùng cắt. Cả thư mục được cắt theo cùng khung tương đối, "
                           "nên ảnh dọc, ngang, vuông đều ra đúng tỷ lệ."))
        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._left(), 0)
        body.addWidget(self._right(), 1)
        v.addLayout(body, 1)
        v.addWidget(self._action_bar())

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
        self.file_list.setMinimumHeight(140)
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

        # 2 · Tỷ lệ
        f, lay = _card("2 · Tỷ lệ khung")
        self.mode_combo = QComboBox()
        self.mode_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.mode_combo.addItem("Cắt theo khung (có thể mất mép)", "crop")
        self.mode_combo.addItem("Vừa trọn ảnh, thêm nền (không mất chữ)", "fit")
        lay.addWidget(QLabel("Cách đưa về tỷ lệ:"))
        lay.addWidget(self.mode_combo)
        self.fill_combo = QComboBox()
        self.fill_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.fill_combo.addItem("Nền trắng", "#FFFFFF")
        self.fill_combo.addItem("Nền đen", "#000000")
        self.fill_combo.setVisible(False)
        lay.addWidget(self.fill_combo)
        self.ratio_combo = QComboBox()
        self.ratio_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for key, (label, _, _) in crop.RATIOS.items():
            self.ratio_combo.addItem(label, key)
        lay.addWidget(self.ratio_combo)
        self.custom_row = QWidget()
        row = QHBoxLayout(self.custom_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.custom_a = IntBox()
        self.custom_a.setRange(1, 999)
        self.custom_a.setValue(5)
        self.custom_b = IntBox()
        self.custom_b.setRange(1, 999)
        self.custom_b.setValue(4)
        row.addWidget(QLabel("Tỷ lệ a : b →"))
        row.addWidget(self.custom_a)
        row.addWidget(QLabel(":"))
        row.addWidget(self.custom_b)
        row.addStretch(1)
        lay.addWidget(self.custom_row)
        self.flip = QCheckBox("Đảo chiều (dọc ↔ ngang)")
        lay.addWidget(self.flip)
        v.addWidget(f)

        # 3 · Zoom và vị trí
        f, lay = _card("3 · Zoom và vị trí")
        row = QHBoxLayout()
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(100, 400)
        self.zoom_slider.setValue(100)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setMinimumWidth(48)
        row.addWidget(self.zoom_slider, 1)
        row.addWidget(self.zoom_label)
        lay.addLayout(row)
        self.btn_center = QPushButton("Đưa khung về giữa")
        lay.addWidget(self.btn_center)
        lay.addWidget(_muted("100% = khung lớn nhất giữ được tỷ lệ. Lớn hơn = khung nhỏ hơn, cắt sát chủ thể hơn."))
        v.addWidget(f)

        # 3b · Vùng riêng từng ảnh
        f, lay = _card("3b · Vùng cắt riêng từng ảnh")
        self.region_count = _muted("Chưa ảnh nào có vùng riêng")
        lay.addWidget(self.region_count)
        self.btn_apply_all = QPushButton("Áp vùng này cho các ảnh đã chọn")
        self.btn_clear_one = QPushButton("Xóa vùng riêng của ảnh này")
        self.btn_clear_all = QPushButton("Xóa tất cả vùng riêng")
        lay.addWidget(self.btn_apply_all)
        lay.addWidget(self.btn_clear_one)
        lay.addWidget(self.btn_clear_all)
        lay.addWidget(_muted("Kéo khung hoặc zoom trên một ảnh là tự lưu vùng cho ảnh đó. "
                             "Ảnh có vùng riêng có dấu ✎ trong danh sách. Bấm Cắt sẽ cắt từng ảnh theo vùng của nó."))
        v.addWidget(f)

        # Chỉnh sáng/tương phản (đặc biệt cho ảnh tối)
        self.adjust_panel = AdjustPanel()
        self.adjust_flow = AdjustFlow(self.adjust_panel, settings=self.settings, key="crop_adjust")
        self.adjust_panel.changed.connect(self._on_adjust_edit)
        self.adjust_panel.copy_clicked.connect(self._copy_adjust)
        self.adjust_panel.paste_clicked.connect(self._paste_adjust)
        self.adjust_panel.clear_clicked.connect(self._clear_adjust)
        v.addWidget(self.adjust_panel)

        # 4 · Xuất
        f, lay = _card("4 · Xuất")
        row = QHBoxLayout()
        self.out_edit = QLineEdit(readOnly=True, placeholderText="Thư mục đầu ra")
        self.out_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_out = QPushButton("Chọn…")
        row.addWidget(self.out_edit, 1)
        row.addWidget(self.btn_out)
        lay.addLayout(row)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.suffix_edit = QLineEdit(placeholderText="Để trống = giữ tên")
        self.out_width = IntBox()
        self.out_width.setRange(0, 10000)
        self.out_width.setSpecialValueText("Không đặt")
        self.out_width.setSuffix(" px")
        form.addRow("Hậu tố tên:", self.suffix_edit)
        form.addRow("Chiều rộng:", self.out_width)
        lay.addLayout(form)
        lay.addWidget(_muted("Ảnh xuất tối thiểu 2K, ảnh lớn hơn giữ nguyên pixel; khi bấm Cắt ảnh có thể đổi sang 2K, Full HD, 3K. "
                             "Đặt chiều rộng nếu muốn có thêm lựa chọn xuất đúng chiều rộng đó."))
        v.addWidget(f)
        v.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(col)
        scroll.setFixedWidth(404)
        for combo in col.findChildren(QComboBox):
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.left_scroll = scroll
        return scroll

    def _right(self) -> QFrame:
        f, lay = _card()
        self.preview_title = QLabel("Xem trước khung cắt")
        self.preview_title.setProperty("role", "section")
        lay.addWidget(self.preview_title)
        self.info_label = QLabel("")
        self.info_label.setProperty("role", "section")
        lay.addWidget(self.info_label)
        self.preview = QLabel("Chọn một ảnh ở danh sách bên trái để xem trước")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(480, 360)
        self.preview.setMouseTracking(True)
        self.preview.installEventFilter(self)
        lay.addWidget(self.preview, 1)
        lay.addWidget(_muted("Kéo khung để chọn vùng cắt · lăn chuột để zoom · bấm ngoài khung để dời khung tới đó."))
        return f

    def _action_bar(self) -> QFrame:
        bar = QFrame(objectName="card")
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 10, 16, 10)
        h.setSpacing(12)
        self.chk_open = QCheckBox("Mở thư mục sau khi xong")
        self.chk_open.setChecked(True)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setMinimumWidth(200)
        self.btn_cancel = QPushButton("Hủy", objectName="danger")
        self.btn_cancel.setVisible(False)
        self.btn_run = QPushButton("Cắt ảnh", objectName="primary")
        h.addWidget(self.chk_open)
        h.addStretch(1)
        h.addWidget(self.progress, 1)
        h.addWidget(self.btn_cancel)
        h.addWidget(self.btn_run)
        return bar

    # ---------------------------------------------------------------- sự kiện
    def _connect(self):
        self.btn_pick.clicked.connect(self._pick_folder)
        self.btn_use_src.clicked.connect(self._use_source)
        self.file_list.currentItemChanged.connect(lambda *_: self._load_current())
        self.file_list.itemChanged.connect(lambda *_: self._update_count())
        self.btn_all.clicked.connect(lambda: self._check_all(True))
        self.btn_none.clicked.connect(lambda: self._check_all(False))
        self.ratio_combo.currentIndexChanged.connect(self._ratio_changed)
        self.custom_a.valueChanged.connect(self._on_option_changed)
        self.custom_b.valueChanged.connect(self._on_option_changed)
        self.flip.toggled.connect(self._on_option_changed)
        self.zoom_slider.valueChanged.connect(self._zoom_slider_changed)
        self.btn_center.clicked.connect(self._center)
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.fill_combo.currentIndexChanged.connect(self._on_option_changed)
        self.btn_apply_all.clicked.connect(self._apply_to_checked)
        self.btn_clear_one.clicked.connect(self._clear_current)
        self.btn_clear_all.clicked.connect(self._clear_all)
        self.btn_out.clicked.connect(self._pick_out)
        self.suffix_edit.textChanged.connect(lambda *_: self._schedule_save())
        self.out_width.valueChanged.connect(lambda *_: self._schedule_save())
        self.chk_open.toggled.connect(lambda *_: self._schedule_save())
        self.btn_run.clicked.connect(self.run_crop)
        self.btn_cancel.clicked.connect(self._cancel)
        self._update_custom_visibility()

    def _on_option_changed(self, *_):
        self.schedule()
        self._schedule_save()

    def _schedule_save(self):
        if self._restoring or self._loading or not self.settings:
            return
        self.save_timer.start()

    def save_state(self):
        if self._restoring or not self.settings:
            return
        valid_regions = {p: list(r) for p, r in self.regions.items() if os.path.isfile(p)}
        self.regions = {p: tuple(r) for p, r in valid_regions.items()}
        state = {
            "folder": self.folder,
            "out_dir": self.out_edit.text(),
            "suffix": self.suffix_edit.text(),
            "out_width": self.out_width.value(),
            "open_out": self.chk_open.isChecked(),
            "mode": self.mode_combo.currentData(),
            "fill": self.fill_combo.currentData(),
            "ratio": self.ratio_combo.currentData(),
            "custom_a": self.custom_a.value(),
            "custom_b": self.custom_b.value(),
            "flip": self.flip.isChecked(),
            "cx": self.cx,
            "cy": self.cy,
            "zoom": self.zoom,
            "regions": valid_regions,
        }
        self.settings.set("crop", state)

    def _restore_state(self):
        state = self.settings.get("crop", None) if self.settings else None
        if not isinstance(state, dict):
            return
        self._restoring = True
        try:
            for combo, key in ((self.mode_combo, "mode"), (self.fill_combo, "fill"), (self.ratio_combo, "ratio")):
                idx = combo.findData(state.get(key))
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            self._update_custom_visibility()
            self._mode_changed()
            if isinstance(state.get("custom_a"), int):
                self.custom_a.setValue(state["custom_a"])
            if isinstance(state.get("custom_b"), int):
                self.custom_b.setValue(state["custom_b"])
            self.flip.setChecked(bool(state.get("flip", False)))
            if isinstance(state.get("out_width"), int):
                self.out_width.setValue(state["out_width"])
            self.suffix_edit.setText(str(state.get("suffix", "")))
            self.chk_open.setChecked(bool(state.get("open_out", True)))
            raw_reg = state.get("regions", {})
            if isinstance(raw_reg, dict):
                self.regions = {
                    p: (float(r[0]), float(r[1]), float(r[2]))
                    for p, r in raw_reg.items()
                    if isinstance(p, str) and isinstance(r, (list, tuple)) and len(r) == 3 and os.path.isfile(p)
                }
            saved_folder = state.get("folder", "")
            saved_out = state.get("out_dir", "")
            if isinstance(saved_folder, str) and os.path.isdir(saved_folder):
                self.set_folder(saved_folder, out_dir=saved_out if isinstance(saved_out, str) else "")
            elif isinstance(saved_out, str) and saved_out:
                self.out_edit.setText(saved_out)
        finally:
            self._restoring = False

    def _is_fit(self) -> bool:
        return self.mode_combo.currentData() == "fit"

    def _mode_changed(self, *_):
        fit = self._is_fit()
        self.fill_combo.setVisible(fit)
        self.btn_center.setEnabled(not fit)
        self.zoom_slider.setEnabled(not fit)
        self.schedule()
        self._schedule_save()

    def _ratio_changed(self, *_):
        self._update_custom_visibility()
        self.schedule()
        self._schedule_save()

    def _update_custom_visibility(self):
        # Chỉ hiện ô a:b khi người dùng chọn "Tùy chỉnh"
        self.custom_row.setVisible(self.ratio_combo.currentData() == "custom")

    def _zoom_slider_changed(self, value: int):
        self.zoom = value / 100
        self.zoom_label.setText(f"{value}%")
        self._remember()
        self.schedule()

    def _set_zoom(self, zoom: float):
        self.zoom = max(crop.ZOOM_MIN, min(crop.ZOOM_MAX, zoom))
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(round(self.zoom * 100))
        self.zoom_slider.blockSignals(False)
        self.zoom_label.setText(f"{round(self.zoom * 100)}%")
        self._remember()
        self.schedule()

    # ---------------------------------------------------------------- vùng riêng từng ảnh
    def _remember(self):
        """Lưu khung hiện tại làm vùng riêng của ảnh đang chọn (không lưu khi đang nạp ảnh)."""
        path = self._current_path()
        if self._loading or not path:
            return
        self.regions[path] = (self.cx, self.cy, self.zoom)
        self._refresh_item(self.file_list.currentItem())
        self._update_region_count()

    def _refresh_item(self, item):
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        name = os.path.basename(path)
        tags = ""
        if path in self.regions:
            tags += "    ✎ vùng riêng"
        if hasattr(self, "adjust_flow") and self.adjust_flow.has(path):
            tags += "    ◐ đã chỉnh sáng"
        item.setText(name + tags)

    # ---------------------------------------------------------- chỉnh sáng theo từng ảnh
    def _on_adjust_edit(self):
        self.adjust_flow.on_edit(self._current_path())
        self._refresh_item(self.file_list.currentItem())
        self.schedule()

    def _copy_adjust(self):
        path = self._current_path()
        if not path:
            self.toast.emit("Hãy chọn một ảnh mẫu trước.")
            return
        had = self.adjust_flow.copy(path)
        self.toast.emit("Đã sao chép chỉnh sửa của ảnh này." if had
                        else "Ảnh này chưa chỉnh; đã sao chép thiết lập hiện tại.")

    def _paste_adjust(self):
        files = self.checked_files()
        if not self.adjust_flow.has_clipboard():
            self.toast.emit("Chưa có chỉnh sửa nào được sao chép.")
            return
        if not files:
            self.toast.emit("Hãy tích chọn các ảnh cần dán chỉnh sửa.")
            return
        n = self.adjust_flow.paste(files)
        self._refresh_all_items()
        self.toast.emit(f"Đã dán chỉnh sửa cho {n} ảnh. Bấm Cắt ảnh để lưu.")

    def _clear_adjust(self):
        path = self._current_path()
        if self.adjust_flow.clear(path):
            self._refresh_item(self.file_list.currentItem())
            self.adjust_flow.on_selection(path)
            self.schedule()

    def _update_region_count(self):
        n = sum(1 for f in self.regions if os.path.isfile(f))
        self.region_count.setText(f"{n} ảnh có vùng riêng" if n else "Chưa ảnh nào có vùng riêng")

    def _refresh_all_items(self):
        for i in range(self.file_list.count()):
            self._refresh_item(self.file_list.item(i))
        self._update_region_count()

    def _apply_to_checked(self):
        files = self.checked_files()
        if not files:
            self.toast.emit("Hãy chọn ít nhất một ảnh để áp vùng.")
            return
        for f in files:
            self.regions[f] = (self.cx, self.cy, self.zoom)
        self._refresh_all_items()
        self.toast.emit(f"Đã áp vùng này cho {len(files)} ảnh.")

    def _clear_current(self):
        path = self._current_path()
        if path in self.regions:
            del self.regions[path]
            self._refresh_item(self.file_list.currentItem())
            self._update_region_count()
            self._load_current()

    def _clear_all(self):
        if not self.regions:
            return
        self.regions.clear()
        self._refresh_all_items()
        self._load_current()

    def _center(self):
        self.cx, self.cy = 0.5, 0.5
        self._set_zoom(1.0)

    def ratio(self) -> tuple[float, float]:
        return crop.ratio_of(self.ratio_combo.currentData(), self.custom_a.value(),
                             self.custom_b.value(), self.flip.isChecked())

    def schedule(self, *_):
        self.timer.start()

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh", self.folder or "")
        if folder:
            self.set_folder(folder)

    def _use_source(self):
        src = self._default_folder()
        if src and os.path.isdir(src):
            self.set_folder(src)
        else:
            self.toast.emit("Trang Đổi tên chưa có thư mục nguồn.")

    def set_folder(self, folder: str, out_dir: str = ""):
        self.folder = os.path.abspath(folder)
        self.folder_edit.setText(self.folder)
        self.file_list.blockSignals(True)
        self.file_list.clear()
        names = sorted(n for n in os.listdir(self.folder)
                       if n.lower().endswith(stamp.IMAGE_EXTS) and os.path.isfile(os.path.join(self.folder, n)))
        for n in names:
            item = QListWidgetItem(n)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, os.path.join(self.folder, n))
            self.file_list.addItem(item)
            self._refresh_item(item)
        self.file_list.blockSignals(False)
        self.out_edit.setText(out_dir or os.path.join(self.folder, OUT_DIR_NAME))
        self._update_region_count()
        self._update_count()
        self._base_path, self._base_img = "", None
        self._scaled_cache = ("", 0, 0, None)
        if self.file_list.count():
            self.file_list.setCurrentRow(0)
        else:
            self.preview.setText("Thư mục không có ảnh phù hợp")
        self._schedule_save()

    def _check_all(self, on: bool):
        self.file_list.blockSignals(True)
        for i in range(self.file_list.count()):
            self.file_list.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.file_list.blockSignals(False)
        self._update_count()

    def checked_files(self) -> list[str]:
        out = []
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return out

    def _update_count(self):
        self.count_label.setText(f"Đã chọn {len(self.checked_files())} / {self.file_list.count()} ảnh")

    def _current_path(self) -> str:
        item = self.file_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    def _load_current(self):
        """Nạp khung của ảnh đang chọn: vùng riêng nếu có, không thì mặc định ở giữa."""
        path = self._current_path()
        if hasattr(self, "adjust_flow"):
            self.adjust_flow.on_selection(path)
        self._loading = True
        try:
            if path in self.regions:
                self.cx, self.cy, zoom = self.regions[path]
            else:
                self.cx, self.cy, zoom = 0.5, 0.5, 1.0
            self.zoom = zoom
            self.zoom_slider.blockSignals(True)
            self.zoom_slider.setValue(round(zoom * 100))
            self.zoom_slider.blockSignals(False)
            self.zoom_label.setText(f"{round(zoom * 100)}%")
        finally:
            self._loading = False
        self.schedule()

    def _pick_out(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục xuất ảnh", self.out_edit.text())
        if folder:
            self.out_edit.setText(folder)

    # ---------------------------------------------------------------- xem trước
    def _render(self):
        path = self._current_path()
        if not path:
            return
        if path != self._base_path:
            self._base_img = stamp.load_image(path)
            self._base_path = path
            self._scaled_cache = ("", 0, 0, None)
        if self._base_img is None:
            self.preview.setText("Không đọc được ảnh này")
            return
        w, h = self._base_img.width(), self._base_img.height()
        box = self.preview.size()
        max_w, max_h = max(200, box.width() - 8), max(160, box.height() - 8)
        c_path, c_w, c_h, small = self._scaled_cache
        if small is None or c_path != path or c_w != max_w or c_h != max_h:
            small = self._base_img.scaled(max_w, max_h,
                                          Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation)
            self._scaled_cache = (path, max_w, max_h, small)
        small = apply_adjust(small, self.adjust_panel.params())
        pw, ph = small.width(), small.height()
        rw, rh = self.ratio()
        if self._is_fit():
            canvas = crop.fit_image(small, rw, rh, self.fill_combo.currentData())
            self.preview.setPixmap(QPixmap.fromImage(canvas))
            self._geom = None
            self.info_label.setText(f"Ảnh gốc {w} × {h} px · giữ toàn bộ nội dung, thêm nền đến tỷ lệ {rw:g}:{rh:g}")
            return
        rect = crop.crop_rect(pw, ph, rw, rh, self.zoom, self.cx, self.cy)
        # Lưu lại tâm đã kẹp biên để kéo khung luôn khớp với vùng thật
        self.cx, self.cy = crop.center_of(rect, pw, ph)

        pix = QPixmap.fromImage(small)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        full = QPainterPath()
        full.addRect(QRectF(0, 0, pw, ph))
        hole = QPainterPath()
        hole.addRect(QRectF(rect))
        p.fillPath(full.subtracted(hole), QColor(0, 0, 0, 140))
        pen = QPen(QColor(255, 255, 255, 230), 2)
        p.setPen(pen)
        p.drawRect(QRectF(rect).adjusted(1, 1, -1, -1))
        p.setPen(QPen(QColor(255, 255, 255, 120), 1))
        for i in (1, 2):  # đường chia 1/3 để canh chủ thể
            x = rect.x() + rect.width() * i / 3
            y = rect.y() + rect.height() * i / 3
            p.drawLine(round(x), rect.y(), round(x), rect.bottom())
            p.drawLine(rect.x(), round(y), rect.right(), round(y))
        p.end()
        self.preview.setPixmap(pix)
        self._geom = {"ox": (self.preview.width() - pix.width()) / 2,
                      "oy": (self.preview.height() - pix.height()) / 2,
                      "w": float(pw), "h": float(ph), "rect": QRectF(rect)}

        ratio_text = f"{rw:g}:{rh:g}"
        cut_w = 1 - rect.width() / pw
        cut_h = 1 - rect.height() / ph
        warn = ""
        if cut_w > 0.005 or cut_h > 0.005:
            warn = (" · ⚠ khung đang bỏ " + f"{cut_h * 50:.0f}% mỗi mép trên/dưới" if cut_h > 0.005 else "")                    + (" · ⚠ bỏ " + f"{cut_w * 50:.0f}% mỗi mép trái/phải" if cut_w > 0.005 else "")                    + " — chọn 'Vừa trọn ảnh' để giữ toàn bộ nội dung"
        self.info_label.setText(
            f"Ảnh gốc {w} × {h} px · khung {rect.width()} × {rect.height()} px ({ratio_text}){warn}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.schedule()

    def eventFilter(self, obj, ev):
        if obj is self.preview and self._geom and not self._is_fit() \
                and self.preview.pixmap() and not self.preview.pixmap().isNull():
            kind = ev.type()
            if kind == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                p = self._to_img(ev.position())
                rect = self._geom["rect"]
                if not rect.contains(p):
                    # bấm ngoài khung: dời tâm khung tới đó
                    self.cx = p.x() / self._geom["w"]
                    self.cy = p.y() / self._geom["h"]
                    self._render()
                    self._remember()
                self._drag = (p.x() - self._geom["rect"].center().x(), p.y() - self._geom["rect"].center().y())
                self.preview.setCursor(Qt.CursorShape.ClosedHandCursor)
                return True
            if kind == QEvent.Type.MouseMove:
                p = self._to_img(ev.position())
                if self._drag:
                    W, H = self._geom["w"], self._geom["h"]
                    self.cx = (p.x() - self._drag[0]) / W
                    self.cy = (p.y() - self._drag[1]) / H
                    self._render()
                    self._remember()
                    return True
                inside = self._geom["rect"].contains(p)
                self.preview.setCursor(Qt.CursorShape.OpenHandCursor if inside else Qt.CursorShape.ArrowCursor)
                return False
            if kind == QEvent.Type.MouseButtonRelease and self._drag:
                self._drag = None
                self.preview.setCursor(Qt.CursorShape.ArrowCursor)
                self._schedule_save()
                return True
            if kind == QEvent.Type.Wheel:
                step = 1.1 if ev.angleDelta().y() > 0 else 1 / 1.1
                self._set_zoom(self.zoom * step)
                return True
        return super().eventFilter(obj, ev)

    def _to_img(self, pos: QPointF) -> QPointF:
        return QPointF(pos.x() - self._geom["ox"], pos.y() - self._geom["oy"])

    # ---------------------------------------------------------------- cắt hàng loạt
    def run_crop(self):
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
        error, overwrite = check_outputs(files, out_dir, suffix)
        if error:
            QMessageBox.warning(self, "Tránh ghi đè", error)
            return
        rw, rh = self.ratio()
        n_custom = sum(1 for f in files if f in self.regions)
        size = export_size.ask_export_size(
            self, "Xác nhận cắt ảnh",
            f"Cắt {len(files)} ảnh về tỷ lệ {rw:g}:{rh:g} và lưu vào:\n{out_dir}\n"
            f"Trong đó {n_custom} ảnh dùng vùng cắt riêng.{overwrite}", fixed_width=self.out_width.value())
        if size is None:
            return
        fixed = size == export_size.FIXED_WIDTH
        chosen = set(files)
        regions = {f: r for f, r in self.regions.items() if f in chosen}
        # ảnh không có vùng riêng: cắt giữa, zoom 100% (đúng như bản xem trước của ảnh đó)
        params = {"adjust_map": self.adjust_flow.adjust_map(files),
                  "rw": rw, "rh": rh, "zoom": 1.0, "cx": 0.5, "cy": 0.5,
                  "out_width": self.out_width.value() if fixed else 0,
                  "size": "orig" if fixed else size, "regions": regions,
                  "mode": self.mode_combo.currentData(), "fill": self.fill_combo.currentData()}
        self._last_out = out_dir
        self.worker = CropWorker(files, params, out_dir, suffix)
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
        self.progress.setFormat(f"Đang cắt ảnh {index}/{total} · {(index - 1) * 100 // max(total, 1)}% · "
                                f"{os.path.basename(path)}: cắt khung và chỉnh ảnh")

    def _cancel(self):
        if self.worker:
            self.worker.cancel()

    def _on_done(self, results: list):
        self._set_busy(False)
        ok = [r for r in results if r[1]]
        fail = [r for r in results if not r[1] and r[2] != "Đã hủy"]
        cancelled = len(results) - len(ok) - len(fail)
        msg = f"Đã cắt {len(ok)} ảnh"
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
        if ok and self.chk_open.isChecked() and hasattr(os, "startfile"):
            os.startfile(self._last_out)
        self.worker = None
