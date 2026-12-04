"""Phần "nhìn" bằng OpenCV: tìm khuôn mặt, đoán mắt nhắm, khử nhiễu, làm mịn da, làm sáng chủ thể.

Thư viện: opencv-python-headless (kèm numpy). Mô hình tìm khuôn mặt: YuNet của OpenCV Zoo
(assets/models/face_yunet.onnx, giấy phép MIT). Thiếu thư viện hoặc mô hình thì available() trả False
và các trang vẫn chạy như trước, chỉ không có các tính năng này.

Mắt nhắm là PHỎNG ĐOÁN bằng hình học (không phải mô hình đã huấn luyện về mắt): mắt mở có khối tối tròn
(lòng đen), mắt nhắm chỉ còn một vệt mảnh nằm ngang. Chỉ dùng để gợi ý người dùng xem lại.
"""

from __future__ import annotations

import os
import sys
import threading

from PySide6.QtGui import QImage

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")     # bỏ các dòng cảnh báo của bộ suy luận
try:
    import cv2
    import numpy as np
except ImportError:                                   # pragma: no cover - máy không có OpenCV
    cv2 = None
    np = None

FACE_INPUT = 1280        # cạnh dài của ảnh đưa vào bộ tìm khuôn mặt
FACE_SCORE = 0.75        # độ tin tối thiểu của một khuôn mặt
EYE_MIN_DIST = 26        # khoảng cách hai mắt tối thiểu (px, trên ảnh soi mắt) để dám đoán mắt nhắm
EYE_CLOSED = 0.70        # cả hai mắt có độ mở dưới mức này: coi là nhắm (cân trên 151 khuôn mặt thật)
EYE_OPEN = 0.85          # độ mở từ mức này: chắc là mở

_local = threading.local()


def _model_path() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", "models", "face_yunet.onnx")


def available() -> bool:
    return cv2 is not None and hasattr(cv2, "FaceDetectorYN") and os.path.exists(_model_path())


# ------------------------------------------------------------------ chỉnh riêng từng màu
# Điểm neo (sắc độ 0..360, trọng số): chuyển dần giữa hai màu kề nhau để không lộ ranh giới.
HUE_WEIGHTS = {"red": ((0, 15, 45, 300, 345, 360), (1, 1, 0, 0, 1, 1)),
               "yellow": ((0, 20, 40, 65, 85, 360), (0, 0, 1, 1, 0, 0)),
               "green": ((0, 65, 85, 160, 185, 360), (0, 0, 1, 1, 0, 0)),
               "blue": ((0, 160, 190, 255, 285, 360), (0, 0, 1, 1, 0, 0))}
MIX_ROWS = 256      # xử lý từng dải ngang để ảnh lớn không tốn nhiều bộ nhớ


def has_cv() -> bool:
    return cv2 is not None


def _mix_strip(bgr, p):
    """Một dải ảnh BGR uint8 -> dải đã chỉnh màu."""
    hsv = cv2.cvtColor(bgr.astype(np.float32) / 255.0, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    colourful = np.clip((s - 0.08) / 0.25, 0.0, 1.0)         # điểm xám, trắng không bị chỉnh theo sắc độ
    sat_gain = np.zeros_like(s)
    light_gain = np.zeros_like(s)
    for key, (hues, weights) in HUE_WEIGHTS.items():
        sat, light = getattr(p, key + "_sat"), getattr(p, key + "_light")
        if not (sat or light):
            continue
        w = np.interp(h, hues, weights).astype(np.float32) * colourful
        sat_gain += w * (sat / 100.0)
        light_gain += w * (light / 100.0)
    # vùng trắng: rất sáng và gần như không màu (tính trên ảnh trước khi chỉnh)
    white = np.clip((v - 0.60) / 0.2, 0.0, 1.0) * np.clip((0.30 - s) / 0.18, 0.0, 1.0)
    s = np.clip(s * (1.0 + sat_gain), 0.0, 1.0)
    v = np.clip(v * (1.0 + 0.35 * light_gain) * (1.0 + 0.25 * (p.white_light / 100.0) * white), 0.0, 1.0)
    out = cv2.cvtColor(cv2.merge((h, s, v)), cv2.COLOR_HSV2BGR)
    if p.white_warm:
        t = p.white_warm / 100.0 * white
        out[..., 0] *= 1.0 - 0.14 * t
        out[..., 2] *= 1.0 + 0.10 * t
    return np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8)


