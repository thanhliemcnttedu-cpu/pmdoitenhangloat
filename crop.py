"""Cắt ảnh về cùng một tỷ lệ.

Nguyên tắc:
- Khung cắt mặc định ở GIỮA ảnh, để tránh cắt lệch vào chủ thể.
- Zoom (1.0 = khung lớn nhất có thể trong ảnh; lớn hơn = khung nhỏ hơn, cắt sát hơn).
- Vị trí khung là tỷ lệ 0..1 của ảnh (cx, cy là tâm khung), nên áp dụng được cho cả lô ảnh.
- Ảnh dọc, ngang, vuông đều được cắt về đúng tỷ lệ đã chọn.
- Sau khi cắt, ảnh được đưa về độ phân giải đã chọn (mặc định: tối thiểu 2K, xem export_size), hoặc về chiều
  rộng cố định nếu người dùng chọn theo chiều rộng đã đặt (out_width > 0 được ưu tiên).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QImageWriter, QPainter

import export_size

# (nhãn, chiều rộng tỷ lệ, chiều cao tỷ lệ). Dùng "custom" cho tỷ lệ tự nhập.
RATIOS: dict[str, tuple[str, int, int]] = {
    "sq": ("Vuông 1:1", 1, 1),
    "p34": ("Dọc 3:4", 3, 4),
    "l43": ("Ngang 4:3", 4, 3),
    "p916": ("Dọc 9:16", 9, 16),
    "l169": ("Ngang 16:9", 16, 9),
    "l1610": ("Ngang 16:10", 16, 10),
    "custom": ("Tùy chỉnh a:b", 0, 0),
}

ZOOM_MIN = 1.0
ZOOM_MAX = 4.0


def frame_size(w: int, h: int, rw: float, rh: float, zoom: float = 1.0) -> tuple[int, int]:
    """Kích thước khung cắt (pixel) đúng tỷ lệ rw:rh, nằm trọn trong ảnh w×h."""
    ratio = rw / rh
    if w / h > ratio:
        fh = float(h)
        fw = fh * ratio
    else:
        fw = float(w)
        fh = fw / ratio
    zoom = max(ZOOM_MIN, min(ZOOM_MAX, zoom))
    fw /= zoom
    fh /= zoom
    fh_i = max(1, min(h, round(fh)))
    fw_i = max(1, min(w, round(fh_i * ratio)))
    if fw_i > w:  # làm tròn có thể vượt biên: thu lại theo chiều rộng
        fw_i = w
        fh_i = max(1, min(h, round(fw_i / ratio)))
    return fw_i, fh_i


def crop_rect(w: int, h: int, rw: float, rh: float, zoom: float = 1.0,
              cx: float = 0.5, cy: float = 0.5) -> QRect:
    """Vùng cắt (pixel) có tâm tại (cx, cy) tỷ lệ của ảnh, được kẹp để không vượt biên."""
    fw, fh = frame_size(w, h, rw, rh, zoom)
    x = round(cx * w - fw / 2)
    y = round(cy * h - fh / 2)
    x = min(max(x, 0), w - fw)
    y = min(max(y, 0), h - fh)
    return QRect(x, y, fw, fh)


def center_of(rect: QRect, w: int, h: int) -> tuple[float, float]:
    """Đổi vùng cắt về tâm dạng tỷ lệ (dùng để lưu vị trí khung)."""
    return (rect.x() + rect.width() / 2) / w, (rect.y() + rect.height() / 2) / h


def crop_image(img: QImage, rw: float, rh: float, zoom: float = 1.0,
               cx: float = 0.5, cy: float = 0.5, out_width: int = 0) -> QImage:
    """Cắt ảnh. out_width > 0 thì đưa về chiều rộng đó (giữ tỷ lệ), ngược lại giữ pixel gốc."""
    rect = crop_rect(img.width(), img.height(), rw, rh, zoom, cx, cy)
    out = img.copy(rect)
    if out_width and out_width > 0 and out_width != out.width():
        out_h = max(1, round(out_width * out.height() / out.width()))
        out = out.scaled(out_width, out_h, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return out


def ratio_of(key: str, custom_a: int = 1, custom_b: int = 1, flip: bool = False) -> tuple[float, float]:
    """Trả về (rộng, cao) của tỷ lệ đã chọn; flip đổi chiều dọc ↔ ngang."""
    if key == "custom":
        rw, rh = float(custom_a), float(custom_b)
    else:
        _, rw, rh = RATIOS[key]
        rw, rh = float(rw), float(rh)
    if flip:
        rw, rh = rh, rw
    return rw, rh


def fit_image(img: QImage, rw: float, rh: float, fill: str = "#FFFFFF") -> QImage:
    """Giữ TOÀN BỘ ảnh, thêm nền màu fill cho đủ tỷ lệ rw:rh. Không mất nội dung nào."""
    w, h = img.width(), img.height()
    ratio = rw / rh
    if w / h > ratio:          # ảnh rộng hơn tỷ lệ: thêm nền phía trên/dưới
        cw, ch = w, max(h, round(w / ratio))
    else:                      # ảnh cao hơn tỷ lệ: thêm nền hai bên
        cw, ch = max(w, round(h * ratio)), h
    canvas = QImage(cw, ch, QImage.Format.Format_RGB32)
    canvas.fill(QColor(fill))
    painter = QPainter(canvas)
    painter.drawImage((cw - w) // 2, (ch - h) // 2, img)
    painter.end()
    return canvas


def export_one(src: str, dest: str, rw: float, rh: float, zoom: float, cx: float, cy: float,
               out_width: int = 0, load=None, mode: str = "crop", fill: str = "#FFFFFF",
               adjust_params=None, size: str = export_size.DEFAULT) -> tuple[bool, str]:
    """Cắt (mode='crop') hoặc vừa trọn ảnh (mode='fit') rồi ghi ra dest ở độ phân giải size."""
    from stamp import load_image  # dùng chung cách đọc ảnh (xoay theo EXIF)
    img = (load or load_image)(src)
    if img is None:
        return False, "Không đọc được ảnh"
    if adjust_params is not None:
        from adjust import apply_adjust  # chỉnh sáng/tương phản trước khi cắt
        img = apply_adjust(img, adjust_params)
    if mode == "fit":
        out = fit_image(img, rw, rh, fill)
        if out_width and out_width > 0 and out_width != out.width():
            out = out.scaled(out_width, max(1, round(out_width * out.height() / out.width())),
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    else:
        out = crop_image(img, rw, rh, zoom, cx, cy, out_width)
    if not out_width:
        out = export_size.resize(out, size)
    ext = os.path.splitext(dest)[1].lower()
    if ext in (".jpg", ".jpeg"):
        out = out.convertToFormat(QImage.Format.Format_RGB888)
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    writer = QImageWriter(dest)
    if ext in (".jpg", ".jpeg", ".webp"):
        writer.setQuality(100)
    if not writer.write(out):
        return False, writer.errorString() or "Không ghi được file"
    return True, f"{out.width()}×{out.height()} px"
