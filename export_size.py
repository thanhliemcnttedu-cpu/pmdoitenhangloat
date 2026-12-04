"""Độ phân giải của ảnh xuất ra.

Mặc định là "Tự động": ảnh xuất ra tối thiểu 2K (ảnh nhỏ hơn được phóng lên 2K), còn ảnh gốc lớn hơn 2K
thì giữ nguyên cỡ gốc để không mất chi tiết. Người dùng có thể ép về 2K, Full HD, 3K hoặc giữ cỡ gốc.

Cách tính: CẠNH DÀI của ảnh được đưa về đúng số pixel của mức đã chọn, cạnh còn lại giữ đúng tỷ lệ
(ảnh ngang 16:9 ở mức 2K ra 2560 × 1440; ảnh dọc thì chiều cao là cạnh dài). Không méo, không cắt thêm.
Ảnh nhỏ hơn mức đã chọn được phóng to cho đủ cỡ, nhưng phóng to không tạo thêm chi tiết thật.
Đổi cỡ bằng OpenCV (lấy mẫu theo vùng khi thu, Lanczos khi phóng) rồi làm nét nhẹ; thiếu OpenCV thì
dùng phép co giãn mịn của Qt.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QLabel, QRadioButton,
                               QVBoxLayout)

import vision

# khóa -> (tên mức, cạnh dài tính bằng pixel; 0 = giữ nguyên)
SIZES: dict[str, tuple[str, int]] = {
    "auto": ("Tự động", 2560),       # cạnh dài TỐI THIỂU: không bao giờ thu nhỏ
    "2k": ("2K", 2560),
    "fhd": ("Full HD", 1920),
    "3k": ("3K", 3072),
    "orig": ("Kích thước gốc", 0),
}
DEFAULT = "auto"
FIXED_WIDTH = "width"        # chỉ trang Cắt ảnh: theo chiều rộng người dùng tự đặt

SHARPEN_DOWN = (0.30, 0.8)   # (mức, bán kính) làm nét sau khi thu nhỏ
SHARPEN_UP = (0.40, 1.0)     # sau khi phóng to


def long_edge(key: str) -> int:
    return SIZES[key][1]


def label(key: str) -> str:
    name, edge = SIZES[key]
    if key == "auto":
        return f"{name} (tối thiểu 2K, ảnh lớn hơn giữ cỡ gốc)"
    return f"{name} (cạnh dài {edge} px)" if edge else name


def target_size(w: int, h: int, key: str = DEFAULT) -> tuple[int, int]:
    """Kích thước sau khi xuất của ảnh w × h ở mức key."""
    edge = long_edge(key)
    if not edge or max(w, h) == edge or (key == "auto" and max(w, h) > edge):
        return w, h
    if w >= h:
        return edge, max(1, round(h * edge / w))
    return max(1, round(w * edge / h)), edge


def resize(img: QImage, key: str = DEFAULT) -> QImage:
    """Ảnh ở đúng độ phân giải của mức key (trả lại chính img nếu không cần đổi)."""
    w, h = target_size(img.width(), img.height(), key)
    if (w, h) == (img.width(), img.height()):
        return img
    color_space = img.colorSpace()            # ảnh mới dựng từ mảng điểm ảnh, phải gắn lại hồ sơ màu
    if vision.has_cv():
        out = _resize_cv(img, w, h)
    else:                                     # pragma: no cover - máy không có OpenCV
        out = img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    out.setColorSpace(color_space)
    return out


def _resize_cv(img: QImage, w: int, h: int) -> QImage:
    cv2, np = vision.cv2, vision.np
    alpha = img.hasAlphaChannel()
    fmt = QImage.Format.Format_ARGB32_Premultiplied if alpha else QImage.Format.Format_RGB32
    src = img.convertToFormat(fmt)
    sw, sh = src.width(), src.height()
    pixels = np.frombuffer(src.constBits(), np.uint8, sh * src.bytesPerLine()).reshape(sh, sw, 4)
    channels = 4 if alpha else 3
    data = np.ascontiguousarray(pixels[:, :, :channels])
    up = w > sw
    out = cv2.resize(data, (w, h), interpolation=cv2.INTER_LANCZOS4 if up else cv2.INTER_AREA)
    amount, sigma = SHARPEN_UP if up else SHARPEN_DOWN
    blur = cv2.GaussianBlur(out, (0, 0), sigma)
    out = cv2.addWeighted(out, 1.0 + amount, blur, -amount, 0)
    bgra = np.full((h, w, 4), 255, np.uint8)
    bgra[:, :, :channels] = out
    if alpha:                                 # ảnh nhân sẵn alpha: màu không được vượt quá alpha
        bgra[:, :, :3] = np.minimum(bgra[:, :, :3], bgra[:, :, 3:])
    result = QImage(bgra.data, w, h, w * 4, fmt).copy()
    return result.convertToFormat(QImage.Format.Format_ARGB32) if alpha else result


# ------------------------------------------------------------------ hộp hỏi trước khi xuất
class ExportSizeDialog(QDialog):
    """Hỏi độ phân giải trước mỗi lần xuất. Luôn chọn sẵn "Tự động", không nhớ lựa chọn của lần trước."""

    CHOICES = (
        ("auto", "Tự động — mặc định: tối thiểu 2K, ảnh lớn hơn giữ nguyên gốc"),
        ("2k", "2K · 2560 × 1440"),
        ("fhd", "Full HD · 1920 × 1080 — nhẹ hơn"),
        ("3k", "3K · 3072 × 1728 — lớn hơn"),
        ("orig", "Giữ nguyên kích thước ảnh gốc"),
    )

    def __init__(self, parent, title: str, message: str, fixed_width: int = 0):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        text = QLabel(message)
        text.setWordWrap(True)
        lay.addWidget(text)
        head = QLabel("Xuất ảnh ở độ phân giải nào?")
        head.setProperty("role", "section")
        lay.addWidget(head)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QRadioButton] = {}
        choices = list(self.CHOICES)
        if fixed_width:
            choices.append((FIXED_WIDTH, f"Theo chiều rộng đã đặt: {fixed_width} px"))
        for key, caption in choices:
            button = QRadioButton(caption)
            self.group.addButton(button)
            self.buttons[key] = button
            lay.addWidget(button)
        self.buttons[DEFAULT].setChecked(True)
        note = QLabel("Mức đã chọn tính theo cạnh dài, giữ nguyên tỷ lệ (ảnh dọc, vuông cũng vậy). Chọn 2K, "
                      "Full HD hoặc 3K thì ảnh lớn hơn bị thu nhỏ. Ảnh nhỏ được phóng to nhưng không thêm "
                      "chi tiết thật.")
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        lay.addWidget(note)
        box = QDialogButtonBox()
        self.btn_ok = box.addButton("Xuất ảnh", QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_ok.setObjectName("primary")
        self.btn_ok.setDefault(True)
        self.btn_cancel = box.addButton("Hủy", QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def choice(self) -> str:
        return next(key for key, button in self.buttons.items() if button.isChecked())


def ask_export_size(parent, title: str, message: str, fixed_width: int = 0) -> str | None:
    """Khóa độ phân giải người dùng chọn, hoặc None nếu bấm Hủy."""
    dialog = ExportSizeDialog(parent, title, message, fixed_width)
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.choice()
    finally:
        dialog.deleteLater()
