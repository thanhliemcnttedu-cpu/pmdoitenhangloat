"""Màn hình khởi động: giới thiệu các chức năng trước khi vào phần mềm."""

from __future__ import annotations

import os

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QProgressBar, QVBoxLayout, QWidget

FEATURES = [
    ("Đổi tên hàng loạt", "Xem trước diff từng ký tự, đánh số, sắp xếp A → Z, hoàn tác an toàn"),
    ("Kiểm tra quy chuẩn", "Tìm file có dấu, khoảng trắng hoặc ký tự lạ trước khi đổi tên"),
    ("Đóng dấu ảnh", "Chữ và logo PNG, kéo thả vị trí, nhớ cấu hình cho lần sau"),
    ("Crop ảnh", "Cắt cả lô về một tỷ lệ, giữ trọn nội dung bằng chế độ vừa trọn ảnh"),
    ("Lịch sử", "Xem các lần đổi tên và hoàn tác khi cần"),
]


class SplashWindow(QWidget):
    """Cửa sổ không viền, hiển thị logo, các chức năng và thanh tiến trình nạp."""

    finished = Signal()

    def __init__(self, logo_path: str, version: str, duration_ms: int = 2600):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.SplashScreen)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._logo = QPixmap(logo_path) if logo_path and os.path.isfile(logo_path) else QPixmap()
        self._version = version
        self._progress_value = 0

        self.setFixedSize(860, 540)
        self._center_on_screen()

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setGeometry(64, 470, 732, 6)
        self.bar.setStyleSheet(
            "QProgressBar { background: rgba(255,255,255,0.22); border: none; border-radius: 3px; }"
            "QProgressBar::chunk { background: #FFFFFF; border-radius: 3px; }")

        self.hint = QLabel("Đang khởi động…", self)
        self.hint.setGeometry(64, 486, 732, 22)
        self.hint.setStyleSheet("color: rgba(255,255,255,0.85); font-size: 12px;")

        self._anim = QPropertyAnimation(self, b"progress", self)
        self._anim.setDuration(duration_ms)
        self._anim.setStartValue(0)
        self._anim.setEndValue(100)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._anim.valueChanged.connect(lambda v: self.bar.setValue(int(v)))
        self._anim.finished.connect(self._done)

    # Thuộc tính để QPropertyAnimation điều khiển tiến trình
    def _get_progress(self) -> float:
        return float(self._progress_value)

    def _set_progress(self, value: float) -> None:
        self._progress_value = value

    progress = property(_get_progress, _set_progress)

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)

    def start(self):
        self.show()
        self.raise_()
        self._anim.start()

    def _done(self):
        self.finished.emit()
        self.close()

    def mousePressEvent(self, event):
        # Bấm vào màn hình để bỏ qua phần chờ
        self._anim.stop()
        self._done()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = QRectF(self.rect()).adjusted(8, 8, -8, -8)

        # Nền bo tròn, gradient xanh
        path = QPainterPath()
        path.addRoundedRect(rect, 26, 26)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor("#6FB8FF"))
        grad.setColorAt(0.55, QColor("#2F7DF6"))
        grad.setColorAt(1.0, QColor("#1D5FD0"))
        p.fillPath(path, grad)

        # Vòng sáng trang trí
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 28))
        p.drawEllipse(QRectF(480, -120, 520, 520))
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawEllipse(QRectF(-160, 300, 420, 420))

        # Logo + tên phần mềm
        if not self._logo.isNull():
            p.drawPixmap(64, 52, 88, 88, self._logo)
        p.setPen(QColor("#FFFFFF"))
        title_font = QFont()
        title_font.setPointSize(26)
        title_font.setBold(True)
        p.setFont(title_font)
        p.drawText(170, 92, "Đổi tên và cắt ảnh")
        sub_font = QFont()
        sub_font.setPointSize(11)
        p.setFont(sub_font)
        p.setPen(QColor(255, 255, 255, 215))
        p.drawText(172, 118, "Xử lý hàng loạt cho thư mục ảnh và tên file")

        # Các chức năng dưới dạng thẻ
        x0, y0 = 64, 176
        card_w, card_h, gap = 228, 118, 16
        for i, (name, desc) in enumerate(FEATURES):
            col, row = i % 3, i // 3
            cx = x0 + col * (card_w + gap)
            cy = y0 + row * (card_h + gap)
            card = QPainterPath()
            card.addRoundedRect(QRectF(cx, cy, card_w, card_h), 16, 16)
            p.fillPath(card, QColor(255, 255, 255, 38))
            p.setPen(QColor("#FFFFFF"))
            f1 = QFont()
            f1.setPointSize(12)
            f1.setBold(True)
            p.setFont(f1)
            p.drawText(QRectF(cx + 16, cy + 14, card_w - 32, 24), Qt.AlignmentFlag.AlignLeft, name)
            f2 = QFont()
            f2.setPointSize(9)
            p.setFont(f2)
            p.setPen(QColor(255, 255, 255, 220))
            p.drawText(QRectF(cx + 16, cy + 42, card_w - 32, card_h - 50),
                       Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, desc)

        # Phiên bản
        p.setPen(QColor(255, 255, 255, 170))
        vf = QFont()
        vf.setPointSize(9)
        p.setFont(vf)
        p.drawText(QRectF(64, 500, 732, 18), Qt.AlignmentFlag.AlignRight, f"Phiên bản {self._version}")
        p.end()
