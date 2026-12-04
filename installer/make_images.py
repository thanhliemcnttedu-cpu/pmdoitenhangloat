"""Vẽ ảnh cho trình cài đặt (Inno Setup) theo màu thương hiệu của phần mềm.

Chạy:  python installer/make_images.py
Tạo:   assets/installer/wizard_<tỉ lệ>.bmp        (ảnh cột trái trang Chào mừng / Hoàn tất)
       assets/installer/wizard_small_<tỉ lệ>.bmp  (logo góc trên các trang còn lại)
Nhiều tỉ lệ để ảnh sắc nét trên màn hình 100% – 250% (2K, 3K, 4K).
"""
import os
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QGuiApplication, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPen, QRadialGradient)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "assets", "installer")
VERSION = sys.argv[1] if len(sys.argv) > 1 else "1.4.2"
FEATURES = ["Đổi tên hàng loạt", "Kiểm tra quy chuẩn", "Lọc ảnh", "Đóng dấu ảnh", "Chỉnh màu ảnh", "Crop theo tỷ lệ"]
SCALES = (100, 150, 200, 250)
SS = 2  # vẽ lớn gấp đôi rồi thu nhỏ để nét mịn


def font(px: float, weight: QFont.Weight) -> QFont:
    f = QFont("Be Vietnam Pro")
    f.setPixelSize(max(1, round(px)))
    f.setWeight(weight)
    return f


def draw_wizard(scale: int) -> QImage:
    k = scale / 100 * SS                      # 1 đơn vị thiết kế = k điểm ảnh
    w, h = round(164 * k), round(314 * k)
    img = QImage(w, h, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)
    # Nền chuyển sắc xanh dương thương hiệu
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0.0, QColor("#3B82F6"))
    g.setColorAt(0.55, QColor("#2563EB"))
    g.setColorAt(1.0, QColor("#1E40AF"))
    p.fillRect(0, 0, w, h, g)
    # Quầng sáng mềm
    for cx, cy, r, a in ((150, 20, 130, 70), (10, 300, 120, 45)):
        rg = QRadialGradient(QPointF(cx * k, cy * k), r * k)
        rg.setColorAt(0, QColor(255, 255, 255, a))
        rg.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(0, 0, w, h, rg)

    # Logo trên nền thẻ trắng mờ
    logo = QImage(os.path.join(ROOT, "assets", "logo.png"))
    side = 76 * k
    lx, ly = (w - side) / 2, 34 * k
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(15, 23, 42, 38))
    p.drawRoundedRect(QRectF(lx, ly + 5 * k, side, side), 18 * k, 18 * k)
    p.drawImage(QRectF(lx, ly, side, side), logo)

    # Tên phần mềm
    p.setPen(QColor("#FFFFFF"))
    p.setFont(font(17.5 * k, QFont.Weight.Bold))
    p.drawText(QRectF(0, 124 * k, w, 46 * k), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
               "Đổi tên\nvà cắt ảnh")
    # Nhãn phiên bản dạng viên thuốc
    p.setFont(font(8.5 * k, QFont.Weight.DemiBold))
    label = f"Phiên bản {VERSION}"
    tw = p.fontMetrics().horizontalAdvance(label) + 18 * k
    pill = QRectF((w - tw) / 2, 176 * k, tw, 17 * k)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 46))
    p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(pill, Qt.AlignmentFlag.AlignCenter, label)

    # Danh sách chức năng có dấu tích
    y = 204 * k
    for text in FEATURES:
        cx, cy, r = 24 * k, y + 6 * k, 5.5 * k
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawEllipse(QPointF(cx, cy), r, r)
        pen = QPen(QColor("#2563EB"), 1.5 * k, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                   Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        path = QPainterPath(QPointF(cx - 2.6 * k, cy + 0.1 * k))
        path.lineTo(cx - 0.7 * k, cy + 2.0 * k)
        path.lineTo(cx + 2.7 * k, cy - 1.9 * k)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(font(9.6 * k, QFont.Weight.Medium))
        p.drawText(QRectF(36 * k, y - 1 * k, w - 40 * k, 14 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        y += 17 * k
    p.end()
    return img.scaled(w // SS, h // SS, Qt.AspectRatioMode.IgnoreAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)


def draw_small(scale: int) -> QImage:
    side = round(55 * scale / 100)
    img = QImage(side, side, QImage.Format.Format_RGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    m = side * 0.06
    p.drawImage(QRectF(m, m, side - 2 * m, side - 2 * m), QImage(os.path.join(ROOT, "assets", "logo.png")))
    p.end()
    return img


def main():
    app = QGuiApplication(sys.argv)  # noqa: F841 – cần cho việc vẽ chữ
    for name in sorted(os.listdir(os.path.join(ROOT, "fonts"))):
        QFontDatabase.addApplicationFont(os.path.join(ROOT, "fonts", name))
    os.makedirs(OUT, exist_ok=True)
    for s in SCALES:
        draw_wizard(s).save(os.path.join(OUT, f"wizard_{s}.bmp"))
        draw_small(s).save(os.path.join(OUT, f"wizard_small_{s}.bmp"))
    # Bản xem thử PNG (không đóng gói) để soát thiết kế
    draw_wizard(250).save(os.path.join(OUT, "wizard_preview.png"))
    print("Đã tạo ảnh trình cài đặt trong", OUT)


if __name__ == "__main__":
    main()
