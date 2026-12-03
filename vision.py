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


def beautify(img: QImage, denoise_amount: int = 0, subject: int = 0, skin: int = 0) -> QImage:
    """Áp khử nhiễu, sáng chủ thể, da mịn cho một QImage RGB32. Không có OpenCV thì trả lại ảnh cũ."""
    if not available() or not (denoise_amount or subject or skin):
        return img
    bgr = to_bgr(img)
    faces = faces_of(img, bgr) if (subject or skin) else []
    if denoise_amount:
        bgr = denoise(bgr, denoise_amount)
    if subject:
        bgr = light_subject(bgr, subject, faces)
    if skin:
        bgr = smooth_skin(bgr, skin, faces)
    return from_bgr(bgr)
