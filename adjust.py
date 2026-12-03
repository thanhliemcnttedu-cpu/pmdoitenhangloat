"""Chỉnh màu ảnh: sáng, tương phản, gamma, cân bằng trắng, bão hòa, nhiệt độ màu,
và chế độ tự động phân tích ảnh như một nhiếp ảnh gia.

Nguyên tắc:
- Chỉ dùng Qt và Python thuần, không thêm thư viện.
- Sáng, tương phản, gamma, cân bằng trắng và nhiệt độ là bảng tra 256 giá trị cho từng kênh
  (bytes.translate, rất nhanh).
- Bão hòa và độ nét dùng phép vẽ chồng của Qt (chạy bằng mã máy, không duyệt từng điểm ảnh
  bằng Python): ảnh mới = ảnh + mức * (ảnh - ảnh tham chiếu), tham chiếu là bản xám hoặc bản mờ.
- Ảnh xử lý ở dạng RGB32; kênh alpha (nếu có) được tách ra và gắn lại nguyên vẹn.
- Kích thước ảnh không đổi.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter


@dataclass
class AdjustParams:
    brightness: int = 0      # -100 .. 100
    contrast: int = 0        # -100 .. 100
    gamma: float = 1.0       # > 1 làm sáng vùng tối, < 1 làm tối vùng sáng
    saturation: int = 0      # -100 (đen trắng) .. 100 (màu rất đậm)
    temperature: int = 0     # -100 (lạnh) .. 100 (ấm)
    gain_r: float = 1.0      # cân bằng trắng theo kênh (do chế độ tự động đặt)
    gain_g: float = 1.0
    gain_b: float = 1.0
    auto: bool = False       # tự tính sáng/tương phản/gamma cho từng ảnh theo chính ảnh đó
    sharpen: int = 0         # 0 .. 100: làm nét (unsharp mask)

    def is_identity(self) -> bool:
        return (self.brightness == 0 and self.contrast == 0 and abs(self.gamma - 1.0) < 1e-3
                and self.saturation == 0 and self.temperature == 0
                and abs(self.gain_r - 1.0) < 1e-3 and abs(self.gain_g - 1.0) < 1e-3
                and abs(self.gain_b - 1.0) < 1e-3 and not self.auto
                and self.sharpen == 0)


def params_to_dict(p: AdjustParams) -> dict:
    return asdict(p)


def params_from_dict(data: dict | None) -> AdjustParams:
    if not isinstance(data, dict):
        return AdjustParams()
    known = {f.name for f in fields(AdjustParams)}
    p = AdjustParams(**{k: v for k, v in data.items() if k in known})
    p.brightness = max(-100, min(100, int(p.brightness)))
    p.contrast = max(-100, min(100, int(p.contrast)))
    p.gamma = max(0.4, min(3.0, float(p.gamma)))
    p.saturation = max(-100, min(100, int(p.saturation)))
    p.temperature = max(-100, min(100, int(p.temperature)))
    p.gain_r = max(0.5, min(1.8, float(p.gain_r)))
    p.gain_g = max(0.5, min(1.8, float(p.gain_g)))
    p.gain_b = max(0.5, min(1.8, float(p.gain_b)))
    p.auto = bool(p.auto)
    p.sharpen = max(0, min(100, int(p.sharpen)))
    return p


def build_lut(brightness: int = 0, contrast: int = 0, gamma: float = 1.0,
              low: int = 0, high: int = 255) -> bytes:
    """Bảng 256 giá trị: kéo mức (low..high) -> gamma -> tương phản -> độ sáng."""
    span = max(1, high - low)
    c = 1.0 + contrast / 100.0 * 1.5 if contrast >= 0 else 1.0 + contrast / 100.0 * 0.9
    shift = brightness * 255 / 100.0 * 0.6
    inv_gamma = 1.0 / max(gamma, 1e-3)
    table = bytearray(256)
    for v in range(256):
        x = (v - low) / span
        x = min(max(x, 0.0), 1.0)
        x = x ** inv_gamma
        y = (x * 255.0 - 128.0) * c + 128.0 + shift
        table[v] = max(0, min(255, round(y)))
    return bytes(table)


def temperature_luts(temperature: int) -> tuple[bytes, bytes]:
    """Bảng cho kênh đỏ và kênh xanh dương theo nhiệt độ (đỏ tăng, xanh giảm khi ấm)."""
    t = max(-100, min(100, temperature)) / 100.0
    red = bytearray(256)
    blue = bytearray(256)
    for v in range(256):
        if t >= 0:
            red[v] = min(255, round(v + (255 - v) * 0.22 * t))
            blue[v] = max(0, round(v * (1 - 0.30 * t)))
        else:
            red[v] = max(0, round(v * (1 + 0.30 * t)))
            blue[v] = min(255, round(v + (255 - v) * 0.22 * -t))
    return bytes(red), bytes(blue)


def _gain_table(table: bytes, gain: float) -> bytes:
    if abs(gain - 1.0) < 1e-3:
        return table
    return bytes(max(0, min(255, round(v * gain))) for v in table)


def _sample_pixels(img: QImage, size: int = 320) -> tuple[list[int], list[int], list[int]]:
    """Lấy mẫu điểm ảnh (R, G, B) để phân tích: thu ảnh về cỡ nhỏ rồi đọc, rất nhanh."""
    if max(img.width(), img.height()) > size + 80:
        img = img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.FastTransformation)
    rgb = img.convertToFormat(_RGB32)     # giữ biến: vùng nhớ phải còn sống khi đọc
    data = bytes(rgb.constBits())
    return list(data[2::4]), list(data[1::4]), list(data[0::4])


def sharpness(img: QImage) -> float | None:
    """Độ nét ước lượng: chênh lệch trung bình giữa hai điểm ảnh kề nhau ở vùng giữa ảnh.

    Chỉ có nghĩa với ảnh ở kích thước gốc; ảnh nhỏ (đã thu) trả về None.
    """
    from operator import sub

    w, h = img.width(), img.height()
    if min(w, h) < 1200:
        return None
    cw, ch = 768, 768
    gray = img.copy((w - cw) // 2, (h - ch) // 2, cw, ch).convertToFormat(QImage.Format.Format_Grayscale8)
    data = bytes(gray.constBits())[:gray.bytesPerLine() * ch]
    return sum(map(abs, map(sub, data[1:], data[:-1]))) / (len(data) - 1)


def analyse(img: QImage) -> tuple[int, int, float]:
    """Trả về (mức tối 1%, mức sáng 99%, độ sáng trung bình) của ảnh."""
    r, g, b = _sample_pixels(img)
    lum = sorted((x + y + z) // 3 for x, y, z in zip(r, g, b))
    if not lum:
        return 0, 255, 128.0
    lo = lum[int(len(lum) * 0.01)]
    hi = lum[min(len(lum) - 1, int(len(lum) * 0.99))]
    return lo, hi, sum(lum) / len(lum)


def auto_enhance(img: QImage) -> tuple[AdjustParams, list[str]]:
    """Phân tích ảnh như một nhiếp ảnh gia: tìm chỗ tối, thiếu sáng, ngả màu, nhạt màu, kém nét.

    Trả về (thông số đề xuất, danh sách nhận xét bằng tiếng Việt).
    """
    r, g, b = _sample_pixels(img)
    n = len(r)
    if n == 0:
        return AdjustParams(), ["Ảnh trống, không có gì để chỉnh."]
    lum = sorted((x + y + z) // 3 for x, y, z in zip(r, g, b))
    p_lo = lum[int(n * 0.02)]
    p_hi = lum[min(n - 1, int(n * 0.98))]
    mean = sum(lum) / n
    mr, mg, mb = sum(r) / n, sum(g) / n, sum(b) / n
    chroma = sum(max(x, y, z) - min(x, y, z) for x, y, z in zip(r, g, b)) / n

    notes: list[str] = []
    p = AdjustParams()

    # 1) Phơi sáng: ảnh tối được kéo sáng vùng giữa và vùng tối
    if mean < 115:
        p.gamma = round(1.0 + min(1.1, (115 - mean) / 115 * 1.3), 3)
        p.brightness = 6 if mean < 80 else 3
        notes.append("Ảnh thiếu sáng: đã nâng vùng tối và vùng giữa.")
    elif mean > 205:
        p.brightness = -6
        notes.append("Ảnh quá sáng (cháy sáng): đã hạ nhẹ độ sáng.")
    else:
        notes.append("Độ sáng tổng thể ổn.")

    # 2) Tương phản: dải sáng-tối hẹp thì làm rõ hơn
    spread = p_hi - p_lo
    if spread < 160:
        p.contrast = min(35, int((160 - spread) / 160 * 45))
        notes.append("Ảnh nhạt, dải sáng-tối hẹp: đã tăng tương phản.")
    elif spread > 238:
        p.contrast = -4
        notes.append("Tương phản rất mạnh: đã dịu bớt.")

    # 3) Cân bằng trắng (giả định thế giới xám): khử màu ngả
    total = mr + mg + mb
    avg = total / 3 if total > 0 else 1.0
    gains = []
    for m in (mr, mg, mb):
        raw = avg / m if m > 1 else 1.0
        # làm nhẹ 60% để giữ màu tự nhiên, rồi kẹp trong khoảng an toàn
        gains.append(min(1.35, max(0.75, 1.0 + (raw - 1.0) * 0.6)))
    p.gain_r, p.gain_g, p.gain_b = (round(x, 3) for x in gains)
    cast = max(abs(gains[0] - 1), abs(gains[1] - 1), abs(gains[2] - 1))
    if cast > 0.05:
        if gains[0] > gains[2] + 0.05:
            notes.append("Ảnh ngả xanh lam: đã cân bằng lại về trắng tự nhiên.")
        elif gains[2] > gains[0] + 0.05:
            notes.append("Ảnh ngả vàng/cam: đã cân bằng lại về trắng tự nhiên.")
        else:
            notes.append("Ảnh ngả màu: đã cân bằng trắng.")
    else:
        notes.append("Màu trắng tự nhiên, không cần cân bằng.")

    # 4) Bão hòa: ảnh nhạt thì tăng màu, ảnh quá đậm thì giảm
    target = 58.0
    if chroma < target * 0.7:
        p.saturation = min(45, int((target - chroma) / target * 70))
        notes.append("Màu nhạt: đã tăng bão hòa.")
    elif chroma > target * 1.7:
        p.saturation = -20
        notes.append("Màu quá đậm: đã giảm bão hòa.")
    else:
        notes.append("Độ bão hòa vừa phải.")

    # 5) Độ nét: ảnh mềm thì làm nét; ảnh rất tối làm nhẹ hơn để không nổi hạt nhiễu
    edge = sharpness(img)
    if edge is not None:
        level = 40 if edge < 1.5 else 25 if edge < 3.0 else 12 if edge < 5.0 else 0
        if level and mean < 80:
            level //= 2
        p.sharpen = level
        notes.append("Ảnh hơi mềm: đã làm nét." if level else "Độ nét tốt.")

    return p, notes


def auto_params(img: QImage) -> AdjustParams:
    """Tương thích ngược: chỉ lấy phần sáng (gamma) cho chế độ 'tự cân chỉnh' cũ."""
    lo, hi, mean = analyse(img)
    gamma = 1.0
    if mean < 118:
        gamma = 1.0 + min(1.2, (118 - mean) / 118 * 1.4)
    p = AdjustParams(gamma=round(gamma, 3))
    p._levels = (lo, hi)
    return p


_RGB32 = QImage.Format.Format_RGB32
_PLUS = QPainter.CompositionMode.CompositionMode_Plus
SHARPEN_GAIN = 1.5      # sharpen=100 tương ứng mức unsharp 150%


def _add(dst: QImage, src: QImage, amount: float) -> None:
    """dst = dst + amount * src (kẹp ở 255)."""
    qp = QPainter(dst)
    qp.setCompositionMode(_PLUS)
    while amount > 1e-3:
        qp.setOpacity(min(1.0, amount))
        qp.drawImage(0, 0, src)
        amount -= 1.0
    qp.end()


def _minus(a: QImage, b: QImage) -> QImage:
    """max(0, a - b) theo từng kênh: đảo a, cộng b, đảo lại."""
    out = a.copy()
    out.invertPixels()
    _add(out, b, 1.0)
    out.invertPixels()
    return out


def _push_away(img: QImage, ref: QImage, amount: float) -> QImage:
    """img + amount * (img - ref): đẩy ảnh ra xa ảnh tham chiếu (đậm màu hơn, nét hơn)."""
    out = img.copy()
    _add(out, _minus(img, ref), amount)
    out.invertPixels()
    _add(out, _minus(ref, img), amount)
    out.invertPixels()
    return out


def _blurred(img: QImage) -> QImage:
    """Bản mờ nhẹ: thu nhỏ rồi phóng lại. Hệ số theo cỡ ảnh để xem trước giống ảnh xuất."""
    w, h = img.width(), img.height()
    s = min(8.0, max(2.0, w / 600.0))
    small = img.scaled(max(1, round(w / s)), max(1, round(h / s)), Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
    return small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation).convertToFormat(_RGB32)


def _apply_luts(img: QImage, red: bytes, green: bytes, blue: bytes) -> QImage:
    """Áp bảng tra cho từng kênh của ảnh RGB32 (bộ nhớ xếp B, G, R, A)."""
    width, height = img.width(), img.height()
    buf = bytearray(img.constBits())
    identity = bytes(range(256))
    for offset, table in ((0, blue), (1, green), (2, red)):
        if table != identity:
            buf[offset::4] = buf[offset::4].translate(table)
    return QImage(buf, width, height, width * 4, _RGB32).copy()


def apply_adjust(img: QImage, p: AdjustParams) -> QImage:
    """Trả về ảnh đã chỉnh (bản sao, kích thước giữ nguyên)."""
    if p is None or p.is_identity():
        return img
    low, high = 0, 255
    gamma = p.gamma
    if p.auto:
        auto = auto_params(img)
        low, high = auto._levels
        high = max(high, low + 1)
        gamma = max(gamma, auto.gamma)
    base = build_lut(p.brightness, p.contrast, gamma, low, high)
    tables = [_gain_table(base, g) for g in (p.gain_r, p.gain_g, p.gain_b)]
    if p.temperature:
        red_t, blue_t = temperature_luts(p.temperature)
        tables[0] = bytes(red_t[v] for v in tables[0])
        tables[2] = bytes(blue_t[v] for v in tables[2])

    alpha = None
    if img.hasAlphaChannel():
        img = img.convertToFormat(QImage.Format.Format_ARGB32)
        alpha = img.convertToFormat(QImage.Format.Format_Alpha8)
    out = _apply_luts(img.convertToFormat(_RGB32), *tables)

    gray = None
    if p.saturation:
        gray = out.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(_RGB32)
    if p.saturation < 0:                      # nhạt dần: trộn với bản xám
        qp = QPainter(out)
        qp.setOpacity(-p.saturation / 100.0)
        qp.drawImage(0, 0, gray)
        qp.end()
    boost = p.saturation / 100.0 if p.saturation > 0 else 0.0
    sharp = p.sharpen / 100.0 * SHARPEN_GAIN
    if boost or sharp:
        # Gộp hai phép "đẩy xa" làm một: tham chiếu là bản xám pha bản mờ theo tỷ lệ
        ref = gray if boost else None
        if sharp:
            blur = _blurred(out)
            if ref is None:
                ref = blur
            else:
                qp = QPainter(ref)
                qp.setOpacity(sharp / (boost + sharp))
                qp.drawImage(0, 0, blur)
                qp.end()
            del blur
        out = _push_away(out, ref, boost + sharp)

    if alpha is not None:
        out = out.convertToFormat(QImage.Format.Format_ARGB32)
        out.setAlphaChannel(alpha)
    return out


def export_adjusted(src: str, dest: str, p: AdjustParams | None) -> tuple[bool, str]:
    """Chỉnh màu một ảnh và ghi ra dest (giữ nguyên kích thước; JPEG chất lượng 100).

    p = None: tự phân tích và tự chỉnh riêng cho ảnh này (auto_enhance).
    """
    import os

    from PySide6.QtGui import QImageWriter

    from stamp import load_image

    img = load_image(src)
    if img is None:
        return False, "Không đọc được ảnh"
    if p is None:
        p = auto_enhance(img)[0]
    result = apply_adjust(img, p)
    ext = os.path.splitext(dest)[1].lower()
    if ext in (".jpg", ".jpeg"):
        result = result.convertToFormat(QImage.Format.Format_RGB888)
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    writer = QImageWriter(dest)
    if ext in (".jpg", ".jpeg"):
        writer.setQuality(100)
    if not writer.write(result):
        return False, writer.errorString() or "Không ghi được file"
    return True, f"{img.width()}×{img.height()} px"
