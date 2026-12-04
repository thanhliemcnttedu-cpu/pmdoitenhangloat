"""Chỉnh màu ảnh: sáng, tương phản, gamma, cân bằng trắng, bão hòa, nhiệt độ màu,
và chế độ tự động phân tích ảnh như một nhiếp ảnh gia.

Nguyên tắc:
- Phần màu cơ bản chỉ dùng Qt và Python thuần. Khử nhiễu, da mịn, sáng chủ thể dùng OpenCV (vision.py);
  máy không có OpenCV thì ba mục này được bỏ qua.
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


# Các màu chỉnh riêng được: (khóa, tên, (trường thứ nhất, tên thanh trượt), (trường độ sáng, tên))
COLORS = (("red", "Đỏ", ("red_sat", "Độ đậm"), ("red_light", "Độ sáng")),
          ("yellow", "Vàng", ("yellow_sat", "Độ đậm"), ("yellow_light", "Độ sáng")),
          ("green", "Xanh lá", ("green_sat", "Độ đậm"), ("green_light", "Độ sáng")),
          ("blue", "Xanh dương", ("blue_sat", "Độ đậm"), ("blue_light", "Độ sáng")),
          ("white", "Trắng", ("white_warm", "Lạnh – ấm"), ("white_light", "Độ sáng")))
COLOR_FIELDS = tuple(field for entry in COLORS for field, _ in entry[2:])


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
    smooth: int = 0          # 0 .. 100: làm mịn nhẹ (dịu hạt nhiễu, da mềm hơn)
    low: int = 0             # mức đen và mức trắng được kéo về 0 và 255 (chế độ làm đều đặt)
    high: int = 255
    keep_shadows: bool = False   # khi hạ sáng (gamma < 1): chủ yếu hạ vùng sáng, giữ chi tiết vùng tối
    denoise: int = 0         # 0 .. 100: khử nhiễu (nhiễu màu và hạt), giữ đường nét
    skin: int = 0            # 0 .. 100: da mịn, chỉ trên khuôn mặt tìm thấy
    subject: int = 0         # 0 .. 100: làm sáng riêng người (quanh khuôn mặt và thân)
    sky: int = 0             # 0 .. 100: nhuộm xanh bầu trời trắng (chỉ khi máy nhận ra bầu trời)
    highlights: int = 0      # -100 .. 100: chỉnh riêng độ sáng của vùng sáng
    red_sat: int = 0         # chỉnh riêng từng màu, đều -100 .. 100: độ đậm (sat) và độ sáng (light)
    red_light: int = 0
    yellow_sat: int = 0
    yellow_light: int = 0
    green_sat: int = 0
    green_light: int = 0
    blue_sat: int = 0
    blue_light: int = 0
    white_warm: int = 0      # vùng trắng: < 0 trắng lạnh, > 0 trắng ấm
    white_light: int = 0

    def has_color_mix(self) -> bool:
        return any(getattr(self, name) for name in COLOR_FIELDS)

    def is_identity(self) -> bool:
        return (self.brightness == 0 and self.contrast == 0 and abs(self.gamma - 1.0) < 1e-3
                and self.saturation == 0 and self.temperature == 0
                and abs(self.gain_r - 1.0) < 1e-3 and abs(self.gain_g - 1.0) < 1e-3
                and abs(self.gain_b - 1.0) < 1e-3 and not self.auto
                and self.sharpen == 0 and self.smooth == 0 and self.low == 0 and self.high == 255
                and self.denoise == 0 and self.skin == 0 and self.subject == 0 and self.sky == 0
                and self.highlights == 0 and not self.has_color_mix())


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
    p.smooth = max(0, min(100, int(p.smooth)))
    p.denoise = max(0, min(100, int(p.denoise)))
    p.skin = max(0, min(100, int(p.skin)))
    p.subject = max(0, min(100, int(p.subject)))
    p.sky = max(0, min(100, int(p.sky)))
    p.keep_shadows = bool(p.keep_shadows)
    for name in ("highlights", *COLOR_FIELDS):
        setattr(p, name, max(-100, min(100, int(getattr(p, name)))))
    p.low = max(0, min(120, int(p.low)))
    p.high = max(p.low + 1, min(255, int(p.high)))
    return p


def build_lut(brightness: int = 0, contrast: int = 0, gamma: float = 1.0,
              low: int = 0, high: int = 255, keep_shadows: bool = False, highlights: int = 0) -> bytes:
    """Bảng 256 giá trị: kéo mức (low..high) -> gamma -> vùng sáng -> tương phản -> độ sáng.

    highlights chỉ tác động lên phần sáng (từ khoảng 35% trở lên, mạnh dần về phía trắng).

    keep_shadows (chỉ khi gamma < 1): trộn gamma theo độ sáng của điểm ảnh, vùng tối gần như giữ nguyên.
    """
    span = max(1, high - low)
    c = 1.0 + contrast / 100.0 * 1.5 if contrast >= 0 else 1.0 + contrast / 100.0 * 0.9
    shift = brightness * 255 / 100.0 * 0.6
    inv_gamma = 1.0 / max(gamma, 1e-3)
    soft = keep_shadows and inv_gamma > 1.0
    table = bytearray(256)
    for v in range(256):
        x = (v - low) / span
        x = min(max(x, 0.0), 1.0)
        x = x * (1.0 - x) + x ** (inv_gamma + 1.0) if soft else x ** inv_gamma
        if highlights:
            u = min(max((x - 0.35) / 0.65, 0.0), 1.0)
            weight = u * u * (3.0 - 2.0 * u)
            x = min(1.0, x + highlights / 100.0 * (0.22 if highlights > 0 else 0.25) * weight)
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
    r, g, b = _channels(img)
    return list(r), list(g), list(b)


def _channels(img: QImage) -> tuple[bytes, bytes, bytes]:
    rgb = img.convertToFormat(_RGB32)     # giữ biến: vùng nhớ phải còn sống khi đọc
    data = bytes(rgb.constBits())
    return data[2::4], data[1::4], data[0::4]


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


# ---------------------------------------------------------------- làm đều cả bộ ảnh
# Hai mức dưới đây cân theo bộ ảnh người dùng tự chỉnh (17 ảnh trùng tên: sáng 107 -> 154, màu 44 -> 70,
# nhưng 2-6% điểm bị cháy trắng). Lấy gần gu đó, dừng ở mức vùng sáng chưa cháy.
TARGET_MEAN = 145.0      # mức sáng chung (0..255) mà mọi ảnh được đưa về
TARGET_CHROMA = 66.0     # độ tươi màu chung
EXTRAS = {"denoise": 30, "subject": 35, "skin": 45, "sky": 65}   # mức mặc định của ba ô làm đẹp thêm
GROUP_NAMES = {"dark": "tối", "bright": "cháy sáng", "flat": "nhạt màu", "ok": "ổn"}


def _weighted(img: QImage) -> tuple[tuple, tuple]:
    """Mẫu điểm ảnh của cả ảnh và của vùng giữa (nơi thường có chủ thể), mỗi phần là (R, G, B)."""
    if max(img.width(), img.height()) > 400:
        img = img.scaled(320, 320, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.FastTransformation)
    w, h = img.width(), img.height()
    centre = img.copy(w // 4, h // 4, max(1, w // 2), max(1, h // 2))
    return _channels(img), _channels(centre)


def _mean(parts: tuple, tables=None) -> float:
    """Độ sáng trung bình, vùng giữa ảnh tính nặng gấp đôi; tables = bảng tra (R, G, B) nếu có."""
    total = 0.0
    for rgb in parts:
        n = len(rgb[0]) or 1
        if tables is None:
            total += sum(map(sum, rgb)) / (3 * n)
        else:
            total += sum(sum(c.translate(t)) for c, t in zip(rgb, tables)) / (3 * n)
    return total / len(parts)


def photo_stats(img: QImage) -> dict:
    """Số đo nhanh của một ảnh: mean (độ sáng, ưu tiên vùng giữa), clip (tỷ lệ điểm cháy trắng),
    chroma (độ tươi màu). Dùng được với ảnh thu nhỏ."""
    whole, centre = _weighted(img)
    r, g, b = whole
    n = len(r)
    if not n:
        return {"mean": 128.0, "clip": 0.0, "chroma": TARGET_CHROMA}
    clip = sum(1 for x, y, z in zip(r, g, b) if x + y + z >= 744) / n
    chroma = sum(max(x, y, z) - min(x, y, z) for x, y, z in zip(r, g, b)) / n
    return {"mean": _mean((whole, centre)), "clip": clip, "chroma": chroma}


def classify(stats: dict) -> str:
    """Xếp ảnh vào nhóm: dark (tối), bright (cháy sáng), flat (nhạt màu), ok (ổn)."""
    if stats["clip"] > 0.08 or stats["mean"] > 172:
        return "bright"
    if stats["mean"] < 96:
        return "dark"
    if 10 <= stats["chroma"] < 36:
        return "flat"
    return "ok"


def _neutral_gains(r: bytes, g: bytes, b: bytes) -> list[float]:
    """Cân bằng trắng chỉ dựa trên các điểm gần trung tính (tường, đường, áo trắng).

    Cảnh toàn áo đồng phục xanh hay phông vàng sẽ không bị "khử" nhầm màu thật. Quá ít điểm trung tính
    thì giữ nguyên màu.
    """
    sr = sg = sb = count = 0
    for x, y, z in zip(r, g, b):
        top = max(x, y, z)
        if 60 <= top <= 240 and top - min(x, y, z) <= top * 0.22:
            sr += x
            sg += y
            sb += z
            count += 1
    if count < len(r) * 0.04:
        return [1.0, 1.0, 1.0]
    avg = (sr + sg + sb) / 3
    return [min(1.18, max(0.85, 1.0 + (avg / max(1, m) - 1.0) * 0.6)) for m in (sr, sg, sb)]


def _tables(gamma: float, low: int, high: int, gains) -> list[bytes]:
    base = build_lut(0, 0, gamma, low, high, True)
    return [_gain_table(base, g) for g in gains]


def match_params(img: QImage, target: float = TARGET_MEAN) -> tuple[AdjustParams, str]:
    """Tính bộ chỉnh đưa ảnh về mức sáng chung `target` và độ tươi màu chung.

    Ảnh tối được kéo sáng, ảnh cháy được hạ xuống, ảnh nhạt được làm tươi; trả về (bộ chỉnh, nhóm).
    Vùng đã cháy trắng hẳn trong ảnh gốc không còn chi tiết để cứu, chỉ hạ được vùng xung quanh.
    """
    whole, centre = _weighted(img)
    r, g, b = whole
    n = len(r)
    if not n:
        return AdjustParams(), "ok"
    stats = photo_stats(img)
    group = classify(stats)
    p = AdjustParams()
    if stats["mean"] > target:               # ảnh vốn sáng (nắng gắt, phông sáng) không ép hẳn xuống: giữ độ trong
        target += (stats["mean"] - target) * 0.2

    gains = _neutral_gains(r, g, b)          # cân bằng trắng nhẹ
    p.gain_r, p.gain_g, p.gain_b = (round(x, 3) for x in gains)

    # mức đen, mức trắng: kéo vừa phải, không ép ảnh vốn dịu thành gắt
    lum = sorted((x + y + z) // 3 for x, y, z in zip(r, g, b))
    p.low = min(48, lum[int(n * 0.005)], int(sum(lum) / n * 0.3))   # ảnh gần một màu: không kéo thành đen
    p.high = 255 if group == "bright" else max(208, lum[min(n - 1, int(n * 0.995))])

    # tìm gamma để độ sáng (ưu tiên vùng giữa) về đúng mức chung
    if _mean((whole, centre), _tables(1.0, p.low, p.high, gains)) > target:
        p.low = min(p.low, 10)                # đang phải hạ sáng: không dìm thêm vùng tối
    lo_g, hi_g = 0.3, 3.0
    for _ in range(14):
        mid = (lo_g + hi_g) / 2
        if _mean((whole, centre), _tables(mid, p.low, p.high, gains)) < target:
            lo_g = mid
        else:
            hi_g = mid
    p.gamma = round((lo_g + hi_g) / 2, 3)
    p.keep_shadows = p.gamma < 1.0

    # độ tươi màu sau khi chỉnh sáng: đưa 70% quãng đường về mức chung
    tables = _tables(p.gamma, p.low, p.high, gains)
    r2, g2, b2 = (c.translate(t) for c, t in zip(whole, tables))
    chroma = sum(max(x, y, z) - min(x, y, z) for x, y, z in zip(r2, g2, b2)) / n
    if chroma >= 10:                     # ảnh gần như đen trắng thì giữ nguyên, không ép màu
        sat = round((TARGET_CHROMA / chroma - 1.0) * 70)
        top_sat = 25 if group == "bright" else 40
        p.saturation = max(-10, min(top_sat, sat)) if abs(sat) > 4 else 0     # ảnh vốn tươi: chỉ dịu rất nhẹ

    # độ nét; ảnh phải kéo sáng nhiều thì làm nét ít và làm mịn nhẹ để không nổi hạt nhiễu
    edge = sharpness(img)
    if edge is not None:
        p.sharpen = 40 if edge < 1.5 else 25 if edge < 3.0 else 12 if edge < 5.0 else 0
    if p.gamma > 1.5:
        p.sharpen //= 2
        p.denoise = 40                   # kéo sáng nhiều thì nhiễu vùng tối nổi lên: khử nhiễu
    return p, group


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


def _blurred(img: QImage, k: float = 1.0) -> QImage:
    """Bản mờ nhẹ: thu nhỏ rồi phóng lại. Hệ số theo cỡ ảnh để xem trước giống ảnh xuất."""
    w, h = img.width(), img.height()
    s = max(1.5, min(8.0, max(2.0, w / 600.0)) * k)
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


def apply_adjust(img: QImage, p: AdjustParams, on_detail=None) -> QImage:
    """Trả về ảnh đã chỉnh (bản sao, kích thước giữ nguyên)."""
    if p is None or p.is_identity():
        return img
    low, high = p.low, p.high
    gamma = p.gamma
    if p.auto:
        auto = auto_params(img)
        low, high = auto._levels
        high = max(high, low + 1)
        gamma = max(gamma, auto.gamma)
    base = build_lut(p.brightness, p.contrast, gamma, low, high, p.keep_shadows, p.highlights)
    tables = [_gain_table(base, g) for g in (p.gain_r, p.gain_g, p.gain_b)]
    if p.temperature:
        red_t, blue_t = temperature_luts(p.temperature)
        tables[0] = bytes(red_t[v] for v in tables[0])
        tables[2] = bytes(blue_t[v] for v in tables[2])

    color_space = img.colorSpace()            # các bước dưới dựng ảnh mới, phải gắn lại hồ sơ màu
    alpha = None
    if img.hasAlphaChannel():
        img = img.convertToFormat(QImage.Format.Format_ARGB32)
        alpha = img.convertToFormat(QImage.Format.Format_Alpha8)
    out = _apply_luts(img.convertToFormat(_RGB32), *tables)

    if on_detail is not None and (p.saturation or p.sharpen or p.smooth or p.denoise or p.skin or p.subject or p.sky
                                  or p.has_color_mix()):
        on_detail()
    if p.denoise or p.skin or p.subject or p.sky:
        import vision
        out = vision.beautify(out, p.denoise, p.subject, p.skin, p.sky)
    if p.has_color_mix():
        import vision
        out = vision.mix_colors(out, p)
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
    if p.smooth:                              # làm mịn: pha một phần bản mờ rất nhẹ vào ảnh
        qp = QPainter(out)
        qp.setOpacity(p.smooth / 100.0 * 0.7)
        qp.drawImage(0, 0, _blurred(out, 0.4))
        qp.end()

    if alpha is not None:
        out = out.convertToFormat(QImage.Format.Format_ARGB32)
        out.setAlphaChannel(alpha)
    if color_space.isValid():
        out.setColorSpace(color_space)
    return out


STAGES = ("Đọc ảnh", "Phân tích ảnh", "Chỉnh sáng, tương phản, cân bằng trắng",
          "Khử nhiễu, sáng chủ thể, da mịn, màu, độ nét",
          "Ghi file chất lượng cao")


def describe(p: AdjustParams) -> str:
    """Kể bằng lời những chỉnh sửa trong một bộ thông số."""
    parts = []
    if p.gamma > 1.03:
        parts.append(f"kéo sáng ×{p.gamma:.2f}")
    elif p.gamma < 0.97:
        parts.append("hạ vùng sáng" + (", giữ vùng tối" if p.keep_shadows else f" ×{p.gamma:.2f}"))
    if p.highlights:
        parts.append(f"vùng sáng {p.highlights:+d}")
    if p.brightness:
        parts.append(f"độ sáng {p.brightness:+d}")
    if p.contrast:
        parts.append(f"tương phản {p.contrast:+d}")
    if p.low or p.high < 255:
        parts.append(f"mức đen/trắng {p.low}–{p.high}")
    if p.auto:
        parts.append("tự cân mức sáng riêng")
    if max(abs(p.gain_r - 1), abs(p.gain_g - 1), abs(p.gain_b - 1)) > 0.02:
        parts.append("cân bằng trắng")
    if p.temperature:
        parts.append(f"nhiệt độ {p.temperature:+d}")
    if p.saturation:
        parts.append(f"màu {p.saturation:+d}")
    if p.sharpen:
        parts.append(f"làm nét {p.sharpen}")
    if p.smooth:
        parts.append(f"làm mịn {p.smooth}")
    if p.denoise:
        parts.append(f"khử nhiễu {p.denoise}")
    if p.subject:
        parts.append(f"sáng chủ thể {p.subject}")
    if p.skin:
        parts.append(f"da mịn {p.skin}")
    if p.sky:
        parts.append(f"trời xanh {p.sky}")
    for _, name, *fields_ in COLORS:
        changed = [f"{label.lower()} {getattr(p, field):+d}" for field, label in fields_ if getattr(p, field)]
        if changed:
            parts.append(f"màu {name.lower()}: " + ", ".join(changed))
    return " · ".join(parts) if parts else "giữ nguyên"


def verdict(stats: dict) -> str:
    """Nhận xét chất lượng ảnh sau khi chỉnh."""
    if stats["clip"] > 0.10:
        return f"Xem lại: còn {stats['clip'] * 100:.0f}% điểm trắng cháy"
    if stats["mean"] < 96:
        return "Xem lại: còn hơi tối"
    if stats["mean"] > 180:
        return "Xem lại: còn sáng gắt"
    return "Đạt"


def export_adjusted(src: str, dest: str, p: AdjustParams | None,
                    match: float | None = None, on_step=None, report: dict | None = None,
                    extras: dict | None = None, size: str | None = None) -> tuple[bool, str]:
    """Chỉnh màu một ảnh và ghi ra dest ở độ phân giải size (None = mặc định của export_size; JPEG chất lượng 100).

    p = None: tự phân tích và tự chỉnh riêng cho ảnh này (auto_enhance).
    match = mức sáng chung: bỏ qua p, chỉnh để ảnh về đúng mức sáng và độ tươi màu chung (match_params).
    extras = {"denoise", "subject", "skin"}: mức làm đẹp thêm cho hai chế độ máy tự tính (match, p = None).
    Ảnh ra không bao giờ kém nét hơn ảnh gốc: nếu đo thấy mềm hơn thì làm nét bù.
    on_step(i) được gọi khi bắt đầu bước STAGES[i]; report (nếu có) nhận số đo trước và sau.
    """
    import os

    from PySide6.QtGui import QImageWriter

    import export_size
    from stamp import load_image

    size = size or export_size.DEFAULT
    step = on_step or (lambda i: None)
    step(0)
    img = load_image(src)
    if img is None:
        return False, "Không đọc được ảnh"
    step(1)
    if match is not None:
        p = match_params(img, match)[0]
    elif p is None:
        p = auto_enhance(img)[0]
    else:
        extras = None
    if extras:
        even = None
        if match is not None and extras.get("subject"):      # làm sáng người đẩy độ sáng lên: đo trên bản nhỏ
            small = img.scaled(640, 640, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            even = photo_stats(apply_adjust(small, p))["mean"]
        for key, value in extras.items():
            setattr(p, key, max(getattr(p, key), int(value)))
        if even:                                             # rồi bớt kéo sáng để cả bộ vẫn về đúng mức chung
            from math import log
            lifted = photo_stats(apply_adjust(small, p))["mean"]
            if lifted > even + 1 and 1 < even < 254 and lifted < 254:
                p.gamma = round(max(0.4, p.gamma * log(lifted / 255) / log(even / 255)), 3)
                p.keep_shadows = p.gamma < 1.0
    before = photo_stats(img) if report is not None else None
    step(2)
    result = apply_adjust(img, p, on_detail=lambda: step(3))
    sharp_in, sharp_out = sharpness(img), sharpness(result)
    if sharp_in and sharp_out and sharp_out < sharp_in:      # mềm hơn gốc (do khử nhiễu, da mịn): làm nét bù
        result = apply_adjust(result, AdjustParams(sharpen=min(60, round((sharp_in / sharp_out - 1) * 150) + 6)))
        sharp_out = sharpness(result)
    result = export_size.resize(result, size)            # đổi cỡ sau cùng, khi ảnh đã chỉnh xong ở đủ chi tiết
    if report is not None:
        after = photo_stats(result)
        report.update(out=dest, width=result.width(), height=result.height(), size=size,
                      source_width=img.width(), source_height=img.height(), ops=describe(p), before=before["mean"],
                      after=after["mean"], clip=after["clip"], verdict=verdict(after),
                      sharp_in=sharp_in, sharp_out=sharp_out)
    step(4)
    ext = os.path.splitext(dest)[1].lower()
    if ext in (".jpg", ".jpeg"):
        result = result.convertToFormat(QImage.Format.Format_RGB888)
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    writer = QImageWriter(dest)
    if ext in (".jpg", ".jpeg", ".webp"):
        writer.setQuality(100)
    if not writer.write(result):
        return False, writer.errorString() or "Không ghi được file"
    if report is not None:
        report["bytes"] = os.path.getsize(dest)
    return True, f"{result.width()}×{result.height()} px"
