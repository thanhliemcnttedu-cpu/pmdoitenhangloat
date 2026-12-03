"""Trang 'Chỉnh màu ảnh': chỉnh tự động như nhiếp ảnh gia, tinh chỉnh, lưu, sao chép và dán.

Luồng người dùng:
1. Chọn một ảnh mẫu trong danh sách.
2. Bấm 'Tự động chỉnh' để phần mềm phân tích (tối, thiếu màu, nhạt màu...), hoặc tự kéo thanh trượt.
3. Bấm 'Lưu chỉnh sửa' khi đã vừa ý.
4. Bấm 'Sao chép chỉnh sửa', rồi 'Dán chỉnh sửa': tích các ảnh cần áp dụng và bấm 'Xác nhận'.
5. Phần mềm áp dụng chỉnh sửa cho các ảnh đã chọn và lưu ra thư mục đầu ra.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

import stamp
from adjust import (AdjustParams, apply_adjust, auto_enhance, params_from_dict,
                    params_to_dict)
from adjust_panel import AdjustPanel
from workers import ColorWorker

OUT_DIR_NAME = "anh_da_chinh_mau"
EDITS_KEY = "color_edits"

# Bộ nhớ đệm chỉnh sửa đã sao chép (dùng trong phiên làm việc)
_CLIP: dict | None = None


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


def _muted(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "muted")
    lbl.setWordWrap(True)
    return lbl


class ColorPage(QWidget):
    toast = Signal(str)

    def __init__(self, default_folder, settings=None):
        super().__init__()
        self._default_folder = default_folder
        self._settings = settings
        self.folder = ""
        self.worker: ColorWorker | None = None
        self._paste_mode = False
        self._base_path = ""
        self._base_img: QImage | None = None
        self.saved: dict[str, dict] = self._load_saved()

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self._render)

        self._build()
        self._connect()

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
        v.setSpacing(12)
        title = QLabel("CHỈNH MÀU ẢNH")
        title.setProperty("role", "title")
        v.addWidget(title)
        v.addWidget(_muted("Tự động chỉnh một ảnh mẫu, tinh chỉnh, rồi sao chép và dán cho các ảnh khác."))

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
        f, lay = _card("1 · Chọn ảnh mẫu")
        row = QHBoxLayout()
        self.folder_edit = QLineEdit(readOnly=True, placeholderText="Chưa chọn thư mục ảnh")
        self.folder_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_pick = QPushButton("Chọn…")
        self.btn_use_src = QPushButton("Dùng nguồn")
        row.addWidget(self.folder_edit, 1)
        row.addWidget(self.btn_pick)
        row.addWidget(self.btn_use_src)
        lay.addLayout(row)
        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.file_list.setMinimumHeight(150)
        lay.addWidget(self.file_list)
        self.count_label = _muted("Chưa có ảnh nào")
        lay.addWidget(self.count_label)
        v.addWidget(f)

        # 2 · Tự động
        f, lay = _card("2 · Tự động chỉnh")
        self.btn_auto = QPushButton("Tự động chỉnh ảnh mẫu", objectName="primary")
        self.btn_auto.setToolTip("Phần mềm tự tìm chỗ tối, thiếu màu, nhạt màu và chỉnh như nhiếp ảnh gia")
        lay.addWidget(self.btn_auto)
        self.notes = QLabel("Chọn ảnh mẫu rồi bấm Tự động chỉnh để xem phân tích.")
        self.notes.setWordWrap(True)
        self.notes.setProperty("role", "muted")
        lay.addWidget(self.notes)
        v.addWidget(f)

        # 3 · Tinh chỉnh
        f, lay = _card("3 · Tinh chỉnh")
        self.adjust_panel = AdjustPanel("Kéo thanh để tinh chỉnh", flow_buttons=False)
        lay.addWidget(self.adjust_panel)
        self.chk_before = QCheckBox("So sánh: xem ảnh gốc")
        lay.addWidget(self.chk_before)
        v.addWidget(f)

        # 4 · Lưu và áp dụng
        f, lay = _card("4 · Lưu và áp dụng")
        self.status = QLabel("Chưa chọn ảnh mẫu.")
        self.status.setProperty("role", "section")
        lay.addWidget(self.status)
        self.btn_save = QPushButton("Lưu chỉnh sửa", objectName="primary")
        lay.addWidget(self.btn_save)
        row = QHBoxLayout()
        self.btn_copy = QPushButton("Sao chép chỉnh sửa")
        self.btn_paste = QPushButton("Dán chỉnh sửa…")
        row.addWidget(self.btn_copy)
        row.addWidget(self.btn_paste)
        lay.addLayout(row)
        self.paste_hint = _muted("")
        lay.addWidget(self.paste_hint)
        v.addWidget(f)

        # 5 · Xuất
        f, lay = _card("5 · Thư mục xuất")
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
        scroll.setFixedWidth(404)
        for combo in col.findChildren(QWidget):
            if combo.metaObject().className() == "QComboBox":
                combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.left_scroll = scroll
        return scroll

    def _right(self) -> QFrame:
        f, lay = _card()
        self.preview_title = QLabel("Xem trước")
        self.preview_title.setProperty("role", "section")
        lay.addWidget(self.preview_title)
        self.info_label = QLabel("")
        self.info_label.setProperty("role", "muted")
        lay.addWidget(self.info_label)
        self.preview = QLabel("Chọn một ảnh mẫu ở danh sách bên trái")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(480, 360)
        lay.addWidget(self.preview, 1)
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
        self.paste_label = QLabel("")
        self.paste_label.setProperty("role", "section")
        self.paste_label.setVisible(False)
        self.btn_cancel_paste = QPushButton("Hủy dán")
        self.btn_cancel_paste.setVisible(False)
        self.btn_confirm = QPushButton("Xác nhận áp dụng", objectName="primary")
        self.btn_confirm.setVisible(False)
        self.btn_cancel = QPushButton("Hủy", objectName="danger")
        self.btn_cancel.setVisible(False)
        h.addWidget(self.chk_open)
        h.addStretch(1)
        h.addWidget(self.paste_label)
        h.addWidget(self.progress, 1)
        h.addWidget(self.btn_cancel)
        h.addWidget(self.btn_cancel_paste)
        h.addWidget(self.btn_confirm)
        return bar

    # ------------------------------------------------------------------ sự kiện
    def _connect(self):
        self.btn_pick.clicked.connect(self._pick_folder)
        self.btn_use_src.clicked.connect(self._use_source)
        self.file_list.currentItemChanged.connect(lambda *_: self._on_selection())
        self.btn_auto.clicked.connect(self._auto)
        self.btn_save.clicked.connect(self._save_edit)
        self.btn_copy.clicked.connect(self._copy)
        self.btn_paste.clicked.connect(self._enter_paste)
        self.btn_cancel_paste.clicked.connect(self._exit_paste)
        self.btn_confirm.clicked.connect(self._confirm_apply)
        self.btn_out.clicked.connect(self._pick_out)
        self.btn_cancel.clicked.connect(self._cancel)
        self.adjust_panel.changed.connect(self._on_adjust_changed)
        self.adjust_panel.changed.connect(self.schedule)
        self.chk_before.toggled.connect(self.schedule)

    def schedule(self, *_):
        self.timer.start()

    def _current_path(self) -> str:
        item = self.file_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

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

    def _pick_out(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục xuất ảnh", self.out_edit.text())
        if folder:
            self.out_edit.setText(folder)

    def set_folder(self, folder: str):
        self.folder = os.path.abspath(folder)
        self.folder_edit.setText(self.folder)
        self.file_list.blockSignals(True)
        self.file_list.clear()
        names = sorted(n for n in os.listdir(self.folder)
                       if n.lower().endswith(stamp.IMAGE_EXTS) and os.path.isfile(os.path.join(self.folder, n)))
        for n in names:
            item = QListWidgetItem(n)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, os.path.join(self.folder, n))
            self.file_list.addItem(item)
        self.file_list.blockSignals(False)
        self.out_edit.setText(os.path.join(self.folder, OUT_DIR_NAME))
        self._refresh_all_items()
        self.count_label.setText(f"Có {len(names)} ảnh trong thư mục")
        self._base_path, self._base_img = "", None
        if self.file_list.count():
            self.file_list.setCurrentRow(0)
        else:
            self.preview.setText("Thư mục không có ảnh phù hợp")

    # ------------------------------------------------------------------ danh sách và trạng thái
    def _refresh_item(self, item):
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        name = os.path.basename(path)
        item.setText(f"{name}    ◐ đã lưu chỉnh" if path in self.saved else name)

    def _refresh_all_items(self):
        for i in range(self.file_list.count()):
            self._refresh_item(self.file_list.item(i))

    def _on_selection(self):
        path = self._current_path()
        p = params_from_dict(self.saved[path]) if path in self.saved else AdjustParams()
        self.adjust_panel.set_params(p)
        self.notes.setText("Chọn ảnh mẫu rồi bấm Tự động chỉnh để xem phân tích." if not path else
                           ("Đã có chỉnh sửa đã lưu cho ảnh này." if path in self.saved
                            else "Ảnh này chưa được chỉnh."))
        self._update_status()
        self.schedule()

    def _on_adjust_changed(self):
        self._update_status()

    def _is_unsaved(self) -> bool:
        path = self._current_path()
        if not path:
            return False
        current = params_to_dict(self.adjust_panel.params())
        stored = self.saved.get(path, params_to_dict(AdjustParams()))
        return current != stored

    def _update_status(self):
        path = self._current_path()
        if not path:
            self.status.setText("Chưa chọn ảnh mẫu.")
            return
        if self._is_unsaved():
            self.status.setText("● Có chỉnh sửa chưa lưu")
        elif path in self.saved:
            self.status.setText("✓ Đã lưu chỉnh sửa cho ảnh này")
        else:
            self.status.setText("Ảnh chưa có chỉnh sửa")

    # ------------------------------------------------------------------ tự động / lưu / sao chép
    def _auto(self):
        path = self._current_path()
        if not path:
            self.toast.emit("Hãy chọn một ảnh mẫu trước.")
            return
        img = stamp.load_image(path)
        if img is None:
            self.toast.emit("Không đọc được ảnh này.")
            return
        p, notes = auto_enhance(img)
        self.adjust_panel.set_params(p)
        self.notes.setText("\n".join("• " + n for n in notes))
        self._update_status()
        self.schedule()

    def _save_edit(self):
        path = self._current_path()
        if not path:
            self.toast.emit("Hãy chọn một ảnh mẫu trước.")
            return
        p = self.adjust_panel.params()
        if p.is_identity():
            self.saved.pop(path, None)
        else:
            self.saved[path] = params_to_dict(p)
        self._save_saved()
        self._refresh_item(self.file_list.currentItem())
        self._update_status()
        self.toast.emit("Đã lưu chỉnh sửa cho ảnh này.")

    def _copy(self):
        global _CLIP
        path = self._current_path()
        if path not in self.saved:
            self.toast.emit("Hãy bấm Lưu chỉnh sửa trước khi sao chép.")
            return
        _CLIP = dict(self.saved[path])
        self.toast.emit("Đã sao chép chỉnh sửa. Bấm Dán chỉnh sửa để áp dụng cho ảnh khác.")

    # ------------------------------------------------------------------ dán và xác nhận
    def _enter_paste(self):
        if _CLIP is None:
            self.toast.emit("Chưa có chỉnh sửa nào được sao chép.")
            return
        if not self.folder:
            self.toast.emit("Hãy chọn thư mục ảnh trước.")
            return
        self._paste_mode = True
        self.paste_hint.setText("Tích các ảnh cần áp dụng trong danh sách, rồi bấm Xác nhận áp dụng ở dưới.")
        self.paste_label.setVisible(True)
        self.btn_cancel_paste.setVisible(True)
        self.btn_confirm.setVisible(True)
        self._refresh_confirm_label()
        self.file_list.blockSignals(True)
        for i in range(self.file_list.count()):
            self.file_list.item(i).setCheckState(Qt.CheckState.Unchecked)
        self.file_list.blockSignals(False)
        # Tránh nối trùng khi bấm Dán nhiều lần liên tiếp
        try:
            self.file_list.itemChanged.disconnect(self._refresh_confirm_label)
        except (RuntimeError, TypeError):
            pass
        self.file_list.itemChanged.connect(self._refresh_confirm_label)

    def _exit_paste(self):
        self._paste_mode = False
        self.paste_hint.setText("")
        self.paste_label.setVisible(False)
        self.btn_cancel_paste.setVisible(False)
        self.btn_confirm.setVisible(False)
        try:
            self.file_list.itemChanged.disconnect(self._refresh_confirm_label)
        except (RuntimeError, TypeError):
            pass

    def _checked_files(self) -> list[str]:
        out = []
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return out

    def _refresh_confirm_label(self, *_):
        n = len(self._checked_files())
        self.paste_label.setText(f"Đã chọn {n} ảnh để áp dụng")
        self.btn_confirm.setText(f"Xác nhận áp dụng ({n} ảnh)")
        self.btn_confirm.setEnabled(n > 0)

    def _confirm_apply(self):
        global _CLIP
        files = self._checked_files()
        if not files or _CLIP is None:
            self.toast.emit("Hãy tích ít nhất một ảnh cần áp dụng.")
            return
        out_dir = self.out_edit.text()
        suffix = self.suffix_edit.text().strip()
        if not out_dir:
            self.toast.emit("Hãy chọn thư mục xuất.")
            return
        if os.path.normcase(os.path.abspath(out_dir)) == os.path.normcase(os.path.abspath(self.folder)) and not suffix:
            QMessageBox.warning(self, "Tránh ghi đè",
                                "Thư mục xuất trùng thư mục ảnh gốc và không có hậu tố.\n"
                                "Hãy chọn thư mục khác hoặc thêm hậu tố để không ghi đè ảnh gốc.")
            return
        if QMessageBox.question(self, "Xác nhận áp dụng",
                                f"Áp dụng chỉnh sửa cho {len(files)} ảnh và lưu vào:\n{out_dir}") \
                != QMessageBox.StandardButton.Yes:
            return
        # Ghi nhớ chỉnh sửa cho các ảnh được áp dụng, rồi xuất ra
        for f in files:
            self.saved[f] = dict(_CLIP)
        self._save_saved()
        self._refresh_all_items()
        self._last_out = out_dir
        self.worker = ColorWorker(files, {f: dict(_CLIP) for f in files}, out_dir, suffix)
        self.worker.progress.connect(self._on_progress)
        self.worker.completed.connect(self._on_done)
        self._exit_paste()
        self._set_busy(True)
        self.worker.start()

    # ------------------------------------------------------------------ xem trước
    def _render(self):
        path = self._current_path()
        if not path:
            return
        if path != self._base_path:
            self._base_img = stamp.load_image(path)
            self._base_path = path
        if self._base_img is None:
            self.preview.setText("Không đọc được ảnh này")
            return
        w, h = self._base_img.width(), self._base_img.height()
        box = self.preview.size()
        small = self._base_img.scaled(max(200, box.width() - 8), max(160, box.height() - 8),
                                      Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
        shown = small if self.chk_before.isChecked() else apply_adjust(small, self.adjust_panel.params())
        self.preview.setPixmap(QPixmap.fromImage(shown))
        tag = "ảnh gốc" if self.chk_before.isChecked() else "sau khi chỉnh"
        self.info_label.setText(f"{os.path.basename(path)} · {w} × {h} px · đang xem {tag}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.schedule()

    # ------------------------------------------------------------------ xuất
    def _on_progress(self, done: int, total: int):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)

    def _set_busy(self, busy: bool):
        self.left_scroll.setEnabled(not busy)
        self.progress.setVisible(busy)
        self.progress.setRange(0, 0 if busy else 1)
        self.btn_cancel.setVisible(busy)

    def _cancel(self):
        if self.worker:
            self.worker.cancel()

    def _on_done(self, results: list):
        self._set_busy(False)
        ok = [r for r in results if r[1]]
        fail = [r for r in results if not r[1] and r[2] != "Đã hủy"]
        msg = f"Đã áp dụng và lưu {len(ok)} ảnh"
        if fail:
            msg += f" · lỗi {len(fail)}"
        self.toast.emit(msg)
        if fail:
            lines = [f"• {name}: {why}" for name, _, why in fail[:12]]
            QMessageBox.warning(self, "Một số ảnh lỗi", "\n".join(lines))
        if ok and self.chk_open.isChecked() and hasattr(os, "startfile"):
            os.startfile(self._last_out)
        self.worker = None
