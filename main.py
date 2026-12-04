"""Phần mềm đổi tên file hàng loạt – PySide6, phong cách macOS.

Chạy:  python main.py
"""

from __future__ import annotations

import csv
import datetime as _dt
import os
import sys
from dataclasses import asdict

from PySide6.QtCore import QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QIcon, QKeySequence, QPainter, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QProgressBar, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSpinBox,
    QStackedWidget, QTableView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
    QGraphicsDropShadowEffect,
)

import renamer as rn
from widgets import FloatBox, IntBox
from history import list_runs, undo_run
from model import FILTERS, DiffDelegate, PlanModel, PlanProxy
from splash import SplashWindow
from stamp_page import StampPage
from crop_page import CropPage
from color_page import ColorPage
from cull_page import CullPage
from guide import GuideBar
from store import ProfileStore, SettingsStore
from theme import build_style
from workers import PlanWorker, RenameWorker

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):
    # Bản đóng gói: phông nằm trong gói (_MEIPASS); dữ liệu người dùng ghi vào AppData
    # vì thư mục cài đặt (Program Files) không cho ghi.
    RES_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
    DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Đổi tên và cắt ảnh")
    os.makedirs(DATA_DIR, exist_ok=True)
else:
    RES_DIR = DATA_DIR = BASE_DIR
