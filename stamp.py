"""Đóng dấu chữ và ảnh ký (PNG nền trong suốt) lên ảnh.

Nguyên tắc:
- Dùng Qt (QImage/QPainter), không thêm thư viện ngoài.
- Ảnh xuất ra ở độ phân giải đã chọn (mặc định: tối thiểu 2K, ảnh lớn giữ cỡ gốc; xem export_size); đổi cỡ TRƯỚC rồi mới đóng dấu
  để chữ và logo được vẽ sắc nét ở đúng cỡ cuối cùng.
- Mọi cỡ chữ, lề, viền, nền và logo đều tính theo tỷ lệ với ảnh, nên bản xem trước
  (ảnh thu nhỏ) và bản xuất (ảnh gốc) trông giống hệt nhau.
- Vị trí có thể là một trong 9 vị trí cố định, hoặc "free" (tự do, kéo thả):
  khi đó lưu tọa độ góc trên-trái dạng tỷ lệ 0..1 của ảnh.
- Ảnh JPEG được ghi với chất lượng 100. Ghi lại JPEG là một lần mã hóa lại,
  nên byte của file thay đổi; điểm ảnh gần như không đổi.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, replace

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QImageReader,
                           QImageWriter, QPainter, QPainterPath, QPen)

import export_size

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")

POSITIONS = {
    "tl": "Trên trái", "tc": "Trên giữa", "tr": "Trên phải",
    "ml": "Giữa trái", "mc": "Giữa", "mr": "Giữa phải",
    "bl": "Dưới trái", "bc": "Dưới giữa", "br": "Dưới phải",
    "free": "Tự do (kéo thả trên ảnh)",
}

FILLS = {
    "solid": "Chữ đặc màu",
    "hollow": "Chữ trong suốt, chỉ có viền",
}


@dataclass
class StampConfig:
    # Chữ
    text: str = ""
    font_family: str = "Be Vietnam Pro"
    font_pct: float = 4.0          # cỡ chữ, % cạnh ngắn của ảnh
    bold: bool = True
    color: str = "#FFFFFF"         # màu chữ khi đặc màu
    fill: str = "solid"            # solid | hollow
    outline: bool = True           # có viền quanh chữ không
    outline_color: str = "#000000"
    outline_pct: float = 0.20      # độ dày viền, % cạnh ngắn
    shadow: bool = True
    text_opacity: int = 95         # 0–100
    text_pos: str = "bc"           # một trong POSITIONS
    text_x: float = 0.25           # chỉ dùng khi text_pos == "free": góc trên-trái, tỷ lệ 0..1
    text_y: float = 0.80
    # Nền sau chữ (kiểu chữ nền trắng)
    box: bool = False
    box_color: str = "#FFFFFF"
    box_opacity: int = 85
    box_pad_pct: float = 1.2       # khoảng đệm quanh chữ, % cạnh ngắn
    # Logo / chữ ký PNG
    logo_path: str = ""
    logo_pct: float = 14.0         # chiều rộng logo, % chiều rộng ảnh
    logo_opacity: int = 90
    logo_pos: str = "br"
    logo_x: float = 0.80
    logo_y: float = 0.80
    # Chung
    margin_pct: float = 3.0        # lề, % cạnh ngắn


# Các mẫu lấy cảm hứng từ ảnh demo người dùng gửi (chỉ là cấu hình, không chứa ảnh nào).
PRESETS: dict[str, dict] = {
    "Chữ đặc, viền đen, dưới giữa": {"text_pos": "bc", "fill": "solid", "outline": True,
                                      "outline_color": "#000000", "shadow": True,
                                      "color": "#FFFFFF", "logo_path": "", "box": False},
    "Chữ trong suốt, chỉ viền trắng": {"text_pos": "bc", "fill": "hollow", "outline": True,
                                        "outline_color": "#FFFFFF", "shadow": False,
                                        "bold": True, "logo_path": "", "box": False},
    "Chữ nền trắng (dưới trái)": {"text_pos": "bl", "fill": "solid", "color": "#1A1A1A",
                                   "outline": False, "shadow": False, "box": True,
                                   "box_color": "#FFFFFF", "box_opacity": 88,
                                   "font_pct": 3.2, "logo_path": ""},
    "Logo dưới trái": {"text": "", "logo_pos": "bl", "logo_pct": 16},
    "Logo dưới phải + chữ dưới giữa": {"logo_pos": "br", "text_pos": "bc", "logo_pct": 14},
    "Chữ chìm giữa ảnh": {"text_pos": "mc", "text_opacity": 40, "font_pct": 6,
                           "outline": False, "shadow": False},
}


def config_from_dict(data: dict) -> StampConfig:
    known = set(StampConfig.__dataclass_fields__)
    return StampConfig(**{k: v for k, v in data.items() if k in known})


def config_to_dict(cfg: StampConfig) -> dict:
    return asdict(cfg)


_POS_OVERRIDE_KEYS = ("text_pos", "text_x", "text_y", "logo_pos", "logo_x", "logo_y")


def with_override(cfg: StampConfig, override: dict | None) -> StampConfig:
    """Trả về bản sao StampConfig có áp dụng vị trí riêng của một ảnh (nếu có)."""
    if not override:
        return cfg
    updates = {k: override[k] for k in _POS_OVERRIDE_KEYS if k in override}
    return replace(cfg, **updates) if updates else cfg


def load_image(path: str) -> QImage | None:
    """Đọc ảnh. Áp dụng hướng xoay theo EXIF để ảnh hiển thị đúng chiều."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    img = reader.read()
    return None if img.isNull() else img


