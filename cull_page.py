"""Trang 'Lọc ảnh': xem lần lượt từng ảnh, bấm Delete để loại ảnh hỏng; máy gợi ý ảnh nên xem lại.

- ← / → xem ảnh trước, ảnh sau. Delete đưa ảnh đang xem vào Thùng rác. Ctrl+Z lấy lại.
- Phím cách: tích ảnh để xóa nhiều ảnh một lần. Phím Z hoặc bấm vào ảnh: phóng to đúng chỗ đó;
  đổi ảnh vẫn giữ chỗ phóng to nên so được mắt, nét mặt giữa các tấm chụp liên tiếp.
- Máy gợi ý ảnh có thể bị mờ, nhòe, cháy sáng nặng, quá tối, có người nhắm mắt (khoanh cam khuôn mặt đó)
  và gom các ảnh chụp liên tiếp gần giống nhau.
  Máy không tự xóa gì. Ảnh bị xóa nằm trong Thùng rác của Windows.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QFile, QRect, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QListView,
                               QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

import cull
import stamp
from color_page import STATE_ROLE, THUMB_H, THUMB_W, ThumbDelegate, _card, _muted, _placeholder
from workers import CullWorker

FILTERS = (("", "Tất cả ảnh"), ("warn", "Máy gợi ý xem lại"), ("blur", "Có thể bị mờ, nhòe"),
           ("eyes", "Có thể nhắm mắt"), ("burst", "Chụp liên tiếp"), ("light", "Cháy sáng hoặc quá tối"))


def move_to_trash(path: str) -> str | None:
    """Đưa file vào Thùng rác; trả về đường dẫn mới trong Thùng rác, hoặc None nếu không làm được."""
    f = QFile(path)
    if not f.moveToTrash():
        return None            # không bao giờ xóa hẳn khi Thùng rác không nhận
    return f.fileName()


def restore_from_trash(trashed: str, original: str) -> bool:
    if os.path.exists(original) or not os.path.exists(trashed):
        return False
    try:
        os.rename(trashed, original)
    except OSError:
        return False
    return True


class ZoomView(QLabel):
    """Khung ảnh lớn: bấm vào ảnh để phóng to đúng chỗ đó, bấm lần nữa để xem cả ảnh."""

    clicked = Signal(float, float)    # vị trí bấm theo tỷ lệ 0..1 trên ảnh đang hiện

    def mousePressEvent(self, event):
        pm = self.pixmap()
        if event.button() != Qt.MouseButton.LeftButton or pm is None or pm.isNull():
            return
        x = (event.position().x() - (self.width() - pm.width()) / 2) / pm.width()
        y = (event.position().y() - (self.height() - pm.height()) / 2) / pm.height()
        self.clicked.emit(min(1.0, max(0.0, x)), min(1.0, max(0.0, y)))


class CullPage(QWidget):
    toast = Signal(str)

    def __init__(self, default_folder, settings=None):
        super().__init__()
        self._default_folder = default_folder
        self.folder = ""
        self.files: list[str] = []
        self.info: dict[str, dict] = {}
        self.reasons: dict[str, list[str]] = {}
        self.groups: list[list[str]] = []
        self.keep: set[str] = set()
        self._items: dict[str, QListWidgetItem] = {}
        self._undo: list[list[tuple[str, str]]] = []     # mỗi lần xóa: [(đường dẫn gốc, đường dẫn thùng rác)]
        self._gen = 0
        self.worker: CullWorker | None = None
        self._old_threads: list = []
        self._zoom: tuple[float, float] | None = None   # chỗ đang phóng to (tỷ lệ trên ảnh)
        self._full: tuple[str, QImage] | None = None
        self._small: tuple[tuple, QImage] | None = None
        self._progress = (0, 0)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._render)
        self.regroup_timer = QTimer(self)              # tính lại gợi ý theo đợt trong lúc đang phân tích
        self.regroup_timer.setSingleShot(True)
        self.regroup_timer.timeout.connect(self._regroup)

        self._build()
        self._connect()
        self._refresh_state()
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown)

    # ------------------------------------------------------------------ giao diện
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        title = QLabel("LỌC ẢNH")
        title.setProperty("role", "title")
        v.addWidget(title)

        body = QHBoxLayout()
        body.setSpacing(12)

        left, lay = _card("Thư mục ảnh")
        left.setFixedWidth(292)
        self.left_panel = left
        self.btn_pick = QPushButton("Chọn thư mục ảnh…", objectName="primary")
        lay.addWidget(self.btn_pick)
        self.btn_use_src = QPushButton("Dùng thư mục nguồn")
        lay.addWidget(self.btn_use_src)
        self.count_label = QLabel("Chưa có ảnh nào")
        self.count_label.setProperty("role", "section")
        lay.addWidget(self.count_label)
        self.filter_box = QComboBox()
        for key, text in FILTERS:
            self.filter_box.addItem(text, key)
        lay.addWidget(self.filter_box)
        row = QHBoxLayout()
        self.btn_tick = QPushButton("Tích ảnh gợi ý")
        self.btn_tick.setToolTip("Tích mọi ảnh máy gợi ý xem lại. Hãy xem lại trước khi xóa.")
        self.btn_untick = QPushButton("Bỏ tích")
        row.addWidget(self.btn_tick)
        row.addWidget(self.btn_untick)
        lay.addLayout(row)
        self.file_list = QListWidget(objectName="thumbs")
        self.file_list.setViewMode(QListView.ViewMode.IconMode)
        self.file_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.file_list.setMovement(QListView.Movement.Static)
        self.file_list.setIconSize(QSize(THUMB_W, THUMB_H))
        self.file_list.setGridSize(QSize(THUMB_W + 12, THUMB_H + 34))
        self.file_list.setUniformItemSizes(True)
        self.file_list.setTextElideMode(Qt.TextElideMode.ElideLeft)
        self.file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.file_list.setItemDelegate(ThumbDelegate(self.file_list))
        lay.addWidget(self.file_list, 1)
        self.list_hint = _muted("Chấm cam: máy gợi ý xem lại. Dấu tích xanh: tấm nét nhất của loạt.")
        lay.addWidget(self.list_hint)
        body.addWidget(left)

        centre, lay = _card()
        head = QHBoxLayout()
        self.title_label = QLabel("Xem ảnh")
        self.title_label.setProperty("role", "section")
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.title_label, 1)
        self.btn_zoom = QPushButton("Phóng to (Z)")
        head.addWidget(self.btn_zoom)
        lay.addLayout(head)
        self.reason_label = QLabel("")
        self.reason_label.setProperty("role", "badge")
        self.reason_label.setWordWrap(True)
        lay.addWidget(self.reason_label)
        self.preview = ZoomView("Chọn thư mục ảnh ở cột bên trái để bắt đầu lọc")
        self.preview.setProperty("role", "muted")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(220, 150)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        lay.addWidget(self.preview, 1)
        self.burst_label = _muted("")
        lay.addWidget(self.burst_label)
        self.burst_list = QListWidget(objectName="thumbs")
        self.burst_list.setViewMode(QListView.ViewMode.IconMode)
        self.burst_list.setFlow(QListView.Flow.LeftToRight)
        self.burst_list.setWrapping(False)
        self.burst_list.setMovement(QListView.Movement.Static)
        self.burst_list.setIconSize(QSize(THUMB_W, THUMB_H))
        self.burst_list.setItemDelegate(ThumbDelegate(self.burst_list))
        self.burst_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.burst_list.setFixedHeight(THUMB_H + 56)
        self.burst_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay.addWidget(self.burst_list)
        body.addWidget(centre, 1)
        v.addLayout(body, 1)

        bar = QFrame(objectName="card")
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 10, 16, 10)
        h.setSpacing(10)
        self.bar_label = QLabel("")
        self.bar_label.setProperty("role", "section")
        self.bar_label.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(12)
        self.progress.setFixedWidth(120)
        self.btn_prev = QPushButton("‹ Trước")
        self.btn_next = QPushButton("Sau ›")
        self.btn_undo = QPushButton("Hoàn tác (Ctrl+Z)")
        self.btn_delete_ticked = QPushButton("Xóa ảnh đã tích")
        self.btn_delete = QPushButton("Xóa ảnh này (Delete)", objectName="danger")
        h.addWidget(self.bar_label, 1)
        h.addWidget(self.progress)
        for b in (self.btn_prev, self.btn_next, self.btn_undo, self.btn_delete_ticked, self.btn_delete):
            h.addWidget(b)
        bar.setMinimumHeight(60)
        v.addWidget(bar)

    def _connect(self):
        self.btn_pick.clicked.connect(self._pick_folder)
        self.btn_use_src.clicked.connect(self._use_source)
        self.filter_box.currentIndexChanged.connect(lambda *_: self._apply_filter())
        self.btn_tick.clicked.connect(lambda: self._tick_suggested(True))
        self.btn_untick.clicked.connect(lambda: self._tick_suggested(False))
        self.file_list.currentItemChanged.connect(lambda *_: self._on_selection())
        self.file_list.itemChanged.connect(lambda *_: self._refresh_state())
        self.burst_list.itemClicked.connect(lambda item: self.select(item.data(Qt.ItemDataRole.UserRole)))
        self.preview.clicked.connect(self._on_preview_click)
        self.btn_zoom.clicked.connect(self.toggle_zoom)
        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_next.clicked.connect(lambda: self.step(1))
        self.btn_delete.clicked.connect(self.delete_current)
        self.btn_delete_ticked.clicked.connect(self.delete_ticked)
        self.btn_undo.clicked.connect(self.undo)
        for keys, slot in (("Delete", self.delete_current), ("Ctrl+Z", self.undo),
                           ("Left", lambda: self.step(-1)), ("Right", lambda: self.step(1)),
                           ("Space", self.toggle_tick), ("Z", self.toggle_zoom)):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)

    # ------------------------------------------------------------------ thư mục và phân tích
    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh cần lọc", self.folder or "")
        if folder:
            self.set_folder(folder)

    def _use_source(self):
        src = self._default_folder()
        if src and os.path.isdir(src):
            self.set_folder(src)
        else:
            self.toast.emit("Trang Đổi tên chưa có thư mục nguồn.")

    def set_folder(self, folder: str):
        self._stop_worker()
        self._gen += 1
        self.folder = os.path.abspath(folder)
        self.btn_pick.setToolTip(self.folder)
        try:
            names = sorted(n for n in os.listdir(self.folder)
                           if n.lower().endswith(stamp.IMAGE_EXTS)
                           and os.path.isfile(os.path.join(self.folder, n)))
        except OSError as exc:
            names = []
            self.toast.emit(f"Không mở được thư mục: {exc}")
        self.files = [os.path.join(self.folder, n) for n in names]
        self.info, self.reasons, self.groups, self.keep = {}, {}, [], set()
        self._undo, self._zoom, self._full, self._small = [], None, None, None
        self.filter_box.setCurrentIndex(0)
        self.file_list.blockSignals(True)
        self.file_list.clear()
        self._items.clear()
        for path in self.files:
            self.file_list.addItem(self._make_item(path))
        self.file_list.blockSignals(False)
        self._progress = (0, len(self.files))
        if self.files:
            self.file_list.setCurrentRow(0)
            self.worker = CullWorker(self._gen, list(self.files), max(THUMB_W, THUMB_H) * 2)
            self.worker.item.connect(self._on_item)
            self.worker.completed.connect(self._on_analysed)
            self.worker.start()
        else:
            self._on_selection()
        self._apply_filter()
        self.file_list.setFocus()

    def _make_item(self, path: str) -> QListWidgetItem:
        item = QListWidgetItem(_placeholder(), os.path.splitext(os.path.basename(path))[0])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Unchecked)
        item.setData(Qt.ItemDataRole.UserRole, path)
        item.setSizeHint(QSize(THUMB_W + 10, THUMB_H + 32))
        self._items[path] = item
        return item

    def _on_item(self, gen: int, path: str, info, thumb):
        if gen != self._gen:
            return
        self._progress = (self._progress[0] + 1, self._progress[1])
        item = self._items.get(path)
        if item is not None and info is not None:
            self.info[path] = info
            self.file_list.blockSignals(True)
            item.setIcon(QIcon(QPixmap.fromImage(thumb).scaled(
                THUMB_W, THUMB_H, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)))
            self.file_list.blockSignals(False)
        if not self.regroup_timer.isActive():
            self.regroup_timer.start(400)
        self._refresh_state()

    def _on_analysed(self, gen: int):
        if gen != self._gen:
            return
        self.worker = None
        self._regroup()
        self.toast.emit(f"Đã phân tích xong: máy gợi ý xem lại {len(self.reasons)} ảnh, "
                        f"{len(self.groups)} loạt ảnh chụp liên tiếp.")

    def _stop_worker(self):
        if self.worker is not None:
            w, self.worker = self.worker, None
            w.cancel()
            if w.isRunning():                 # giữ tham chiếu tới khi luồng dừng hẳn
                self._old_threads.append(w)
                w.finished.connect(lambda t=w: self._old_threads.remove(t) if t in self._old_threads else None)

    def _shutdown(self):
        for t in [self.worker, *self._old_threads]:
            if t is not None:
                t.cancel()
                t.wait(5000)

    def _regroup(self):
        """Tính lại ảnh gợi ý, loạt ảnh và dấu trên lưới."""
        self.regroup_timer.stop()
        self.reasons, self.groups, self.keep = cull.suggest(self.files, self.info)
        self.file_list.blockSignals(True)
        for path, item in self._items.items():
            why = self.reasons.get(path)
            item.setData(STATE_ROLE, "warn" if why else "done" if path in self.keep else "")
            tip = os.path.basename(path)
            if why:
                tip += "\nGợi ý xem lại: " + "; ".join(why)
            elif path in self.keep:
                tip += "\nTấm nét nhất của loạt ảnh liên tiếp"
            item.setToolTip(tip)
        self.file_list.blockSignals(False)
        self._apply_filter()
        self._show_current_notes()

    # ------------------------------------------------------------------ lọc, chọn, di chuyển
    def _matches(self, path: str, key: str) -> bool:
        why = self.reasons.get(path, [])
        if key == "warn":
            return bool(why)
        if key == "blur":
            return any("mờ" in w.lower() for w in why)
        if key == "eyes":
            return any(w.startswith(cull.EYES) for w in why)
        if key == "burst":
            return any(path in g for g in self.groups)
        if key == "light":
            return any(w in (cull.TOO_BRIGHT, cull.TOO_DARK) for w in why)
        return True

    def _apply_filter(self):
        key = self.filter_box.currentData()
        for path, item in self._items.items():
            item.setHidden(not self._matches(path, key))
        for i, (k, text) in enumerate(FILTERS):
            self.filter_box.setItemText(i, f"{text} ({sum(self._matches(p, k) for p in self.files)})")
        current = self.file_list.currentItem()
        if current is None or current.isHidden():
            visible = self._visible()
            if visible:
                self.select(visible[0])
        self._refresh_state()

    def _visible(self) -> list[str]:
        return [p for p in self.files if not self._items[p].isHidden()]

    def current(self) -> str:
        item = self.file_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item and not item.isHidden() else ""

    def select(self, path: str):
        item = self._items.get(path)
        if item is not None:
            self.file_list.setCurrentItem(item)
            self.file_list.scrollToItem(item)

    def step(self, delta: int):
        visible = self._visible()
        if not visible:
            return
        cur = self.current()
        i = visible.index(cur) + delta if cur in visible else 0
        self.select(visible[max(0, min(len(visible) - 1, i))])

    def ticked(self) -> list[str]:
        return [p for p in self.files if self._items[p].checkState() == Qt.CheckState.Checked]

    def toggle_tick(self):
        item = self.file_list.currentItem()
        if item is not None and not item.isHidden():
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked
                               else Qt.CheckState.Checked)

    def _tick_suggested(self, on: bool):
        self.file_list.blockSignals(True)
        for path, item in self._items.items():
            if on and path in self.reasons:
                item.setCheckState(Qt.CheckState.Checked)
            elif not on:
                item.setCheckState(Qt.CheckState.Unchecked)
        self.file_list.blockSignals(False)
        self.file_list.viewport().update()
        if on and not self.reasons:
            self.toast.emit("Máy không thấy ảnh nào cần gợi ý xóa.")
        self._refresh_state()

    def _on_selection(self):
        self._show_current_notes()
        self._refresh_state()
        self.timer.start(15)       # gộp các lần bấm phím liên tiếp thành một lần đọc ảnh

    def _show_current_notes(self):
        path = self.current()
        why = self.reasons.get(path)
        if why:
            text = "Gợi ý xem lại: " + "; ".join(why)
        elif path in self.keep:
            text = "Tấm nét nhất của loạt ảnh liên tiếp: nên giữ"
        else:
            text = ""
        self.reason_label.setText(text)
        self.reason_label.setVisible(bool(text))
        run = next((g for g in self.groups if path in g), [])
        self.burst_label.setVisible(bool(run))
        self.burst_list.setVisible(bool(run))
        if run:
            self.burst_label.setText(f"{len(run)} ảnh chụp liên tiếp gần giống nhau. Có thể là người khác nhau "
                                     "(ví dụ trao giải lần lượt): xem kỹ trước khi xóa.")
        shown = [self.burst_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.burst_list.count())]
        if shown != run:
            self.burst_list.clear()
            for p in run:
                item = QListWidgetItem(self._items[p].icon(), self._items[p].text())
                item.setData(Qt.ItemDataRole.UserRole, p)
                item.setData(STATE_ROLE, self._items[p].data(STATE_ROLE))
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.burst_list.addItem(item)
        if path in run:
            self.burst_list.setCurrentRow(run.index(path))
            self.burst_list.scrollToItem(self.burst_list.currentItem())

    def _refresh_state(self):
        total, n = len(self.files), len(self.ticked())
        path = self.current()
        visible = self._visible()
        self.count_label.setText(f"{total} ảnh · đã tích {n}" if total else "Chưa có ảnh nào")
        done, of = self._progress
        analysing = self.worker is not None and done < of
        self.progress.setVisible(analysing)
        if analysing:
            self.progress.setRange(0, of)
            self.progress.setValue(done)
            self.bar_label.setText(f"Đang phân tích ảnh {done}/{of} · {done * 100 // of}% (vẫn xem và xóa được)")
        elif not total:
            self.bar_label.setText("Chọn thư mục ảnh để máy tìm ảnh mờ và ảnh chụp liên tiếp.")
        else:
            self.bar_label.setText(f"Gợi ý xem lại {len(self.reasons)} ảnh · {len(self.groups)} loạt liên tiếp. "
                                   "← → xem, Delete xóa.")
        self.btn_delete.setEnabled(bool(path))
        self.btn_zoom.setEnabled(bool(path))
        self.btn_zoom.setText("Xem cả ảnh (Z)" if self._zoom else "Phóng to (Z)")
        i = visible.index(path) if path in visible else -1
        self.btn_prev.setEnabled(i > 0)
        self.btn_next.setEnabled(0 <= i < len(visible) - 1)
        self.btn_delete_ticked.setEnabled(n > 0)
        self.btn_delete_ticked.setText(f"Xóa {n} ảnh đã tích" if n else "Xóa ảnh đã tích")
        self.btn_undo.setEnabled(bool(self._undo))
        self.btn_tick.setEnabled(bool(self.reasons))
        self.btn_untick.setEnabled(n > 0)
        self.title_label.setText(f"{os.path.basename(path)}  ·  {i + 1}/{len(visible)}" if path else "Xem ảnh")

    # ------------------------------------------------------------------ xem ảnh
    def toggle_zoom(self):
        if self.current():
            self._zoom = None if self._zoom else (0.5, 0.4)
            self._refresh_state()
            self._render()

    def _on_preview_click(self, x: float, y: float):
        if self.current():
            self._zoom = None if self._zoom else (x, y)
            self._refresh_state()
            self._render()

    def _render(self):
        path = self.current()
        if not path:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Không còn ảnh nào trong mục này" if self.files
                                 else "Chọn thư mục ảnh ở cột bên trái để bắt đầu lọc")
            return
        box = self.preview.size()
        if self._zoom:
            if self._full is None or self._full[0] != path:
                img = stamp.load_image(path)
                self._full = (path, img) if img is not None else None
            if self._full is None:
                self.preview.setText("Không đọc được ảnh này")
                return
            img = self._full[1]
            w, h = min(box.width() - 4, img.width()), min(box.height() - 4, img.height())
            left = max(0, min(img.width() - w, round(self._zoom[0] * img.width() - w / 2)))
            top = max(0, min(img.height() - h, round(self._zoom[1] * img.height() - h / 2)))
            pm = QPixmap.fromImage(img.copy(QRect(left, top, w, h)))
            self._mark_faces(pm, path, img.width(), img.height(), left, top)
            self.preview.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            key = (path, box.width(), box.height())
            if self._small is None or self._small[0] != key:
                img = cull.read_small(path, max(480, box.width(), box.height()))
                if img.isNull():
                    self.preview.setPixmap(QPixmap())
                    self.preview.setText("Không đọc được ảnh này")
                    return
                self._small = (key, img.scaled(max(100, box.width() - 4), max(100, box.height() - 4),
                                               Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))
            pm = QPixmap.fromImage(self._small[1])
            self._mark_faces(pm, path, pm.width(), pm.height())
            self.preview.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview.setPixmap(pm)

    def _mark_faces(self, pm: QPixmap, path: str, full_w: int, full_h: int, left: int = 0, top: int = 0):
        """Khoanh cam các khuôn mặt máy nghi nhắm mắt (toạ độ tỷ lệ -> điểm ảnh của vùng đang hiện)."""
        boxes = (self.info.get(path) or {}).get("closed") or []
        if not boxes:
            return
        qp = QPainter(pm)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.setPen(QPen(QColor("#F97316"), max(2, pm.width() // 400)))
        for x, y, w, h in boxes:
            qp.drawRoundedRect(round(x * full_w - left - w * full_w * 0.1), round(y * full_h - top - h * full_h * 0.1),
                               round(w * full_w * 1.2), round(h * full_h * 1.2), 8, 8)
        qp.end()

    # ------------------------------------------------------------------ xóa và hoàn tác
    def delete_current(self):
        path = self.current()
        if path:
            self._delete([path])

    def delete_ticked(self):
        files = self.ticked()
        if not files:
            return
        answer = QMessageBox.question(
            self, "Xóa ảnh đã tích",
            f"Đưa {len(files)} ảnh đã tích vào Thùng rác?\nBấm Ctrl+Z để lấy lại.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self._delete(files)

    def _delete(self, paths: list[str]):
        visible = self._visible()
        cur = self.current()
        batch, failed = [], []
        for path in paths:
            trashed = move_to_trash(path)
            if trashed is None:
                failed.append(os.path.basename(path))
            else:
                batch.append((path, trashed))
        gone = {p for p, _ in batch}
        if gone:
            self._undo.append(batch)
            # ảnh sẽ xem tiếp: ảnh còn lại đứng sau ảnh đang xem, hết thì lùi về trước
            nxt = cur
            if cur in gone:
                i = visible.index(cur)
                rest = [p for p in visible[i:] if p not in gone] or [p for p in visible[:i][::-1] if p not in gone]
                nxt = rest[0] if rest else ""
            self.file_list.blockSignals(True)
            for path in gone:
                self.file_list.takeItem(self.file_list.row(self._items.pop(path)))
                self.info.pop(path, None)
            self.files = [p for p in self.files if p not in gone]
            self.file_list.blockSignals(False)
            if nxt:
                self.select(nxt)
            self._regroup()
            self._on_selection()
            self.toast.emit(f"Đã đưa {len(gone)} ảnh vào Thùng rác. Bấm Ctrl+Z để lấy lại.")
        if failed:
            QMessageBox.warning(self, "Chưa xóa được",
                                "Không đưa được vào Thùng rác (ảnh vẫn còn nguyên):\n" + "\n".join(failed[:12]))

    def undo(self):
        if not self._undo:
            return
        batch = self._undo.pop()
        back = [p for p, t in batch if restore_from_trash(t, p)]
        self.file_list.blockSignals(True)
        for path in back:
            self.files.append(path)
        self.files.sort()
        for path in back:
            info = cull.analyse_file(path)
            item = self._make_item(path)
            if info is not None:
                self.info[path] = info
                item.setIcon(QIcon(QPixmap.fromImage(cull.read_small(path, THUMB_W * 2)).scaled(
                    THUMB_W, THUMB_H, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)))
            self.file_list.insertItem(self.files.index(path), item)
        self.file_list.blockSignals(False)
        self._regroup()
        if back:
            self.select(back[0])
            self.toast.emit(f"Đã lấy lại {len(back)} ảnh.")
        if len(back) < len(batch):
            self.toast.emit(f"Còn {len(batch) - len(back)} ảnh không lấy lại được tại đây: mở Thùng rác của Windows.")
        self._on_selection()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = self.width() < 1180
        self.left_panel.setFixedWidth(200 if narrow else 292)
        self.list_hint.setVisible(not narrow)
        self.btn_pick.setText("Chọn thư mục…" if narrow else "Chọn thư mục ảnh…")
        self.btn_use_src.setText("Dùng nguồn" if narrow else "Dùng thư mục nguồn")
        self.btn_tick.setText("Tích" if narrow else "Tích ảnh gợi ý")
        self.btn_undo.setText("Hoàn tác" if narrow else "Hoàn tác (Ctrl+Z)")
        self.btn_delete.setText("Xóa (Delete)" if narrow else "Xóa ảnh này (Delete)")
        self.timer.start(120)
