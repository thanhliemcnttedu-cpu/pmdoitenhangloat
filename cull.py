"""Phân tích để lọc ảnh lỗi: ảnh mờ, nhòe; loạt ảnh chụp liên tiếp giống nhau; ảnh quá tối, cháy sáng.

Máy chỉ gợi ý, người dùng quyết định xóa.
Người nhắm mắt: tìm khuôn mặt bằng OpenCV (vision.py) rồi phỏng đoán theo hình dạng mắt; chỉ đoán được với
khuôn mặt đủ lớn, nhìn gần thẳng. Không có OpenCV thì bỏ qua phần này.
"""

from __future__ import annotations

from operator import mul, sub

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from adjust import classify, photo_stats

READ_SIZE = 1024         # cạnh dài khi đọc ảnh để phân tích
SIMILAR = 17.0           # chênh lệch chữ ký tối đa để coi là cùng một loạt ảnh
BLUR_FOLDER = 0.62       # mờ: độ nét dưới tỷ lệ này so với mức giữa của cả thư mục
BLUR_BURST = 0.72        # mờ hơn trong loạt: dưới tỷ lệ này so với tấm nét nhất cùng loạt

BLURRY = "Có thể bị mờ hoặc nhòe"
SOFTER = "Mờ hơn tấm nét nhất cùng loạt"
TOO_BRIGHT = "Cháy sáng nặng"
TOO_DARK = "Quá tối"
EYES = "Có thể có người nhắm mắt"


def read_small(path: str, size: int = READ_SIZE) -> QImage:
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    real = reader.size()
    if real.isValid() and max(real.width(), real.height()) > size:
        reader.setScaledSize(real.scaled(QSize(size, size), Qt.AspectRatioMode.KeepAspectRatio))
    return reader.read()


def _gray(img: QImage) -> tuple[bytes, int, int, int]:
    g = img.convertToFormat(QImage.Format.Format_Grayscale8)
    stride = g.bytesPerLine()
    return bytes(g.constBits())[:stride * g.height()], g.width(), g.height(), stride


def blur_score(img: QImage) -> float:
    """Độ nét của vùng nét nhất trong ảnh (càng lớn càng nét).

    Chia ảnh thành 6 × 6 ô, mỗi ô lấy chênh lệch (bình phương trung bình) giữa hai điểm kề nhau chia cho
    độ tương phản của ô, rồi lấy trung bình các ô nét nhất: ảnh xóa phông có chủ thể nét vẫn được tính là nét.
    """
    data, w, h, stride = _gray(img)
    bw, bh = w // 6, h // 6
    if bw < 8 or bh < 8:
        return 0.0
    scores = []
    for by in range(6):
        for bx in range(6):
            diff = total = count = 0
            lo, hi = 255, 0
            for y in range(by * bh, (by + 1) * bh, 2):
                a = y * stride + bx * bw
                row = data[a:a + bw]
                below = data[a + stride:a + stride + bw] if y + 1 < h else row
                for d in (list(map(sub, row[1:], row[:-1])), list(map(sub, below, row))):
                    diff += sum(map(mul, d, d))      # bình phương: cạnh bị nhòe ra thì điểm tụt hẳn
                count += 2 * bw - 1
                lo, hi = min(lo, min(row)), max(hi, max(row))
            if hi - lo >= 40:                     # ô phẳng (trời, tường) không nói được gì về độ nét
                scores.append((diff / count) ** 0.5 / (hi - lo))
    if not scores:
        return 0.0
    top = sorted(scores, reverse=True)[:6]
    return sum(top) / len(top) * 100


def signature(img: QImage) -> bytes:
    """Chữ ký hình dạng và màu: ảnh thu còn 12 × 12 điểm, mỗi điểm 3 kênh, đã bỏ chênh lệch sáng."""
    small = img.scaled(12, 12, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB32)
    data = bytes(small.constBits())[:12 * 12 * 4]
    values = [data[i] for i in range(len(data)) if i % 4 != 3]
    mean = sum(values) / len(values)
    return bytes(max(0, min(255, round(v - mean + 128))) for v in values)


def distance(a: bytes, b: bytes) -> float:
    return sum(map(abs, map(sub, a, b))) / max(1, len(a))


def analyse_file(path: str) -> dict | None:
    """Số đo của một ảnh (kèm soi mắt), hoặc None nếu không đọc được."""
    img = read_small(path)
    return None if img.isNull() else {**analyse_image(img), **eye_check(path)}


def eye_check(path: str) -> dict:
    """{"closed": [khung mặt nghi nhắm mắt, tỷ lệ 0..1], "faces": số mặt đo được mắt}; {} nếu không soi được."""
    import vision
    if not vision.available():
        return {}
    bgr = vision.read_half(path)
    if bgr is None:
        return {}
    closed, measured = vision.closed_eye_faces(bgr)
    return {"closed": closed, "faces": measured}


def analyse_image(img: QImage) -> dict:
    """Số đo của ảnh đã đọc bằng read_small."""
    stats = photo_stats(img)
    return {"sharp": blur_score(img), "sig": signature(img), "group": classify(stats), **stats}


def bursts(files: list[str], info: dict[str, dict]) -> list[list[str]]:
    """Gom các ảnh đứng liền nhau (theo tên) và giống nhau thành loạt, chỉ giữ loạt từ 2 ảnh."""
    out: list[list[str]] = []
    run: list[str] = []
    for f in files:
        if f in info and run and distance(info[run[-1]]["sig"], info[f]["sig"]) <= SIMILAR \
                and distance(info[run[0]]["sig"], info[f]["sig"]) <= SIMILAR * 1.4:
            run.append(f)
            continue
        if len(run) > 1:
            out.append(run)
        run = [f] if f in info else []
    if len(run) > 1:
        out.append(run)
    return out


def suggest(files: list[str], info: dict[str, dict]) -> tuple[dict[str, list[str]], list[list[str]], set[str]]:
    """Trả về (ảnh nên xem để xóa -> lý do, các loạt ảnh liên tiếp, tấm nên giữ của mỗi loạt)."""
    scores = sorted(v["sharp"] for v in info.values() if v["sharp"] > 0)
    middle = scores[len(scores) // 2] if scores else 0.0
    groups = bursts(files, info)
    reasons: dict[str, list[str]] = {}
    keep: set[str] = set()

    def add(path: str, why: str):
        reasons.setdefault(path, []).append(why)

    for f in files:
        v = info.get(f)
        if v is None:
            continue
        if v["sharp"] < middle * BLUR_FOLDER:
            add(f, BLURRY)
        if v["clip"] > 0.25 or v["mean"] > 215:
            add(f, TOO_BRIGHT)
        elif v["mean"] < 40:
            add(f, TOO_DARK)
        if v.get("closed"):
            add(f, f"{EYES} ({len(v['closed'])} khuôn mặt được khoanh cam)")
    for run in groups:
        # tấm nên giữ: nét nhất, trừ điểm nếu cháy sáng hoặc có người nhắm mắt
        best = max(run, key=lambda f: info[f]["sharp"] * (1.0 - min(0.5, info[f]["clip"] * 2))
                   * (0.6 if info[f].get("closed") else 1.0))
        keep.add(best)
        for f in run:
            if f != best and info[f]["sharp"] < info[best]["sharp"] * BLUR_BURST:
                if BLURRY not in reasons.get(f, []):
                    add(f, SOFTER)
    return reasons, groups, keep
