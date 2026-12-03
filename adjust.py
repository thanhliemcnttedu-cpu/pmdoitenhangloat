"""Chỉnh màu ảnh: sáng, tương phản, gamma, cân bằng trắng, bão hòa, nhiệt độ màu,
và chế độ tự động phân tích ảnh như một nhiếp ảnh gia.

Nguyên tắc:
- Chỉ dùng Qt và Python thuần, không thêm thư viện.
- Sáng, tương phản, gamma, cân bằng trắng và nhiệt độ là bảng tra 256 giá trị cho từng kênh
  (bytes.translate, rất nhanh).
- Bão hòa cần trộn kênh nên duyệt từng điểm ảnh (khoảng 11 giây cho 24 megapixel).
- Ảnh đổi sang RGBA8888 để mọi dòng có cùng độ dài; kênh alpha được giữ nguyên.
- Kích thước ảnh không đổi.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields

from PySide6.QtGui import QImage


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

    def is_identity(self) -> bool:
        return (self.brightness == 0 and self.contrast == 0 and abs(self.gamma - 1.0) < 1e-3
                and self.saturation == 0 and self.temperature == 0
                and abs(self.gain_r - 1.0) < 1e-3 and abs(self.gain_g - 1.0) < 1e-3
                and abs(self.gain_b - 1.0) < 1e-3 and not self.auto)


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


def _sample_pixels(img: QImage, step: int = 16) -> tuple[list[int], list[int], list[int]]:
    """Lấy mẫu điểm ảnh (R, G, B) để phân tích, không đọc hết điểm ảnh."""
    rgba = img.convertToFormat(QImage.Format.Format_RGBA8888)
    data = bytes(rgba.constBits())
    return list(data[0::4][::step]), list(data[1::4][::step]), list(data[2::4][::step])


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
    """Phân tích ảnh như một nhiếp ảnh gia: tìm chỗ tối, thiếu sáng, ngả màu, nhạt màu.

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


def _apply_saturation(buf: bytearray, saturation: int) -> None:
    """Trộn mỗi kênh với độ sáng của điểm ảnh: âm = nhạt dần, dương = đậm hơn.

    Dùng map() của C và bảng tra hai chiều (độ sáng x giá trị kênh).
    """
    from array import array
    from itertools import repeat
    from operator import add, lshift, mul, rshift

    k = 1.0 + max(-100, min(100, saturation)) / 100.0
    k256 = round(k * 256)
    table = bytearray(65536)
    for y in range(256):
        base = y << 8
        for c in range(256):
            v = y + (((c - y) * k256) >> 8)
            table[base + c] = 0 if v < 0 else (255 if v > 255 else v)
    table = bytes(table)

    r = bytes(buf[0::4])
    g = bytes(buf[1::4])
    b = bytes(buf[2::4])
    luma_sum = map(add, map(add, map(mul, r, repeat(77)), map(mul, g, repeat(150))),
                   map(mul, b, repeat(29)))
    luma = bytes(map(rshift, luma_sum, repeat(8)))
    row_base = array("H", map(lshift, luma, repeat(8)))

    def mix(channel: bytes) -> bytes:
        return bytes(map(table.__getitem__, map(add, row_base, channel)))

    buf[0::4] = mix(r)
    buf[1::4] = mix(g)
    buf[2::4] = mix(b)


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

    out = img.convertToFormat(QImage.Format.Format_RGBA8888).copy()
    width, height = out.width(), out.height()
    buf = bytearray(out.bits())
    red_t, blue_t = temperature_luts(p.temperature) if p.temperature else (None, None)
    gains = (p.gain_r, p.gain_g, p.gain_b)
    for channel in (0, 1, 2):
        table = _gain_table(base, gains[channel])
        if p.temperature and channel == 0:
            table = bytes(red_t[v] for v in table)
        elif p.temperature and channel == 2:
            table = bytes(blue_t[v] for v in table)
        buf[channel::4] = bytes(buf[channel::4]).translate(table)
    if p.saturation:
        _apply_saturation(buf, p.saturation)
    return QImage(bytes(buf), width, height, width * 4, QImage.Format.Format_RGBA8888).copy()


def export_adjusted(src: str, dest: str, p: AdjustParams) -> tuple[bool, str]:
    """Chỉnh màu một ảnh và ghi ra dest (giữ nguyên kích thước; JPEG chất lượng 100)."""
    import os

    from PySide6.QtGui import QImageWriter

    from stamp import load_image

    img = load_image(src)
    if img is None:
        return False, "Không đọc được ảnh"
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