FONT_DIR = os.path.join(RES_DIR, "fonts")
ASSETS_DIR = os.path.join(RES_DIR, "assets")
LOG_DIR = os.path.join(DATA_DIR, "logs")
PROFILE_FILE = os.path.join(DATA_DIR, "profiles.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
FONT_FAMILY_PREFERRED = "Be Vietnam Pro"
FONT_FAMILY_FALLBACK = "Segoe UI"

# Thứ tự trang trong thanh bên và trong ngăn xếp trang
PAGE_HOME, PAGE_RENAME, PAGE_CHECK, PAGE_CULL, PAGE_STAMP, PAGE_COLOR, PAGE_CROP, PAGE_HISTORY = range(8)

MODE_PAGE = {"replace_all": 0, "prefix": 1, "suffix": 2, "find_replace": 3,
             "delete": 4, "case": 5, "template": 6}
NO_PROFILE = "— Tùy chỉnh —"


def ui_point_size(app: QApplication) -> float:
    """Cỡ chữ giao diện theo chiều cao vùng làm việc của màn hình (đã trừ thanh tác vụ)."""
    screen = app.primaryScreen()
    h = screen.availableGeometry().height() if screen else 900
    if h <= 720:
        return 8.5
    if h <= 800:
        return 9
    if h <= 900:
        return 9.5
    if h <= 1000:
        return 10
    return 10.5


def load_app_font(app: QApplication) -> str:
    """Nạp phông Be Vietnam Pro từ fonts/ (nếu có) hoặc dùng phông hệ thống."""
    if os.path.isdir(FONT_DIR):
        for name in sorted(os.listdir(FONT_DIR)):
            if name.lower().endswith((".ttf", ".otf")):
                QFontDatabase.addApplicationFont(os.path.join(FONT_DIR, name))
    families = QFontDatabase.families()
    family = FONT_FAMILY_PREFERRED if FONT_FAMILY_PREFERRED in families else FONT_FAMILY_FALLBACK
    font = QFont(family, ui_point_size(app))
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    return family


def _nav_icon(kind: str, color: str) -> QIcon:
    """Vẽ icon vector tối giản, sắc nét cho thanh điều hướng."""
    pm = QPixmap(20, 20)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if kind == "home":
        p.drawLine(3, 9, 10, 3)
        p.drawLine(10, 3, 17, 9)
        p.drawRect(5, 9, 10, 8)
    elif kind == "rename":
        p.drawRoundedRect(3, 5, 14, 10, 2, 2)
        p.drawLine(6, 10, 11, 10)
        p.drawLine(14, 7, 14, 13)
    elif kind == "check":
        p.drawRoundedRect(3, 3, 14, 14, 3, 3)
        p.drawLine(6, 10, 9, 13)
        p.drawLine(9, 13, 14, 7)
    elif kind == "cull":
        p.drawLine(3, 4, 17, 4)
        p.drawLine(3, 4, 8, 10)
        p.drawLine(17, 4, 12, 10)
        p.drawLine(8, 10, 8, 16)
        p.drawLine(12, 10, 12, 14)
        p.drawLine(8, 16, 12, 14)
    elif kind == "stamp":
        p.drawRoundedRect(3, 4, 14, 12, 2, 2)
        p.drawEllipse(6, 7, 3, 3)
        p.drawLine(5, 14, 10, 10)
        p.drawLine(10, 10, 15, 14)
    elif kind == "color":
        p.drawEllipse(3, 3, 14, 14)
        p.drawLine(10, 3, 10, 17)
        p.drawLine(3, 10, 17, 10)
    elif kind == "crop":
        p.drawLine(6, 3, 6, 14)
        p.drawLine(6, 14, 17, 14)
        p.drawLine(3, 6, 14, 6)
        p.drawLine(14, 6, 14, 17)
    elif kind == "history":
        p.drawArc(4, 4, 12, 12, 30 * 16, 290 * 16)
        p.drawLine(10, 7, 10, 10)
        p.drawLine(10, 10, 13, 12)
    p.end()
    return QIcon(pm)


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


def _seg(text: str, group: QButtonGroup, checked: bool = False) -> QPushButton:
    btn = QPushButton(text, objectName="seg")
    btn.setCheckable(True)
    btn.setChecked(checked)
    group.addButton(btn)
    return btn


def _combo(items: list[tuple[str, str]]) -> QComboBox:
    combo = QComboBox()
    for label, data in items:
        combo.addItem(label, data)
    return combo


class HomeCard(QFrame):
    """Thẻ chức năng trên trang chủ, bấm vào để mở chức năng."""

    clicked = Signal()

    def __init__(self, title: str, desc: str, tag: str = ""):
        super().__init__(objectName="homeCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(260, 175)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)
        if tag:
            row = QHBoxLayout()
            badge = QLabel(tag)
            badge.setProperty("role", "badge")
            row.addWidget(badge)
            row.addStretch(1)
            lay.addLayout(row)
        t = QLabel(title)
        t.setProperty("role", "section")
        t.setWordWrap(True)
        lay.addWidget(t)
        lay.addWidget(_muted(desc))
        lay.addStretch(1)
        open_lbl = QLabel("Mở chức năng →")
        open_lbl.setStyleSheet("color: #2563EB; font-weight: 700; font-size: 12.5px;")
        lay.addWidget(open_lbl)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ĐỔI TÊN FILE HÀNG LOẠT")
        # Kích thước theo vùng làm việc thực tế của màn hình, để luôn vừa khung hình
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, int(avail.width() * 0.94)), min(960, int(avail.height() * 0.92)))
        self.setMinimumSize(min(1024, avail.width()), min(600, avail.height()))
        self.setAcceptDrops(True)

        self.profiles = ProfileStore(PROFILE_FILE)
        self.settings = SettingsStore(SETTINGS_FILE)
        self.src_folder = ""
        self.dest_folder = ""
        self.model = PlanModel()
        self.proxy = PlanProxy()
        self.proxy.setSourceModel(self.model)
        self.plan_gen = 0
        self.plan_dirty = False           # thiết lập đã đổi mà bảng xem trước chưa tính lại xong
        self.plan_workers: list[PlanWorker] = []
        self.rename_worker: RenameWorker | None = None
        self.hist_runs: list[dict] = []

        self.plan_timer = QTimer(self)
        self.plan_timer.setSingleShot(True)
        self.plan_timer.setInterval(300)           # chờ người dùng ngừng gõ rồi mới tính lại
        self.plan_timer.timeout.connect(self._start_plan)

        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(lambda: self.toast_label.hide())

        self._build_ui()
        self._apply_card_shadows()
        self._connect()
        self._refresh_recent()
        self._refresh_profiles()
        self._refresh_history()
        self._update_mode_page()
        self._update_numbering_enabled()
        self._update_summary()

    # ================================================================ dựng giao diện
    def _build_ui(self):
        central = QWidget(objectName="root")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(14)

        # Thanh bên hiện đại
        side = QFrame(objectName="sidebarShell")
        side.setFixedWidth(224)
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(12, 16, 12, 14)
        side_lay.setSpacing(10)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        brand_logo = QLabel()
        brand_icon_path = os.path.join(ASSETS_DIR, "logo_48.png")
        if os.path.isfile(brand_icon_path):
            brand_logo.setPixmap(QPixmap(brand_icon_path).scaled(34, 34, Qt.AspectRatioMode.KeepAspectRatio,
                                                                 Qt.TransformationMode.SmoothTransformation))
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        bt = QLabel("Đổi tên & Ảnh", objectName="brandTitle")
        bs = QLabel("Xử lý hàng loạt", objectName="brandSub")
        brand_text.addWidget(bt)
        brand_text.addWidget(bs)
        brand.addWidget(brand_logo)
        brand.addLayout(brand_text, 1)
        side_lay.addLayout(brand)

        self.sidebar = QListWidget(objectName="sidebar")
        self.sidebar.setIconSize(QSize(18, 18))
        self._nav_items = [
            ("home", "Trang chủ"),
            ("rename", "Đổi tên"),
            ("check", "Kiểm tra quy chuẩn"),
            ("cull", "Lọc ảnh"),
            ("stamp", "Đóng dấu ảnh"),
            ("color", "Chỉnh màu ảnh"),
            ("crop", "Crop ảnh"),
            ("history", "Lịch sử"),
        ]
        for _, label in self._nav_items:
            self.sidebar.addItem(QListWidgetItem(label))
        self._refresh_nav_icons(bool(self.settings.get("dark", False)))
        self.sidebar.setCurrentRow(PAGE_HOME)
        side_lay.addWidget(self.sidebar, 1)

        self.chk_dark = QCheckBox("Chế độ tối")
        self.chk_dark.setChecked(bool(self.settings.get("dark", False)))
        side_lay.addWidget(self.chk_dark)
        self.btn_fullscreen = QPushButton("Toàn màn hình (F11)")
        side_lay.addWidget(self.btn_fullscreen)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._page_home())
        self.stack.addWidget(self._page_rename())
        self.stack.addWidget(self._page_check())
        self.cull_page = CullPage(lambda: self.src_folder, settings=self.settings)
        self.cull_page.toast.connect(self.toast)
        self.stack.addWidget(self.cull_page)
        self.stamp_page = StampPage(lambda: self.src_folder, settings=self.settings)
        self.stamp_page.toast.connect(self.toast)
        self.stack.addWidget(self.stamp_page)
        self.color_page = ColorPage(lambda: self.src_folder, settings=self.settings)
        self.color_page.toast.connect(self.toast)
        self.stack.addWidget(self.color_page)
        self.crop_page = CropPage(lambda: self.src_folder, settings=self.settings)
        self.crop_page.toast.connect(self.toast)
        self.stack.addWidget(self.crop_page)
        self.stack.addWidget(self._page_history())
        self.guides = {}
        for key, page in (("cull", self.cull_page), ("stamp", self.stamp_page), ("color", self.color_page),
                          ("crop", self.crop_page)):
            self.guides[key] = GuideBar(key, settings=self.settings)
            page.layout().insertWidget(1, self.guides[key])      # ngay dưới tiêu đề trang

        root.addWidget(side)
        root.addWidget(self.stack, 1)

        # Thông báo nổi (toast) ở góc trên bên phải
        self.toast_label = QLabel(central, objectName="toast")
        self.toast_label.hide()

    def _refresh_nav_icons(self, dark: bool):
        color = "#CBD5E1" if dark else "#475569"
        for i, (kind, _) in enumerate(self._nav_items):
            self.sidebar.item(i).setIcon(_nav_icon(kind, color))

    def _page_home(self) -> QWidget:
        """Trang chủ: người dùng tự chọn chức năng, không có hộp thoại nào hiện khi mở phần mềm."""
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(16)

        hero = QFrame(objectName="heroCard")
        hero_lay = QHBoxLayout(hero)
        hero_lay.setContentsMargins(24, 22, 24, 22)
        hero_lay.setSpacing(18)
        logo = QLabel()
        logo_path = os.path.join(ASSETS_DIR, "logo_256.png")
        if os.path.isfile(logo_path):
            logo.setPixmap(QPixmap(logo_path).scaled(76, 76, Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
        head_text = QVBoxLayout()
        head_text.setSpacing(6)
        title = QLabel("STUDIO ĐỔI TÊN & XỬ LÝ ẢNH")
        title.setProperty("role", "heroTitle")
        head_text.addWidget(title)
        head_text.addWidget(_muted("Chọn một chức năng để bắt đầu. Hỗ trợ kéo thả thư mục trực tiếp vào cửa sổ và tự động ghi nhớ thiết lập đóng dấu, cắt ảnh."))
        badge_row = QHBoxLayout()
        badge = QLabel("Tự động lưu cấu hình · An toàn & Hoàn tác")
        badge.setProperty("role", "badge")
        badge_row.addWidget(badge)
        badge_row.addStretch(1)
        head_text.addLayout(badge_row)
        hero_lay.addWidget(logo)
        hero_lay.addLayout(head_text, 1)
        v.addWidget(hero)

        items = [
            ("Đổi tên file hàng loạt", "Đổi tên, đánh số lại, sắp xếp A → Z. Xem trước diff ký tự trước khi đổi và hoàn tác an toàn.", PAGE_RENAME, "ĐỔI TÊN"),
            ("Kiểm tra quy chuẩn", "Quét thư mục để tìm file có dấu, khoảng trắng, ký tự lạ hoặc vượt độ dài quy chuẩn.", PAGE_CHECK, "KIỂM TRA"),
            ("Lọc ảnh", "Xem lần lượt, bấm Delete để loại ảnh hỏng. Máy gợi ý ảnh mờ, nhòe, cháy sáng và ảnh chụp liên tiếp.", PAGE_CULL, "LỌC ẢNH"),
            ("Đóng dấu ảnh", "Đóng chữ hoặc logo PNG lên ảnh, kéo thả vị trí tự do, nhớ vị trí và giữ nguyên kích thước gốc.", PAGE_STAMP, "ĐÓNG DẤU"),
            ("Chỉnh màu ảnh", "Máy tự chỉnh ảnh tối, nhạt màu, kém nét; tinh chỉnh; sao chép và dán cho cả loạt ảnh, xuất rất nhanh.", PAGE_COLOR, "CHỈNH MÀU"),
            ("Crop ảnh về cùng tỷ lệ", "Cắt cả thư mục về một tỷ lệ: vuông, dọc, ngang, 16:9, 16:10… hoặc thêm nền vừa trọn ảnh.", PAGE_CROP, "CẮT ẢNH"),
            ("Lịch sử đổi tên", "Xem lại nhật ký các lần đổi tên trước đây và hoàn tác chỉ với một lần bấm.", PAGE_HISTORY, "LỊCH SỬ"),
        ]
        quick = QFrame(objectName="card")
        q = QVBoxLayout(quick)
        q.setContentsMargins(16, 12, 16, 12)
        q.setSpacing(8)
        head = QLabel("Mới dùng lần đầu? Xử lý một bộ ảnh theo thứ tự sau, bấm vào bước để mở:")
        head.setProperty("role", "section")
        head.setWordWrap(True)
        q.addWidget(head)
        flow = QHBoxLayout()
        flow.setSpacing(8)
        for i, (text, index) in enumerate((("Lọc ảnh hỏng", PAGE_CULL), ("Làm đều sáng, màu", PAGE_COLOR),
                                           ("Đóng dấu", PAGE_STAMP), ("Cắt tỷ lệ", PAGE_CROP),
                                           ("Đổi tên", PAGE_RENAME)), 1):
            step = QPushButton(f"{i}.  {text}  →" if i < 5 else f"{i}.  {text}", objectName="primary" if i == 1 else "")
            step.setCursor(Qt.CursorShape.PointingHandCursor)
            step.clicked.connect(lambda _=False, idx=index: self.sidebar.setCurrentRow(idx))
            flow.addWidget(step, 1)
        q.addLayout(flow)
        v.addWidget(quick)

        grid = QGridLayout()
        grid.setSpacing(14)
        for i, (name, desc, page_index, tag) in enumerate(items):
            card = HomeCard(name, desc, tag=tag)
            card.clicked.connect(lambda idx=page_index: self.sidebar.setCurrentRow(idx))
            grid.addWidget(card, i // 3, i % 3)
        v.addLayout(grid)
        v.addStretch(1)
        # màn hình thấp: cuộn trang chủ thay vì ép các thẻ chức năng chồng lên nhau
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def _page_rename(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)

        title = QLabel("ĐỔI TÊN FILE HÀNG LOẠT")
        title.setProperty("role", "title")
        v.addWidget(title)
        v.addWidget(_muted("Xem trước từng tên trước khi đổi. Kéo thả thư mục vào cửa sổ để chọn nhanh."))

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._rename_left(), 0)
        body.addWidget(self._rename_right(), 1)
        v.addLayout(body, 1)
        v.addWidget(self._rename_bottom())
        return page

    def _rename_left(self) -> QScrollArea:
        col = QWidget()
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 4, 0)
        v.setSpacing(12)

        # 1 · Nguồn
        f, lay = _card("1 · Nguồn")
        self.recent_combo = QComboBox()
        lay.addWidget(self.recent_combo)
        row = QHBoxLayout()
        self.src_edit = QLineEdit(readOnly=True, placeholderText="Chưa chọn thư mục (Ctrl+O)")
        self.src_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_src = QPushButton("Chọn…")
        row.addWidget(self.src_edit, 1)
        row.addWidget(self.btn_src)
        lay.addLayout(row)
        self.count_label = _muted("Chưa có file nào")
        lay.addWidget(self.count_label)
        self.chk_subfolders = QCheckBox("Bao gồm thư mục con")
        self.chk_keep = QCheckBox("Giữ cấu trúc thư mục khi xuất ra")
        self.chk_keep.setChecked(True)
        self.sort_combo = _combo([(label, key) for key, label in rn.SORT_MODES.items()])
        lay.addWidget(self.chk_subfolders)
        lay.addWidget(self.chk_keep)
        form = QFormLayout()
        form.addRow("Sắp xếp:", self.sort_combo)
        lay.addLayout(form)
        self.chk_same = QCheckBox("Đổi tên ngay tại thư mục nguồn")
        lay.addWidget(self.chk_same)
        row2 = QHBoxLayout()
        self.dest_edit = QLineEdit(readOnly=True, placeholderText="Nơi xuất file ra")
        self.dest_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_dest = QPushButton("Chọn…")
        row2.addWidget(self.dest_edit, 1)
        row2.addWidget(self.btn_dest)
        lay.addLayout(row2)
        v.addWidget(f)

        # 2 · Quy chuẩn (hồ sơ + chế độ)
        f, lay = _card("2 · Quy chuẩn đặt tên")
        prow = QHBoxLayout()
        self.profile_combo = QComboBox()
        self.profile_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_save_profile = QPushButton("Lưu mẫu…")
        self.btn_del_profile = QPushButton("Xóa")
        prow.addWidget(self.profile_combo, 1)
        prow.addWidget(self.btn_save_profile)
        prow.addWidget(self.btn_del_profile)
        lay.addLayout(prow)
        self.mode_combo = _combo([(label, key) for key, label in rn.MODES.items()])
        lay.addWidget(self.mode_combo)
        self.stack_modes = QStackedWidget()
        for page in (self._mode_replace_all(), self._mode_prefix(), self._mode_suffix(),
                     self._mode_find_replace(), self._mode_delete(), self._mode_case(),
                     self._mode_template()):
            self.stack_modes.addWidget(page)
        lay.addWidget(self.stack_modes)
        v.addWidget(f)

        # 3 · Tùy chọn chung
        f, lay = _card("3 · Tùy chọn chung")
        self.chk_diacritics = QCheckBox("Bỏ dấu tiếng Việt")
        self.chk_trim = QCheckBox("Gộp khoảng trắng thừa")
        self.chk_trim.setToolTip("Bỏ khoảng trắng đầu và cuối, gộp khoảng trắng liên tiếp thành một")
        self.chk_trim.setChecked(True)
        self.space_combo = _combo([(label, key) for key, label in rn.SPACE_MODES.items()])
        self.max_len = IntBox()
        self.max_len.setRange(0, 255)
        self.max_len.setSpecialValueText("Không giới hạn")
        self.ext_edit = QLineEdit(placeholderText="VD: jpg, png (để trống = mọi file)")
        lay.addWidget(self.chk_diacritics)
        lay.addWidget(self.chk_trim)
        form = QFormLayout()
        form.addRow("Khoảng trắng:", self.space_combo)
        form.addRow("Độ dài tối đa:", self.max_len)
        form.addRow("Chỉ lọc đuôi:", self.ext_edit)
        lay.addLayout(form)
        v.addWidget(f)

        # 4 · Số thứ tự
        f, lay = _card("4 · Số thứ tự")
        self.renum_combo = _combo([(label, key) for key, label in rn.RENUMBER_MODES.items()])
        self.renum_combo.setToolTip("Dùng sau khi đã xóa bớt file, để số thứ tự liền mạch không bị khuyết")
        lay.addWidget(QLabel("Đánh số lại:"))
        lay.addWidget(self.renum_combo)
        self.chk_numbering = QCheckBox("Thêm số thứ tự vào tên")
        self.num_start = IntBox(); self.num_start.setRange(0, 10_000_000); self.num_start.setValue(1)
        self.num_step = IntBox(); self.num_step.setRange(1, 10_000); self.num_step.setValue(1)
        self.num_pad = IntBox(); self.num_pad.setRange(1, 10); self.num_pad.setValue(3)
        self.num_pos = _combo([(label, key) for key, label in rn.NUMBER_POSITIONS.items()])
        self.num_sep = QLineEdit("_", placeholderText="VD: _ hoặc - (để trống nếu không cần)")
        self.num_sep.setMaxLength(5)
        lay.addWidget(self.chk_numbering)
        form = QFormLayout()
        form.addRow("Bắt đầu từ:", self.num_start)
        form.addRow("Bước nhảy:", self.num_step)
        form.addRow("Số chữ số:", self.num_pad)
        form.addRow("Vị trí số:", self.num_pos)
        form.addRow("Ký tự nối tên và số:", self.num_sep)
        lay.addLayout(form)
        self.num_example = _muted("")
        lay.addWidget(self.num_example)
        v.addWidget(f)
        v.addStretch(1)

        # Combo box không được đòi chiều rộng theo nội dung dài nhất, nếu không cột trái bị tràn.
        for combo in col.findChildren(QComboBox):
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        self.left_panel = QScrollArea()
        self.left_panel.setWidgetResizable(True)
        self.left_panel.setFrameShape(QFrame.Shape.NoFrame)
        self.left_panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.left_panel.setWidget(col)
        self.left_panel.setFixedWidth(352)
        return self.left_panel

    # Các trang chế độ đổi tên (giữ nguyên như bản trước, gom lại cho gọn)
    def _mode_replace_all(self) -> QWidget:
        self.new_name_edit = QLineEdit(placeholderText="VD: Ảnh du lịch")
        return self._form_page([("Tên mới:", self.new_name_edit)])

    def _mode_prefix(self) -> QWidget:
        self.prefix_edit = QLineEdit(placeholderText="VD: IMG_")
        return self._form_page([("Tiền tố:", self.prefix_edit)])

    def _mode_suffix(self) -> QWidget:
        self.suffix_edit = QLineEdit(placeholderText="VD: _final")
        return self._form_page([("Hậu tố:", self.suffix_edit)])

    def _mode_find_replace(self) -> QWidget:
        self.find_edit = QLineEdit(placeholderText="Chuỗi cần tìm")
        self.replace_edit = QLineEdit(placeholderText="Thay bằng (để trống = xóa)")
        self.match_case = QCheckBox("Phân biệt hoa thường")
        page = self._form_page([("Tìm:", self.find_edit), ("Thay bằng:", self.replace_edit)])
        page.layout().addRow(self.match_case)
        return page

    def _mode_delete(self) -> QWidget:
        self.del_first = IntBox(); self.del_first.setRange(0, 255)
        self.del_last = IntBox(); self.del_last.setRange(0, 255)
        self.del_text = QLineEdit(placeholderText="Đoạn chữ cần xóa")
        return self._form_page([("Xóa N ký tự đầu:", self.del_first),
                                ("Xóa N ký tự cuối:", self.del_last),
                                ("Xóa đoạn chữ:", self.del_text)])

    def _mode_case(self) -> QWidget:
        self.case_combo = _combo([(label, key) for key, label in rn.CASE_MODES.items()])
        self.case_combo.setCurrentIndex(1)
        return self._form_page([("Kiểu chữ:", self.case_combo)])

    def _mode_template(self) -> QWidget:
        self.template_edit = QLineEdit("{ten}_{stt}", placeholderText="VD: {ten}_{stt}")
        page = self._form_page([("Mẫu tên:", self.template_edit)])
        page.layout().addRow(_muted(f"Ký hiệu: {rn.TEMPLATE_TOKENS}"))
        return page

    def _form_page(self, rows) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 4, 0, 0)
        for label, widget in rows:
            f.addRow(label, widget)
        return w

    def _rename_right(self) -> QFrame:
        f, lay = _card()
        top = QHBoxLayout()
        top.setSpacing(6)
        self.filter_group = QButtonGroup(self)
        self.filter_buttons: dict[str, QPushButton] = {}
        for key, label in FILTERS:
            btn = _seg(label, self.filter_group, checked=(key == "all"))
            btn.clicked.connect(lambda _=False, k=key: self.proxy.set_status(k))
            self.filter_buttons[key] = btn
            top.addWidget(btn)
        top.addStretch(1)
        lay.addLayout(top)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self._configure_table(self.table)
        lay.addWidget(self.table, 1)

        prog = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.btn_cancel = QPushButton("Hủy", objectName="danger")
        self.btn_cancel.setVisible(False)
        prog.addWidget(self.progress, 1)
        prog.addWidget(self.btn_cancel)
        lay.addLayout(prog)

        # Dòng trạng thái ở hàng riêng để không bị cắt khi màn hình hẹp
        self.status_label = QLabel("Chọn thư mục để bắt đầu.", objectName="statusBar")
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)
        bottom = QHBoxLayout()
        self.search_edit = QLineEdit(placeholderText="Tìm tên gốc…")
        self.search_edit.setFixedWidth(220)
        self.search_edit.textChanged.connect(self.proxy.set_text)
        self.btn_zoom = QPushButton("Phóng to")
        self.btn_export = QPushButton("Xuất danh sách…")
        bottom.addWidget(self.search_edit)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_zoom)
        bottom.addWidget(self.btn_export)
        lay.addLayout(bottom)
        return f

    def _configure_table(self, view: QTableView) -> None:
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        view.setAlternatingRowColors(True)
        view.setShowGrid(False)
        view.verticalHeader().setVisible(False)
        view.verticalHeader().setDefaultSectionSize(34)
        view.setItemDelegateForColumn(2, DiffDelegate(view))
        view.setItemDelegateForColumn(3, DiffDelegate(view))
        hdr = view.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        view.setColumnWidth(0, 40)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

    def _rename_bottom(self) -> QFrame:
        f = QFrame(objectName="card")
        h = QHBoxLayout(f)
        h.setContentsMargins(16, 10, 16, 10)
        h.setSpacing(14)
        self.mode_group = QButtonGroup(self)
        self.btn_copy = _seg("Sao chép", self.mode_group, checked=True)
        self.btn_copy.setToolTip("Giữ nguyên file gốc, tạo bản đã đổi tên ở nơi xuất")
        self.btn_move = _seg("Di chuyển", self.mode_group)
        self.btn_move.setToolTip("Chuyển file sang nơi xuất với tên mới")
        h.addWidget(self.btn_copy)
        h.addWidget(self.btn_move)
        self.chk_open_dest = QCheckBox("Mở thư mục đích")
        self.chk_open_dest.setChecked(True)
        self.chk_txt = QCheckBox("Nhật ký .txt")
        self.chk_txt.setChecked(True)
        h.addWidget(self.chk_open_dest)
        h.addWidget(self.chk_txt)
        h.addStretch(1)
        self.btn_undo = QPushButton("Hoàn tác")
        self.btn_undo.setToolTip("Hoàn tác lần đổi tên gần nhất (Ctrl+Shift+Z)")
        self.btn_refresh = QPushButton("Làm mới")
        self.btn_rename = QPushButton("Đổi tên", objectName="primary")
        h.addWidget(self.btn_undo)
        h.addWidget(self.btn_refresh)
        h.addWidget(self.btn_rename)
        return f

    def _page_check(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        title = QLabel("KIỂM TRA QUY CHUẨN")
        title.setProperty("role", "title")
        v.addWidget(title)
        v.addWidget(_muted("Quét thư mục để tìm file chưa đạt quy chuẩn đặt tên, rồi đưa sang trang Đổi tên để sửa."))

        f, lay = _card()
        row = QHBoxLayout()
        self.check_edit = QLineEdit(readOnly=True, placeholderText="Chưa chọn thư mục")
        self.check_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_check_pick = QPushButton("Chọn thư mục…")
        row.addWidget(self.check_edit, 1)
        row.addWidget(self.btn_check_pick)
        lay.addLayout(row)
        self.check_boxes: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        for i, (key, label) in enumerate(rn.AUDIT_CHECKS.items()):
            cb = QCheckBox(label)
            cb.setChecked(key != "length")
            self.check_boxes[key] = cb
            grid.addWidget(cb, i // 3, i % 3)
        lay.addLayout(grid)
        opts = QHBoxLayout()
        self.check_recursive = QCheckBox("Bao gồm thư mục con")
        self.check_max = IntBox()
        self.check_max.setRange(10, 255)
        self.check_max.setValue(60)
        opts.addWidget(self.check_recursive)
        opts.addWidget(QLabel("Độ dài tối đa:"))
        opts.addWidget(self.check_max)
        opts.addStretch(1)
        self.btn_scan = QPushButton("Quét", objectName="primary")
        self.btn_to_rename = QPushButton("Đưa sang Đổi tên")
        opts.addWidget(self.btn_to_rename)
        opts.addWidget(self.btn_scan)
        lay.addLayout(opts)
        v.addWidget(f)

        f2, lay2 = _card()
        self.check_summary = _muted("Chưa quét.")
        lay2.addWidget(self.check_summary)
        self.check_table = QTableWidget(0, 2)
        self.check_table.setHorizontalHeaderLabels(["Tên file", "Vấn đề"])
        self.check_table.verticalHeader().setVisible(False)
        self.check_table.verticalHeader().setDefaultSectionSize(34)
        self.check_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.check_table.setShowGrid(False)
        self.check_table.setAlternatingRowColors(True)
        self.check_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.check_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        lay2.addWidget(self.check_table, 1)
        v.addWidget(f2, 1)
        return page

    def _page_history(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        title = QLabel("LỊCH SỬ ĐỔI TÊN")
        title.setProperty("role", "title")
        v.addWidget(title)
        v.addWidget(_muted("Mỗi lần đổi tên được lưu lại. Có thể hoàn tác lần đổi tên bất kỳ còn khả dụng."))

        f, lay = _card()
        self.hist_table = QTableWidget(0, 6)
        self.hist_table.setHorizontalHeaderLabels(["Thời gian", "Từ thư mục", "Tới thư mục", "Thành công", "Bản sao", "Trạng thái"])
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.verticalHeader().setDefaultSectionSize(34)
        self.hist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.hist_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.hist_table.setShowGrid(False)
        self.hist_table.setAlternatingRowColors(True)
        hdr = self.hist_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.hist_table.setColumnWidth(0, 160)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col, width in ((3, 90), (4, 70), (5, 130)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.hist_table.setColumnWidth(col, width)
        lay.addWidget(self.hist_table, 1)
        row = QHBoxLayout()
        self.btn_hist_undo = QPushButton("Hoàn tác lần chọn", objectName="primary")
        self.btn_hist_refresh = QPushButton("Làm mới")
        self.btn_open_logs = QPushButton("Mở thư mục nhật ký")
        row.addStretch(1)
        row.addWidget(self.btn_open_logs)
        row.addWidget(self.btn_hist_refresh)
        row.addWidget(self.btn_hist_undo)
        lay.addLayout(row)
        v.addWidget(f, 1)
        return page

    # ================================================================ kết nối sự kiện
    def _connect(self):
        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.chk_dark.toggled.connect(self._toggle_dark)
        self.btn_fullscreen.clicked.connect(self._toggle_fullscreen)

        self.recent_combo.activated.connect(self._on_recent_chosen)
        self.btn_src.clicked.connect(self.choose_source)
        self.btn_dest.clicked.connect(self.choose_dest)
        self.chk_same.toggled.connect(self._on_same_folder)
        self.chk_subfolders.toggled.connect(self.schedule_plan)
        self.chk_keep.toggled.connect(self.schedule_plan)
        self.sort_combo.currentIndexChanged.connect(self.schedule_plan)

        self.profile_combo.activated.connect(self._on_profile_chosen)
        self.btn_save_profile.clicked.connect(self._save_profile)
        self.btn_del_profile.clicked.connect(self._delete_profile)
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)

        for w in (self.new_name_edit, self.prefix_edit, self.suffix_edit, self.find_edit,
                  self.replace_edit, self.del_text, self.template_edit, self.num_sep, self.ext_edit):
            w.textChanged.connect(self.schedule_plan)
        for w in (self.match_case, self.chk_diacritics, self.chk_trim, self.chk_numbering):
            w.toggled.connect(self.schedule_plan)
        for w in (self.del_first, self.del_last, self.max_len, self.num_start,
                  self.num_step, self.num_pad):
            w.valueChanged.connect(self.schedule_plan)
        for w in (self.space_combo, self.case_combo, self.num_pos):
            w.currentIndexChanged.connect(self.schedule_plan)
        self.chk_numbering.toggled.connect(self._update_numbering_enabled)
        self.num_sep.textEdited.connect(self._auto_enable_numbering)
        for w in (self.num_start, self.num_step, self.num_pad):
            w.valueChanged.connect(self._update_num_example)
        self.num_pos.currentIndexChanged.connect(self._update_num_example)
        self.new_name_edit.textChanged.connect(self._update_num_example)
        self.renum_combo.currentIndexChanged.connect(self.schedule_plan)
        self.renum_combo.currentIndexChanged.connect(self._update_numbering_enabled)

        self.model.changed.connect(self._update_summary)
        self.proxy.layoutChanged.connect(self._update_summary)
        self.btn_rename.clicked.connect(self.run_rename)
        self.btn_cancel.clicked.connect(self._cancel_run)
        self.btn_undo.clicked.connect(self.undo_latest)
        self.btn_refresh.clicked.connect(self.schedule_plan)
        self.btn_zoom.clicked.connect(self._zoom)
        self.btn_export.clicked.connect(self._export)

        self.btn_check_pick.clicked.connect(self._pick_check_folder)
        self.btn_scan.clicked.connect(self._scan)
        self.btn_to_rename.clicked.connect(self._check_to_rename)

        self.btn_hist_undo.clicked.connect(self._undo_selected)
        self.btn_hist_refresh.clicked.connect(self._refresh_history)
        self.btn_open_logs.clicked.connect(self.open_logs)

        QShortcut(QKeySequence("Ctrl+O"), self).activated.connect(self.choose_source)
        QShortcut(QKeySequence("Ctrl+Return"), self).activated.connect(self.run_rename)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self).activated.connect(self.undo_latest)
        QShortcut(QKeySequence("F5"), self).activated.connect(self.schedule_plan)
        QShortcut(QKeySequence("F11"), self).activated.connect(self._toggle_fullscreen)

    def _apply_card_shadows(self):
        """Bóng đổ nhẹ cho mọi thẻ (card) để giao diện có chiều sâu, hiện đại hơn."""
        for frame in self.findChildren(QFrame):
            if frame.objectName() == "card" and frame.graphicsEffect() is None:
                eff = QGraphicsDropShadowEffect(frame)
                eff.setBlurRadius(24)
                eff.setOffset(0, 5)
                eff.setColor(QColor(15, 23, 42, 40))
                frame.setGraphicsEffect(eff)

    def _toggle_dark(self, checked: bool):
        self.settings.set("dark", checked)
        QApplication.instance().setStyleSheet(build_style(checked))
        self._refresh_nav_icons(checked)

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showMaximized()
            self.btn_fullscreen.setText("Toàn màn hình (F11)")
        else:
            self.showFullScreen()
            self.btn_fullscreen.setText("Thoát toàn màn hình (F11)")

    def closeEvent(self, event):
        running = [w for w in (self.rename_worker, self.stamp_page.worker, self.crop_page.worker,
                               self.color_page.worker) if w is not None and w.isRunning()]
        if running:
            ask = QMessageBox.question(self, "Đang xử lý",
                                       "Phần mềm đang xử lý file. Dừng lại rồi thoát?\n"
                                       "File đã xử lý xong vẫn được giữ.")
            if ask != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        for worker in running:
            worker.cancel()
        for worker in running + list(self.plan_workers):
            worker.wait()                 # đóng khi luồng còn chạy sẽ làm phần mềm sập và hỏng file
        self.stamp_page.save_state()
        self.crop_page.save_state()
        super().closeEvent(event)

    def _mode_changed(self, *_):
        self._update_mode_page()
        self.schedule_plan()

    def _update_mode_page(self):
        self.stack_modes.setCurrentIndex(MODE_PAGE.get(self.mode_combo.currentData(), 0))

    def _update_numbering_enabled(self, *_):
        on = self.chk_numbering.isChecked() or self.renum_combo.currentData() != "off"
        for w in (self.num_start, self.num_step, self.num_pad, self.num_pos):
            w.setEnabled(on)
        # Ô ký tự nối luôn gõ được. Gõ vào đây thì tự bật thêm số thứ tự.
        self.num_sep.setEnabled(True)
        self._update_num_example()

    def _auto_enable_numbering(self, *_):
        if not self.chk_numbering.isChecked():
            self.chk_numbering.setChecked(True)  # toggled sẽ gọi lại _update_numbering_enabled

    def _update_num_example(self):
        base = self.new_name_edit.text().strip() or "Tên"
        sep = self.num_sep.text()
        number = str(self.num_start.value()).zfill(self.num_pad.value())
        if not self.chk_numbering.isChecked() and self.renum_combo.currentData() == "off":
            text = f"Ví dụ, khi bật đánh số: {base}{sep}{number}.jpg"
        elif self.num_pos.currentData() == "before":
            text = f"Ví dụ: {number}{sep}{base}.jpg"
        else:
            text = f"Ví dụ: {base}{sep}{number}.jpg"
        self.num_example.setText(text)

    # ================================================================ thư mục
    def ask_folders_on_start(self):
        """Khi mở phần mềm: hỏi thư mục cần đổi tên và thư mục xuất ra."""
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục cần đổi tên file")
        if folder:
            self._set_source(folder)
            dest = QFileDialog.getExistingDirectory(
                self, "Chọn thư mục xuất file ra (Hủy để xuất ra cùng thư mục)")
            if dest:
                self._set_dest(dest)
            else:
                self.chk_same.setChecked(True)

    def choose_source(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục cần đổi tên file",
                                                  self.src_folder or "")
        if folder:
            self._set_source(folder)

    def choose_dest(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục xuất file ra",
                                                  self.dest_folder or "")
        if folder:
            self._set_dest(folder)

    def _set_source(self, folder: str):
        self.src_folder = os.path.abspath(folder)
        self.src_edit.setText(self.src_folder)
        self.settings.add_recent(self.src_folder)
        self._refresh_recent()
        if self.chk_same.isChecked():
            self._set_dest(self.src_folder)
        self.schedule_plan()

    def _set_dest(self, folder: str):
        self.dest_folder = os.path.abspath(folder)
        self.dest_edit.setText(self.dest_folder)
        self.schedule_plan()

    def _on_same_folder(self, checked: bool):
        if checked and self.src_folder:
            self._set_dest(self.src_folder)
        self.btn_dest.setEnabled(not checked)
        self.schedule_plan()

    def _on_recent_chosen(self, index: int):
        folder = self.recent_combo.itemData(index)
        if folder:
            self._set_source(folder)

    def _refresh_recent(self):
        self.recent_combo.blockSignals(True)
        self.recent_combo.clear()
        self.recent_combo.addItem("Thư mục gần đây…", "")
        for folder in self.settings.recent_folders():
            self.recent_combo.addItem(folder, folder)
        self.recent_combo.blockSignals(False)

    def current_dest(self) -> str:
        return self.src_folder if self.chk_same.isChecked() else self.dest_folder

    def collect_options(self) -> rn.Options:
        exts = [e.strip() for e in self.ext_edit.text().split(",") if e.strip()]
        return rn.Options(
            mode=self.mode_combo.currentData(),
            new_name=self.new_name_edit.text(),
            prefix=self.prefix_edit.text(),
            suffix=self.suffix_edit.text(),
            find=self.find_edit.text(),
            replace=self.replace_edit.text(),
            match_case=self.match_case.isChecked(),
            delete_first=self.del_first.value(),
            delete_last=self.del_last.value(),
            delete_text=self.del_text.text(),
            case_mode=self.case_combo.currentData(),
            template=self.template_edit.text() or "{ten}",
            remove_diacritics=self.chk_diacritics.isChecked(),
            space_mode=self.space_combo.currentData(),
            trim_spaces=self.chk_trim.isChecked(),
            max_length=self.max_len.value(),
            numbering=self.chk_numbering.isChecked(),
            num_start=self.num_start.value(),
            num_step=self.num_step.value(),
            num_pad=self.num_pad.value(),
            num_position=self.num_pos.currentData(),
            num_sep=self.num_sep.text(),
            extensions=exts,
            include_subfolders=self.chk_subfolders.isChecked(),
            keep_structure=self.chk_keep.isChecked(),
            sort_by=self.sort_combo.currentData(),
            renumber_mode=self.renum_combo.currentData(),
        )

    # ================================================================ xem trước (chạy nền)
    def schedule_plan(self, *_):
        """Hẹn tính lại kế hoạch sau 300 ms. Gõ liên tục sẽ không làm giao diện bị giật."""
        self._update_mode_page()
        self._update_numbering_enabled()
        self.plan_dirty = True
        self.plan_gen += 1                # bỏ kết quả của lần tính đang chạy dở
        self.btn_rename.setEnabled(False)
        self.plan_timer.start()

    def _start_plan(self):
        if not os.path.isdir(self.src_folder):
            self.plan_dirty = False
            self.model.set_items([])
            self._set_status("Chọn thư mục cần đổi tên để bắt đầu.")
            return
        self.plan_gen += 1
        dest = self.current_dest() or self.src_folder
        worker = PlanWorker(self.plan_gen, self.src_folder, dest, self.collect_options())
        worker.done.connect(self._on_plan_done)
        worker.finished.connect(lambda w=worker: self._drop_worker(w))
        self.plan_workers.append(worker)
        self._set_status("Đang đọc thư mục…")
        worker.start()

    def _drop_worker(self, worker):
        if worker in self.plan_workers:
            self.plan_workers.remove(worker)

    def _on_plan_done(self, gen: int, items: list, error: str):
        if gen != self.plan_gen:
            return  # kết quả đã cũ, có kết quả mới hơn đang chạy
        if error:
            self.model.set_items([])
            self.toast(f"Lỗi đọc thư mục: {error}")
            return
        self.plan_dirty = False
        self.model.set_items(items)
        self.table.scrollToTop()

    def _update_summary(self, *_):
        s = self.model.summary()
        shown = self.proxy.rowCount()
        self.count_label.setText(f"Thư mục có {s['total']} file · đang hiện {shown}")
        self._set_status(
            f"Đổi: {s['change']}  ·  Trùng: {s['dup']}  ·  Không đổi: {s['same']}  ·  "
            f"Lỗi: {s['error']}  ·  Bỏ chọn: {s['disabled']}")
        self.btn_rename.setEnabled(s["change"] > 0 and not self._busy() and not self.plan_dirty)

    def _set_status(self, text: str):
        self.status_label.setText(text)

    def _busy(self) -> bool:
        return self.rename_worker is not None and self.rename_worker.isRunning()

    # ================================================================ đổi tên
    def run_rename(self):
        if self._busy():
            return
        if not os.path.isdir(self.src_folder):
            self.toast("Hãy chọn thư mục cần đổi tên.")
            return
        dest = self.current_dest()
        if not dest:
            self.toast("Hãy chọn nơi xuất file ra.")
            return
        if self.plan_dirty:
            self.toast("Đang cập nhật bảng xem trước, hãy bấm lại sau giây lát.")
            return
        s = self.model.summary()
        if s["change"] == 0:
            self.toast("Không có file nào cần đổi tên.")
            return

        copy_mode = self.btn_copy.isChecked()
        action = "sao chép" if copy_mode else "di chuyển / đổi tên"
        box = QMessageBox(self)
        box.setWindowTitle("Xác nhận đổi tên")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"Sẽ {action} {s['change']} file.")
        in_place = sum(1 for i in self.model.items
                       if i.enabled and i.will_change and rn._in_place(i))
        warning = ""
        if copy_mode and in_place:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(f"Sẽ xử lý {s['change']} file.")
            warning = (f"LƯU Ý: {in_place} file nằm sẵn trong thư mục đích sẽ được ĐỔI TÊN TRỰC TIẾP, "
                       "không giữ bản gốc. Muốn giữ bản gốc, hãy chọn một thư mục xuất khác.\n\n")
        box.setInformativeText(
            f"Từ: {self.src_folder}\nTới: {dest}\n\n{warning}"
            "File đã bỏ chọn sẽ được giữ nguyên. Lần đổi tên này có thể hoàn tác sau.")
        ok_btn = box.addButton("Đổi tên", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Hủy", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not ok_btn:
            return

        self.rename_worker = RenameWorker(
            self.model.items, dest, copy_mode, self.src_folder, self.collect_options(),
            LOG_DIR, self.chk_txt.isChecked())
        self.rename_worker.progress.connect(self._on_progress)
        self.rename_worker.completed.connect(self._on_done)
        self._set_busy(True)
        self.rename_worker.start()

    def _set_busy(self, busy: bool):
        self.left_panel.setEnabled(not busy)
        self.btn_rename.setEnabled(not busy and self.model.summary()["change"] > 0)
        self.btn_undo.setEnabled(not busy)
        self.btn_cancel.setVisible(busy)
        self.btn_cancel.setEnabled(busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)  # đang chờ tổng số, hiện thanh chạy vô hạn

    def _on_progress(self, done: int, total: int):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self._set_status(f"Đang đổi tên: {done}/{total} file…")

    def _cancel_run(self):
        if self.rename_worker:
            self.rename_worker.cancel()
            self.btn_cancel.setEnabled(False)
            self._set_status("Đang hủy… (các file đã xử lý vẫn được giữ lại)")

    def _on_done(self, results: list, json_path: str, txt_path: str):
        dest = self.rename_worker.dest if self.rename_worker else ""
        self._set_busy(False)
        self.rename_worker = None

        done = sum(1 for r in results if r.ok and r.action)
        skipped = sum(1 for r in results if r.ok and not r.action)
        cancelled = sum(1 for r in results if r.message == "Đã hủy")
        failed = [r for r in results if not r.ok and r.message != "Đã hủy"]
        parts = [f"Thành công {done} file"]
        if skipped:
            parts.append(f"bỏ qua {skipped}")
        if failed:
            parts.append(f"lỗi {len(failed)}")
        if cancelled:
            parts.append(f"đã hủy {cancelled}")
        self.toast(" · ".join(parts))
        self._set_status("Hoàn tất: " + " · ".join(parts))

        if failed:
            lines = [f"• {r.old_name}: {r.message}" for r in failed[:12]]
            if len(failed) > 12:
                lines.append(f"… và {len(failed) - 12} file khác")
            text = "\n".join(lines) + f"\n\nNhật ký: {json_path}"
            QMessageBox.warning(self, "Một số file không đổi được", text)

        if done and self.chk_open_dest.isChecked() and dest and hasattr(os, "startfile"):
            os.startfile(dest)

        self.schedule_plan()
        self._refresh_history()

    # ================================================================ hoàn tác
    def undo_latest(self):
        if self._busy():
            return
        runs = [r for r in list_runs(LOG_DIR) if not r["undone"]]
        if not runs:
            self.toast("Không còn lần đổi tên nào để hoàn tác.")
            return
        self._undo_run(runs[0])

    def _undo_run(self, run: dict):
        include_copies = False
        if run["copies"]:
            box = QMessageBox(self)
            box.setWindowTitle("Hoàn tác đổi tên")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(f"Lần đổi tên này đã tạo {run['copies']} bản sao.")
            box.setInformativeText("Bạn có muốn xóa các bản sao này không?\n"
                                   "File gốc và file đã di chuyển sẽ được đưa lại vị trí cũ trong mọi trường hợp.")
            del_btn = box.addButton("Xóa bản sao", QMessageBox.ButtonRole.DestructiveRole)
            keep_btn = box.addButton("Giữ bản sao", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Hủy", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is del_btn:
                include_copies = True
            elif box.clickedButton() is not keep_btn:
                return
        else:
            ask = QMessageBox.question(
                self, "Hoàn tác đổi tên",
                f"Hoàn tác lần đổi tên lúc {run['time'].replace('T', ' ')}?\n"
                f"Từ: {run['source']}")
            if ask != QMessageBox.StandardButton.Yes:
                return

        try:
            report = undo_run(run["path"], include_copies)
        except (ValueError, OSError) as exc:
            self.toast(f"Không hoàn tác được: {exc}")
            return

        parts = []
        if report["restored"]:
            parts.append(f"đã đưa lại {report['restored']} file về vị trí cũ")
        if report["removed"]:
            parts.append(f"đã xóa {report['removed']} bản sao")
        if report["kept"]:
            parts.append(f"giữ {len(report['kept'])} bản sao")
        msg = "Hoàn tác xong: " + ", ".join(parts) if parts else "Không có gì để hoàn tác"
        if report["problems"]:
            lines = [f"• {p}" for p in report["problems"][:12]]
            if len(report["problems"]) > 12:
                lines.append(f"… và {len(report['problems']) - 12} mục khác")
            QMessageBox.warning(self, "Hoàn tác chưa hoàn toàn", "\n".join(lines))
        self.toast(msg)
        self.schedule_plan()
        self._refresh_history()

    # ================================================================ hồ sơ quy chuẩn
    def _refresh_profiles(self, select: str = NO_PROFILE):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem(NO_PROFILE, "")
        for name in self.profiles.names():
            self.profile_combo.addItem(name, name)
        idx = self.profile_combo.findData(select)
        self.profile_combo.setCurrentIndex(max(idx, 0))
        self.profile_combo.blockSignals(False)
        name = self.profile_combo.currentData()
        self.btn_del_profile.setEnabled(bool(name) and self.profiles.is_custom(name))

    def _on_profile_chosen(self, index: int):
        name = self.profile_combo.itemData(index)
        self.btn_del_profile.setEnabled(bool(name) and self.profiles.is_custom(name))
        if name:
            self._apply_options(self.profiles.get(name))
            self.schedule_plan()

    def _apply_options(self, values: dict):
        base = asdict(rn.Options())
        base.update(values)
        o = rn.options_from_dict(base)
        self.mode_combo.setCurrentIndex(max(self.mode_combo.findData(o.mode), 0))
        self.new_name_edit.setText(o.new_name)
        self.prefix_edit.setText(o.prefix)
        self.suffix_edit.setText(o.suffix)
        self.find_edit.setText(o.find)
        self.replace_edit.setText(o.replace)
        self.match_case.setChecked(o.match_case)
        self.del_first.setValue(o.delete_first)
        self.del_last.setValue(o.delete_last)
        self.del_text.setText(o.delete_text)
        self.case_combo.setCurrentIndex(max(self.case_combo.findData(o.case_mode), 0))
        self.template_edit.setText(o.template)
        self.chk_diacritics.setChecked(o.remove_diacritics)
        self.space_combo.setCurrentIndex(max(self.space_combo.findData(o.space_mode), 0))
        self.chk_trim.setChecked(o.trim_spaces)
        self.max_len.setValue(o.max_length)
        self.chk_numbering.setChecked(o.numbering)
        self.num_start.setValue(o.num_start)
        self.num_step.setValue(o.num_step)
        self.num_pad.setValue(o.num_pad)
        self.num_pos.setCurrentIndex(max(self.num_pos.findData(o.num_position), 0))
        self.num_sep.setText(o.num_sep)
        self.renum_combo.setCurrentIndex(max(self.renum_combo.findData(o.renumber_mode), 0))
        self.sort_combo.setCurrentIndex(max(self.sort_combo.findData(o.sort_by), 0))
        self._update_mode_page()

    def _save_profile(self):
        name, ok = QInputDialog.getText(self, "Lưu mẫu quy chuẩn", "Tên mẫu:")
        name = name.strip()
        if not ok or not name:
            return
        values = asdict(self.collect_options())
        for key in ("extensions", "include_subfolders", "keep_structure"):  # thiết lập nguồn, không thuộc quy chuẩn
            values.pop(key, None)  # đây là thiết lập nguồn, không thuộc quy chuẩn
        self.profiles.save(name, values)
        self._refresh_profiles(select=name)
        self.toast(f"Đã lưu mẫu “{name}”.")

    def _delete_profile(self):
        name = self.profile_combo.currentData()
        if not name or not self.profiles.is_custom(name):
            return
        if QMessageBox.question(self, "Xóa mẫu", f"Xóa mẫu “{name}”?") != QMessageBox.StandardButton.Yes:
            return
        self.profiles.delete(name)
        self._refresh_profiles()

    # ================================================================ xem phóng to, xuất
    def _configure_zoom_table(self, view: QTableView) -> None:
        self._configure_table(view)

    def _zoom(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Xem trước tên mới")
        dlg.resize(1100, 720)
        view = QTableView()
        view.setModel(self.proxy)
        self._configure_zoom_table(view)
        lay = QVBoxLayout(dlg)
        lay.addWidget(view, 1)
        close = QPushButton("Đóng")
        close.clicked.connect(dlg.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        dlg.exec()

    def _export(self):
        if not self.model.items:
            self.toast("Chưa có danh sách để xuất.")
            return
        folder = self.current_dest() or self.src_folder or os.path.expanduser("~")
        default = os.path.join(folder, f"xem_truoc_{_dt.datetime.now():%Y%m%d_%H%M%S}.csv")
        path, _ = QFileDialog.getSaveFileName(
            self, "Xuất danh sách xem trước", default, "CSV (*.csv);;Văn bản (*.txt)")
        if not path:
            return
        header = ["STT", "Tên gốc", "Tên mới", "Trạng thái", "Ghi chú"]
        status_text = {"ok": "Sẵn sàng", "renamed_dup": "Trùng (đã thêm số)",
                       "unchanged": "Không đổi", "error": "Lỗi"}
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                if path.lower().endswith(".csv"):
                    writer = csv.writer(fh)
                    writer.writerow(header)
                    for i, it in enumerate(self.model.items, 1):
                        writer.writerow([i, it.old_name, it.new_name, status_text.get(it.status, it.status),
                                         it.message if it.status == "error" else ""])
                else:
                    fh.write("\t".join(header) + "\n")
                    for i, it in enumerate(self.model.items, 1):
                        fh.write(f"{i}\t{it.old_name}\t{it.new_name}\t{status_text.get(it.status, it.status)}\n")
        except OSError as exc:
            QMessageBox.warning(self, "Không xuất được", str(exc))
            return
        self.toast(f"Đã xuất {len(self.model.items)} dòng.")

    # ================================================================ kiểm tra quy chuẩn
    def _pick_check_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục cần kiểm tra")
        if folder:
            self.check_edit.setText(folder)

    def _scan(self):
        folder = self.check_edit.text()
        if not os.path.isdir(folder):
            self.toast("Hãy chọn thư mục cần kiểm tra.")
            return
        checks = [k for k, cb in self.check_boxes.items() if cb.isChecked()]
        total, bad = rn.audit_folder(folder, checks, self.check_max.value(),
                                     self.check_recursive.isChecked())
        self.check_table.setRowCount(len(bad))
        for row, (path, name, issues) in enumerate(bad):
            name_item = QTableWidgetItem(name)
            name_item.setToolTip(path)
            self.check_table.setItem(row, 0, name_item)
            self.check_table.setItem(row, 1, QTableWidgetItem("; ".join(issues)))
        self.check_summary.setText(f"Đã quét {total} file · {len(bad)} file chưa đạt quy chuẩn.")
        self.check_folder_scanned = folder

    def _check_to_rename(self):
        folder = self.check_edit.text()
        if os.path.isdir(folder):
            self._set_source(folder)
            self.sidebar.setCurrentRow(PAGE_RENAME)

    # ================================================================ lịch sử
    def _refresh_history(self):
        self.hist_runs = list_runs(LOG_DIR)
        self.hist_table.setRowCount(len(self.hist_runs))
        for row, run in enumerate(self.hist_runs):
            try:
                when = _dt.datetime.fromisoformat(run["time"]).strftime("%d/%m/%Y %H:%M:%S")
            except ValueError:
                when = run["time"]
            cells = [when, os.path.basename(run["source"].rstrip("\\/")) or run["source"],
                     os.path.basename(run["dest"].rstrip("\\/")) or run["dest"],
                     f"{run['ok']}/{run['total']}", str(run["copies"]),
                     "Đã hoàn tác" if run["undone"] else "Có thể hoàn tác"]
            tips = [run["time"], run["source"], run["dest"], "", "", ""]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(tips[col])
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, row)
                self.hist_table.setItem(row, col, item)

    def _undo_selected(self):
        rows = {i.row() for i in self.hist_table.selectedIndexes()}
        if not rows:
            self.toast("Chọn một dòng trong lịch sử.")
            return
        run = self.hist_runs[min(rows)]
        if run["undone"]:
            self.toast("Lần đổi tên này đã được hoàn tác.")
            return
        self._undo_run(run)

    def open_logs(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(LOG_DIR)

    # ================================================================ kéo thả, thông báo
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if os.path.isdir(path):
                self._set_source(path)
                break
            if os.path.isfile(path):
                self._set_source(os.path.dirname(path))
                break

    def toast(self, text: str):
        self.toast_label.setText(text)
        self.toast_label.adjustSize()
        self._place_toast()
        self.toast_label.show()
        self.toast_label.raise_()
        self.toast_timer.start(3200)

    def _place_toast(self):
        # Thông báo nằm góc trên phải để không che các nút ở cuối trang
        parent = self.centralWidget()
        x = parent.width() - self.toast_label.width() - 24
        self.toast_label.move(max(x, 0), 18)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.toast_label.isVisible():
            self._place_toast()


APP_VERSION = "1.4.1"


def main():
    if "--self-check" in sys.argv:      # dùng khi đóng gói: mã thoát 0 nếu bản build có đủ OpenCV và mô hình khuôn mặt
        import vision
        ok = vision.available() and vision.find_faces(vision.np.zeros((320, 320, 3), vision.np.uint8)) == []
        sys.exit(0 if ok else 3)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    load_app_font(app)
    icon_path = os.path.join(ASSETS_DIR, "icon.ico")
    if os.path.isfile(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    settings = SettingsStore(SETTINGS_FILE)
    app.setStyleSheet(build_style(bool(settings.get("dark", False))))
    # Màn hình khởi động giới thiệu phần mềm; cửa sổ chính chỉ hiện khi splash xong
    splash = SplashWindow(os.path.join(ASSETS_DIR, "logo_256.png"), APP_VERSION)
    splash.start()
    win = MainWindow()
    splash.finished.connect(win.showMaximized)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
