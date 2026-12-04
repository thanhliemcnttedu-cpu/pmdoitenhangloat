"""Thẻ hướng dẫn từng bước đặt ở đầu mỗi trang, cho người dùng lần đầu. Ẩn được, mở lại bằng nút."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

GUIDES = {
    "cull": ("Lọc ảnh trong 4 bước", [
        "Bấm «Chọn thư mục ảnh».",
        "Chờ máy phân tích: ảnh mờ, nhòe, có người nhắm mắt sẽ có chấm cam.",
        "Dùng ← → để xem, bấm ảnh để phóng to; mặt nghi nhắm mắt được khoanh cam.",
        "Bấm Delete để loại ảnh hỏng; lỡ tay thì Ctrl+Z."]),
    "color": ("Làm đẹp cả bộ ảnh trong 3 bước", [
        "Bấm «Chọn thư mục ảnh» rồi «Chọn tất cả», hoặc «Chọn một hoặc nhiều ảnh».",
        "Cả bộ: bấm «Làm đều … ảnh đã chọn». Một ảnh: chỉnh tay rồi bấm «Xuất ảnh đang xem».",
        "Bấm «Xác nhận», chọn độ phân giải (sẵn Tự động); xong thì mở thư mục ảnh đã chỉnh."]),
    "stamp": ("Đóng dấu ảnh trong 3 bước", [
        "Chọn thư mục ảnh và tích các ảnh cần đóng dấu.",
        "Nhập chữ hoặc chọn logo PNG, kéo thả tới vị trí muốn đặt.",
        "Bấm «Đóng dấu ảnh», chọn độ phân giải (sẵn Tự động) rồi theo dõi tiến độ."]),
    "crop": ("Cắt ảnh về cùng tỷ lệ trong 3 bước", [
        "Chọn thư mục ảnh và tích các ảnh cần cắt.",
        "Chọn tỷ lệ, kéo khung cắt cho vừa ý.",
        "Bấm nút cắt ảnh, chọn độ phân giải (sẵn Tự động) rồi theo dõi tiến độ."]),
}


class GuideBar(QWidget):
    """Một nút «Hướng dẫn» và thẻ các bước đánh số; trạng thái ẩn/hiện được ghi nhớ."""

    def __init__(self, key: str, settings=None):
        super().__init__()
        self._key, self._settings = f"guide_hidden_{key}", settings
        title, steps = GUIDES[key]
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        self.btn_show = QPushButton("?  Xem hướng dẫn", objectName="seg")
        self.btn_show.setCursor(Qt.CursorShape.PointingHandCursor)
        v.addWidget(self.btn_show, 0, Qt.AlignmentFlag.AlignLeft)
        self.card = QFrame(objectName="card")
        box = QVBoxLayout(self.card)
        box.setContentsMargins(14, 8, 14, 10)
        box.setSpacing(6)
        head = QHBoxLayout()
        label = QLabel(f"Mới dùng lần đầu? {title}")
        label.setProperty("role", "section")
        head.addWidget(label, 1)
        self.btn_hide = QPushButton("Đã hiểu, ẩn đi", objectName="seg")
        self.btn_hide.setCursor(Qt.CursorShape.PointingHandCursor)
        head.addWidget(self.btn_hide)
        box.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(10)
        for i, text in enumerate(steps, 1):
            number = QLabel(str(i))
            number.setProperty("role", "stepActive")
            number.setFixedSize(26, 26)
            number.setStyleSheet("padding: 0px;")     # kiểu chung có lề 13px làm mất chữ số trong ô 26px
            number.setAlignment(Qt.AlignmentFlag.AlignCenter)
            body = QLabel(text)
            body.setProperty("role", "muted")
            body.setWordWrap(True)
            row.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(body, 1)
        box.addLayout(row)
        v.addWidget(self.card)
        self.btn_hide.clicked.connect(lambda: self.set_open(False))
        self.btn_show.clicked.connect(lambda: self.set_open(True))
        self._apply(not (settings is not None and settings.get(self._key, False)))

    def set_open(self, on: bool):
        if self._settings is not None:
            self._settings.set(self._key, not on)
        self._apply(on)

    def _apply(self, on: bool):
        self._open = on
        # cửa sổ thấp (dưới 680px): thẻ hướng dẫn tự thu lại thành nút để nhường chỗ cho ảnh
        show = on and (not self.isVisible() or self.window().height() >= 680)
        self.card.setVisible(show)
        self.btn_show.setVisible(not show)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply(self._open)

    def showEvent(self, event):
        super().showEvent(event)
        self._apply(self._open)