def mix_colors(img: QImage, p) -> QImage:
    """Chỉnh riêng đỏ, vàng, xanh lá, xanh dương, trắng cho một QImage RGB32. Không có OpenCV thì giữ nguyên."""
    if not has_cv() or not p.has_color_mix():
        return img
    bgr = to_bgr(img)
    for top in range(0, bgr.shape[0], MIX_ROWS):
        bgr[top:top + MIX_ROWS] = _mix_strip(bgr[top:top + MIX_ROWS], p)
    return from_bgr(bgr)


# ------------------------------------------------------------------ QImage <-> numpy
def to_bgr(img: QImage):
    """QImage -> mảng BGR (bản sao riêng)."""
    rgb = img.convertToFormat(QImage.Format.Format_RGB32)
    w, h = rgb.width(), rgb.height()
    arr = np.frombuffer(rgb.constBits(), np.uint8, h * rgb.bytesPerLine()).reshape(h, rgb.bytesPerLine() // 4, 4)
    return np.ascontiguousarray(arr[:, :w, :3])


def from_bgr(arr) -> QImage:
    """Mảng BGR -> QImage RGB32 (bản sao riêng)."""
    h, w = arr.shape[:2]
    bgra = np.empty((h, w, 4), np.uint8)
    bgra[..., :3] = arr
    bgra[..., 3] = 255
    return QImage(bgra.data, w, h, w * 4, QImage.Format.Format_RGB32).copy()


# ------------------------------------------------------------------ khuôn mặt
def _detector():
    det = getattr(_local, "det", None)
    if det is None:
        # đọc mô hình qua bộ nhớ: đường dẫn có dấu tiếng Việt vẫn chạy
        with open(_model_path(), "rb") as fh:
            data = np.frombuffer(fh.read(), np.uint8)
        det = cv2.FaceDetectorYN.create("onnx", data, np.empty(0, np.uint8), (320, 320), FACE_SCORE, 0.3, 200)
        _local.det = det
    return det


def find_faces(bgr) -> list[dict]:
    """Các khuôn mặt trong ảnh: box (x, y, w, h), mắt phải, mắt trái (theo người trong ảnh), mũi, score.

    Toạ độ theo ảnh đưa vào. Mỗi luồng có bộ dò riêng.
    """
    if not available():
        return []
    h, w = bgr.shape[:2]
    scale = min(1.0, FACE_INPUT / max(w, h))
    small = cv2.resize(bgr, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA) \
        if scale < 1.0 else bgr
    det = _detector()
    det.setInputSize((small.shape[1], small.shape[0]))
    _, found = det.detect(small)
    out = []
    for row in (found if found is not None else []):
        v = [float(x) / scale for x in row[:14]]
        out.append({"box": (v[0], v[1], v[2], v[3]), "eyes": ((v[4], v[5]), (v[6], v[7])),
                    "nose": (v[8], v[9]), "score": float(row[14])})
    return out


def eye_openness(gray, eye: tuple[float, float], dist: float) -> float | None:
    """Độ mở của một mắt (khoảng 0,5 = vệt mảnh, từ 0,85 = mở rõ); None nếu không đo được.

    Cắt ô quanh mắt, lấy các điểm tối nhất (lòng đen, mi mắt), rồi đo bề dày theo chiều dọc của khối tối
    ở giữa so với chiều cao ô (ô cao 0,3 lần khoảng cách hai mắt).
    """
    half_w, half_h = dist * 0.24, dist * 0.15
    x0, x1 = round(eye[0] - half_w), round(eye[0] + half_w)
    y0, y1 = round(eye[1] - half_h), round(eye[1] + half_h)
    if x0 < 0 or y0 < 0 or x1 >= gray.shape[1] or y1 >= gray.shape[0] or x1 - x0 < 10:
        return None
    patch = cv2.resize(gray[y0:y1, x0:x1], (48, 30), interpolation=cv2.INTER_CUBIC)
    patch = cv2.GaussianBlur(patch, (3, 3), 0)
    lo, hi = np.percentile(patch, (3, 97))
    if hi - lo < 28:                                  # ô phẳng: mắt bị che, quá mờ hoặc quá tối
        return None
    dark = (patch < lo + (hi - lo) * 0.33).astype(np.uint8)
    n, labels, stats, cents = cv2.connectedComponentsWithStats(dark, 8)
    best, best_area = None, 0
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area > best_area and abs(cents[i][0] - 24) < 14 and abs(cents[i][1] - 15) < 9:
            best, best_area = i, area
    if best is None or best_area < 12:
        return None
    blob = labels == best
    cols = blob.sum(axis=0)
    width = int((cols > 0).sum())
    thick = float(np.sort(cols)[-max(3, width // 4):].mean())   # bề dày ở chỗ dày nhất
    return thick / 30.0 / 0.5                           # 1.0 = khối tối dày bằng nửa ô (lòng đen tròn rõ)


def closed_eye_faces(bgr, faces: list[dict] | None = None) -> tuple[list[tuple], int]:
    """(khung các khuôn mặt có vẻ nhắm mắt, số khuôn mặt đo được mắt). Chỉ xét mặt đủ lớn, nhìn gần thẳng.

    Khung là (x, y, w, h) tính theo tỷ lệ 0..1 của ảnh.
    """
    if not available():
        return [], 0
    if faces is None:
        faces = find_faces(bgr)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    closed, measured = [], 0
    ih, iw = bgr.shape[:2]
    for f in faces:
        (rx, ry), (lx, ly) = f["eyes"]
        dist = ((rx - lx) ** 2 + (ry - ly) ** 2) ** 0.5
        if dist < EYE_MIN_DIST or abs(ry - ly) > dist * 0.35:
            continue
        nose_t = (f["nose"][0] - rx) / max(1.0, lx - rx)        # mũi nằm giữa hai mắt: mặt nhìn thẳng
        if not 0.25 <= nose_t <= 0.75 or dist < f["box"][2] * 0.30:
            continue
        a, b = eye_openness(gray, (rx, ry), dist), eye_openness(gray, (lx, ly), dist)
        if a is None or b is None:
            continue
        measured += 1
        f["open"] = (a, b)
        if max(a, b) < EYE_CLOSED:
            x, y, w, h = f["box"]
            closed.append((x / iw, y / ih, w / iw, h / ih))
    return closed, measured


def read_half(path: str):
    """Đọc ảnh ở nửa kích thước (đủ để soi mắt, nhanh gấp mấy lần đọc đủ cỡ); None nếu không đọc được."""
    try:
        data = np.fromfile(path, np.uint8)             # fromfile: đường dẫn có dấu tiếng Việt vẫn đọc được
    except OSError:
        return None
    return cv2.imdecode(data, cv2.IMREAD_REDUCED_COLOR_2) if data.size else None


# ------------------------------------------------------------------ làm đẹp: khử nhiễu, sáng chủ thể, da mịn
_faces_cache: dict = {}


def faces_of(img: QImage, bgr) -> list[dict]:
    """Khuôn mặt của một QImage, nhớ lại theo ảnh để lúc kéo thanh trượt không phải dò lại."""
    key = (img.cacheKey(), img.width(), img.height())
    found = _faces_cache.get(key)
    if found is None:
        found = find_faces(bgr)
        if len(_faces_cache) > 24:
            _faces_cache.clear()
        _faces_cache[key] = found
    return found


def denoise(bgr, amount: int):
    """Khử nhiễu: xoá nhiễu màu (làm mượt hai kênh màu) và dịu hạt nhiễu sáng mà vẫn giữ đường nét."""
    a = max(0, min(100, amount)) / 100.0
    big = max(bgr.shape[:2]) >= 2400
    ycc = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    y, cr, cb = cv2.split(ycc)
    sigma = (1.0 + 3.0 * a) * (1.0 if big else 0.4)
    cr = cv2.GaussianBlur(cr, (0, 0), sigma)
    cb = cv2.GaussianBlur(cb, (0, 0), sigma)
    soft = cv2.bilateralFilter(y, 5 if big else 3, 6 + 22 * a, 3)
    y = cv2.addWeighted(soft, min(1.0, 0.4 + a), y, max(0.0, 0.6 - a), 0)
    return cv2.cvtColor(cv2.merge((y, cr, cb)), cv2.COLOR_YCrCb2BGR)


def _subject_mask(shape, faces: list[dict], scale: int = 8):
    """Mặt nạ mềm (0..1, cỡ thu nhỏ) phủ khuôn mặt và thân người bên dưới."""
    h, w = shape[0] // scale + 1, shape[1] // scale + 1
    mask = np.zeros((h, w), np.float32)
    for f in faces:
        x, y, fw, fh = (v / scale for v in f["box"])
        centre = (round(x + fw / 2), round(y + fh * 1.6))
        cv2.ellipse(mask, centre, (max(2, round(fw * 1.7)), max(2, round(fh * 2.6))), 0, 0, 360, 1.0, -1)
    k = max(3, round(max(h, w) / 14) | 1)
    return cv2.GaussianBlur(mask, (k, k), 0)


def light_subject(bgr, amount: int, faces: list[dict]):
    """Làm sáng riêng chủ thể (người): nâng vùng giữa của dải sáng quanh khuôn mặt và thân, vùng đã sáng
    gần như giữ nguyên nên không cháy. Không có khuôn mặt thì trả lại ảnh cũ."""
    if not faces or amount <= 0:
        return bgr
    k = max(0, min(100, amount)) / 100.0 * 1.3
    small = _subject_mask(bgr.shape, faces)
    out = np.empty_like(bgr)
    h, w = bgr.shape[:2]
    lift_table = np.array([v * (255.0 - v) / 255.0 for v in range(256)], np.float32)
    for top in range(0, h, 512):                       # làm từng dải để không tốn bộ nhớ với ảnh 20 MP
        part = bgr[top:top + 512]
        rows = small[top // 8:top // 8 + 65]            # chỉ phóng phần mặt nạ của dải này
        m = cv2.resize(rows, (small.shape[1] * 8, rows.shape[0] * 8),
                       interpolation=cv2.INTER_LINEAR)[:part.shape[0], :w]
        lift = lift_table[part]                         # mức nâng theo từng điểm: lớn nhất ở vùng giữa
        lift *= (m * k)[..., None]
        out[top:top + 512] = cv2.add(part, lift, dtype=cv2.CV_8U)
    return out


def smooth_skin(bgr, amount: int, faces: list[dict]):
    """Da mịn: chỉ làm trong khung từng khuôn mặt, chỉ trên điểm có màu da; mắt, môi, tóc, nền giữ nguyên nét.
    Giữ lại một phần vân da để không bị "bệt". Không có khuôn mặt thì trả lại ảnh cũ."""
    if not faces or amount <= 0:
        return bgr
    a = max(0, min(100, amount)) / 100.0 * 0.8
    out = bgr.copy()
    ih, iw = bgr.shape[:2]
    for f in faces:
        x, y, fw, fh = f["box"]
        if fw < 24:
            continue
        x0, y0 = max(0, round(x - fw * 0.15)), max(0, round(y - fh * 0.15))
        x1, y1 = min(iw, round(x + fw * 1.15)), min(ih, round(y + fh * 1.25))
        roi = out[y0:y1, x0:x1]
        if roi.size == 0:
            continue
        ycc = cv2.cvtColor(roi, cv2.COLOR_BGR2YCrCb)
        skin = cv2.inRange(ycc, (40, 133, 77), (250, 178, 132)).astype(np.float32) / 255.0
        oval = np.zeros(skin.shape, np.float32)
        cv2.ellipse(oval, (roi.shape[1] // 2, roi.shape[0] // 2), (roi.shape[1] // 2, roi.shape[0] // 2),
                    0, 0, 360, 1.0, -1)
        k = max(3, round(fw / 12) | 1)
        mask = cv2.GaussianBlur(skin * oval, (k, k), 0) * a
        d = max(5, min(15, round(fw / 22) | 1))
        soft = cv2.bilateralFilter(roi, d, 38, d * 1.5)
        mixed = roi.astype(np.float32) * (1.0 - mask[..., None]) + soft.astype(np.float32) * mask[..., None]
        out[y0:y1, x0:x1] = np.clip(mixed + 0.5, 0, 255).astype(np.uint8)
    return out


def sky_mask(bgr):
    """Mặt nạ bầu trời 0..1 (float32, cỡ ảnh): vùng sáng, ít màu hoặc xanh lam, mịn, nối với mép trên ảnh."""
    h, w = bgr.shape[:2]
    k = 640.0 / max(h, w)
    small = cv2.resize(bgr, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hh, ss, vv = hsv[..., 0].astype(np.int32), hsv[..., 1].astype(np.int32), hsv[..., 2].astype(np.int32)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    edge = cv2.GaussianBlur(cv2.absdiff(gray, cv2.GaussianBlur(gray, (0, 0), 2)), (0, 0), 2)
    pale = (vv > 175) & (ss < 55)                                   # trời trắng, mây
    blue = (vv > 110) & (hh > 88) & (hh < 132) & (ss < 200)         # trời đã xanh sẵn
    cand = ((pale | blue) & (edge < 7)).astype(np.uint8)
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    top = set(np.unique(lab[: max(2, small.shape[0] // 50)])) - {0}
    keep = np.zeros_like(cand)
    for i in top:
        if stats[i, cv2.CC_STAT_AREA] >= cand.size * 0.004:
            keep[lab == i] = 1
    if keep.mean() < 0.01:
        return None
    # lấy thêm các khe trời nhỏ giữa tán lá, nằm sát vùng trời đã nhận
    near = cv2.dilate(keep, np.ones((45, 45), np.uint8))
    keep = np.maximum(keep, (cand & near & (pale.astype(np.uint8) | blue.astype(np.uint8))))
    rows = np.where(keep.any(axis=1))[0]
    blue_part = float(((keep > 0) & blue & (ss > 40)).sum()) / max(1, int(keep.sum()))   # phần trời đã xanh sẵn
    # nới mặt nạ ra sát mép cây, mái nhà (bước nhuộm tự loại điểm tối hoặc có màu) để không còn viền trắng
    keep = cv2.dilate(keep, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
    soft = cv2.GaussianBlur(keep.astype(np.float32), (0, 0), 2.0)
    return soft, int(rows.max()) / small.shape[0], blue_part

def blue_sky(bgr, amount):
    """Làm bầu trời xanh hơn.

    Trời trắng xóa: nhuộm xanh, đậm ở trên, nhạt dần về chân trời. Trời đã xanh sẵn: làm đậm theo công thức
    quen dùng khi chỉnh ảnh bầu trời (giảm vùng sáng, tăng bão hòa, bớt ấm), mây vẫn trắng.
    """
    res = sky_mask(bgr)
    if res is None or amount <= 0:
        return bgr
    soft, bottom, blue_part = res
    rich = blue_part > 0.4
    h, w = bgr.shape[:2]
    out = bgr.copy()
    a = min(100, amount) / 100.0
    top_c = np.array([226, 166, 104], np.float32)       # BGR xanh đậm phía trên
    low_c = np.array([242, 218, 186], np.float32)      # BGR xanh nhạt gần chân trời
    step = 512
    for y0 in range(0, h, step):
        y1 = min(h, y0 + step)
        part = out[y0:y1].astype(np.float32)
        ys0, ys1 = y0 * soft.shape[0] / h, y1 * soft.shape[0] / h
        i0, i1 = max(0, int(ys0) - 1), min(soft.shape[0], int(ys1) + 2)
        strip = cv2.resize(soft[i0:i1], (w, round((i1 - i0) * h / soft.shape[0])), interpolation=cv2.INTER_LINEAR)
        off = y0 - round(i0 * h / soft.shape[0])
        m = strip[off:off + (y1 - y0)]
        if m.shape[0] < y1 - y0:
            m = np.pad(m, ((0, y1 - y0 - m.shape[0]), (0, 0)), mode="edge")
        if m.max() < 0.02:
            continue
        # chỉ những điểm thật sự sáng và ít màu mới bị nhuộm: lá cây, dây điện, mái nhà đứng ngoài
        mx = part.max(axis=2); mn = part.min(axis=2)
        bright = np.clip((mx - 150) / 50.0, 0, 1) * np.clip(1 - (mx - mn - 40) / 50.0, 0, 1)
        bluish = np.clip((part[..., 0] - part[..., 2] - 8) / 30.0, 0, 1) * np.clip((mx - 100) / 40.0, 0, 1)
        if rich:
            mm = (m * bluish * a)[..., None]
            gray = part.mean(axis=2, keepdims=True)
            deep = (gray + (part - gray) * 1.45) * 0.90          # bão hòa tăng, vùng sáng giảm
            deep[..., 0] *= 1.03                                 # bớt ấm: thêm chút lam, bớt chút đỏ
            deep[..., 2] *= 0.96
            out[y0:y1] = np.clip(part * (1 - mm) + deep * mm, 0, 255).astype(np.uint8)
            continue
        m = m * np.maximum(bright, bluish) * a
        t = (np.arange(y0, y1, dtype=np.float32) / max(1.0, bottom * h)).clip(0, 1)[:, None, None] ** 0.8
        col = top_c * (1 - t) + low_c * t
        lum = (mx / 255.0)[..., None]
        tinted = col * (0.80 + 0.20 * lum) + (lum - 0.92).clip(0, 1) * 255 * 0.9     # mây rất sáng vẫn trắng
        out[y0:y1] = np.clip(part * (1 - m[..., None]) + tinted * m[..., None], 0, 255).astype(np.uint8)
    return out


def beautify(img: QImage, denoise_amount: int = 0, subject: int = 0, skin: int = 0, sky: int = 0) -> QImage:
    """Áp khử nhiễu, sáng chủ thể, da mịn, trời xanh cho một QImage RGB32. Không có OpenCV thì trả lại ảnh cũ."""
    if not available() or not (denoise_amount or subject or skin or sky):
        return img
    bgr = to_bgr(img)
    faces = faces_of(img, bgr) if (subject or skin) else []
    if denoise_amount:
        bgr = denoise(bgr, denoise_amount)
    if subject:
        bgr = light_subject(bgr, subject, faces)
    if skin:
        bgr = smooth_skin(bgr, skin, faces)
    if sky:
        bgr = blue_sky(bgr, sky)
    return from_bgr(bgr)