def load_logo(path: str) -> QImage | None:
    if not path or not os.path.isfile(path):
        return None
    img = QImage(path)
    return None if img.isNull() else img.convertToFormat(QImage.Format.Format_ARGB32)


def _anchor(pos: str, w: float, h: float, bw: float, bh: float, margin: float) -> tuple[float, float]:
    """Góc trên-trái của khối có kích thước (bw, bh) đặt tại vị trí cố định pos trong ảnh (w, h)."""
    col = pos[1]
    row = pos[0]
    x = {"l": margin, "c": (w - bw) / 2, "r": w - bw - margin}[col]
    y = {"t": margin, "m": (h - bh) / 2, "b": h - bh - margin}[row]
    return x, y


def _place(pos: str, fx: float, fy: float, w: float, h: float,
           bw: float, bh: float, margin: float) -> QRectF:
    """Đặt khối (bw × bh) vào ảnh: cố định theo pos, hoặc tự do theo (fx, fy) và được kẹp trong ảnh."""
    if pos == "free":
        x = min(max(fx * w, 0.0), max(0.0, w - bw))
        y = min(max(fy * h, 0.0), max(0.0, h - bh))
    else:
        x, y = _anchor(pos, w, h, bw, bh, margin)
    return QRectF(x, y, bw, bh)


def _text_metrics(cfg: StampConfig, w: float, h: float):
    lines = [ln for ln in cfg.text.splitlines() if ln.strip()]
    if not lines:
        return None
    short = min(w, h)
    font = QFont(cfg.font_family)
    font.setPixelSize(max(1, round(cfg.font_pct / 100 * short)))
    font.setBold(cfg.bold)
    fm = QFontMetricsF(font)
    line_h = fm.height()
    bw = max(fm.horizontalAdvance(ln) for ln in lines)
    bh = line_h * len(lines)
    return font, fm, lines, line_h, bw, bh


def layout(cfg: StampConfig, w: float, h: float, logo: QImage | None = None) -> dict:
    """Tính vùng chiếm chỗ của logo và của khối chữ (QRectF, theo pixel của ảnh w × h).

    Dùng chung cho vẽ và cho kéo thả, nên hai bên luôn khớp nhau.
    """
    short = min(w, h)
    margin = cfg.margin_pct / 100 * short
    result = {"text": None, "logo": None}

    if logo is not None and not logo.isNull():
        lw = max(1.0, cfg.logo_pct / 100 * w)
        lh = max(1.0, logo.height() * lw / logo.width())
        result["logo"] = _place(cfg.logo_pos, cfg.logo_x, cfg.logo_y, w, h, round(lw), round(lh), margin)

    metrics = _text_metrics(cfg, w, h)
    if metrics:
        _, _, _, _, bw, bh = metrics
        pad = cfg.outline_pct / 100 * short if cfg.outline else 0.0
        if cfg.box:
            pad += cfg.box_pad_pct / 100 * short
        result["text"] = _place(cfg.text_pos, cfg.text_x, cfg.text_y, w, h,
                                bw + 2 * pad, bh + 2 * pad, margin)
    return result


def render(base: QImage, cfg: StampConfig, logo: QImage | None = None) -> QImage:
    """Vẽ chữ và logo lên một bản sao của ảnh. Kích thước đầu ra = kích thước ảnh đưa vào."""
    out = base.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    w, h = float(out.width()), float(out.height())
    short = min(w, h)
    lay = layout(cfg, w, h, logo)

    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # 1) Logo / chữ ký PNG
    if lay["logo"] is not None:
        rect = lay["logo"]
        scaled = logo.scaled(round(rect.width()), round(rect.height()),
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        painter.setOpacity(max(0, min(100, cfg.logo_opacity)) / 100)
        painter.drawImage(rect.topLeft(), scaled)
        painter.setOpacity(1.0)

    # 2) Nền sau chữ, rồi chữ
    metrics = _text_metrics(cfg, w, h)
    if metrics and lay["text"] is not None:
        font, fm, lines, line_h, bw, bh = metrics
        block = lay["text"]
        pad = (block.width() - bw) / 2          # khoảng đệm tổng (viền + nền)
        opacity = max(0, min(100, cfg.text_opacity)) / 100

        if cfg.box:
            box_op = max(0, min(100, cfg.box_opacity)) / 100
            painter.setOpacity(box_op)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(cfg.box_color))
            radius = min(block.width(), block.height()) * 0.12
            painter.drawRoundedRect(block, radius, radius)
            painter.setBrush(Qt.BrushStyle.NoBrush)

        painter.setOpacity(opacity)
        x0 = block.x() + pad
        y0 = block.y() + pad
        shift = max(1.0, short * 0.004)
        stroke_width = max(1.0, 2 * cfg.outline_pct / 100 * short)
        for i, ln in enumerate(lines):
            path = QPainterPath()
            baseline = y0 + i * line_h + fm.ascent()
            path.addText(x0, baseline, font, ln)
            if cfg.shadow and cfg.fill == "solid":
                painter.fillPath(path.translated(shift, shift), QColor(0, 0, 0, 150))
            if cfg.fill == "hollow":
                # Chữ trong suốt: chỉ vẽ nét viền (màu viền, hoặc màu chữ nếu không bật viền)
                pen = QPen(QColor(cfg.outline_color if cfg.outline else cfg.color), stroke_width)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.strokePath(path, pen)
            else:
                if cfg.outline:
                    pen = QPen(QColor(cfg.outline_color), stroke_width)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.strokePath(path, pen)
                painter.fillPath(path, QColor(cfg.color))
        painter.setOpacity(1.0)

    painter.end()
    return out


def export_one(src: str, dest: str, cfg: StampConfig, logo: QImage | None,
               adjust_params=None, size: str = export_size.DEFAULT) -> tuple[bool, str]:
    """Đóng dấu một ảnh và ghi ra dest ở độ phân giải size. Trả về (thành công, thông báo)."""
    img = load_image(src)
    if img is None:
        return False, "Không đọc được ảnh"
    if adjust_params is not None:
        from adjust import apply_adjust  # chỉnh ảnh nền trước khi đóng dấu chữ
        img = apply_adjust(img, adjust_params)
    img = export_size.resize(img, size)
    result = render(img, cfg, logo)
    ext = os.path.splitext(dest)[1].lower()
    if ext in (".jpg", ".jpeg"):
        result = result.convertToFormat(QImage.Format.Format_RGB888)
    if result.size() != img.size():  # kiểm tra an toàn: đóng dấu không được làm đổi kích thước
        return False, "Kích thước đầu ra bị thay đổi khi đóng dấu"
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    writer = QImageWriter(dest)
    if ext in (".jpg", ".jpeg", ".webp"):
        writer.setQuality(100)
    if not writer.write(result):
        return False, writer.errorString() or "Không ghi được file"
    return True, f"{img.width()}×{img.height()} px"


def supported_output(ext: str) -> bool:
    fmt = ext.lower().lstrip(".").encode()
    return fmt in QImageWriter.supportedImageFormats()
