"""Test phần dùng OpenCV: đo độ mở mắt, khử nhiễu, sáng chủ thể, da mịn, ảnh ra không kém nét hơn gốc."""

import os
import random
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402

import adjust  # noqa: E402
import cull  # noqa: E402
import vision  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])


def busy_photo(w: int = 1600, h: int = 1300) -> QImage:
    rnd = random.Random(3)
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(120, 110, 100))
    qp = QPainter(img)
    for _ in range(2500):
        c = QColor(rnd.randrange(40, 220), rnd.randrange(40, 220), rnd.randrange(40, 220))
        qp.fillRect(QRect(rnd.randrange(w), rnd.randrange(h), rnd.randrange(4, 40), rnd.randrange(4, 40)), c)
    qp.end()
    return img


@unittest.skipUnless(vision.available(), "Máy không có OpenCV hoặc thiếu mô hình khuôn mặt")
class VisionTests(unittest.TestCase):
    def _eye(self, closed: bool):
        """Vẽ một con mắt giả ở giữa ảnh xám: mở = lòng đen tròn, nhắm = vệt mi mảnh."""
        np, cv2 = vision.np, vision.cv2
        gray = np.full((200, 300), 185, np.uint8)
        if closed:
            cv2.ellipse(gray, (150, 100), (22, 3), 0, 0, 360, 40, -1)
        else:
            cv2.ellipse(gray, (150, 100), (24, 11), 0, 0, 360, 235, -1)
            cv2.circle(gray, (150, 100), 10, 30, -1)
            cv2.ellipse(gray, (150, 100), (24, 11), 0, 180, 360, 60, 2)
        return vision.eye_openness(gray, (150.0, 100.0), 100.0)

    def test_open_eye_scores_higher_than_closed(self):
        opened, closed = self._eye(False), self._eye(True)
        self.assertIsNotNone(opened)
        self.assertIsNotNone(closed)
        self.assertLess(closed, vision.EYE_CLOSED)
        self.assertGreaterEqual(opened, vision.EYE_OPEN)

    def test_flat_patch_is_not_judged(self):
        gray = vision.np.full((200, 300), 150, vision.np.uint8)
        self.assertIsNone(vision.eye_openness(gray, (150.0, 100.0), 100.0))

    def test_no_face_no_suggestion(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ảnh không người.jpg")       # đường dẫn có dấu vẫn đọc được
            busy_photo(800, 600).save(path, quality=92)
            self.assertEqual(cull.eye_check(path), {"closed": [], "faces": 0})
            self.assertEqual(cull.eye_check(os.path.join(tmp, "không có.jpg")), {})

    def test_beautify_keeps_size_and_roundtrip(self):
        img = busy_photo(640, 480)
        back = vision.from_bgr(vision.to_bgr(img))
        self.assertEqual(back.pixel(10, 10), img.pixel(10, 10))
        out = vision.beautify(img, denoise_amount=40, subject=40, skin=50)
        self.assertEqual((out.width(), out.height()), (640, 480))

    def test_subject_light_brightens_only_near_face(self):
        np = vision.np
        bgr = np.full((400, 600, 3), 90, np.uint8)
        face = {"box": (80.0, 60.0, 50.0, 60.0)}
        out = vision.light_subject(bgr, 60, [face])
        self.assertGreater(int(out[100, 105, 0]), 100)             # quanh khuôn mặt sáng lên
        self.assertLess(abs(int(out[380, 580, 0]) - 90), 4)        # góc xa gần như giữ nguyên
        self.assertIs(vision.light_subject(bgr, 60, []), bgr)      # không có mặt: không đổi gì

    def test_params_survive_save_and_describe(self):
        p = adjust.params_from_dict(adjust.params_to_dict(adjust.AdjustParams(denoise=30, skin=45, subject=35)))
        self.assertEqual((p.denoise, p.skin, p.subject), (30, 45, 35))
        self.assertFalse(p.is_identity())
        for word in ("khử nhiễu", "da mịn", "sáng chủ thể"):
            self.assertIn(word, adjust.describe(p))

    def test_export_is_never_softer_than_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = os.path.join(tmp, "a.jpg"), os.path.join(tmp, "out", "a.jpg")
            busy_photo().save(src, quality=95)
            report: dict = {}
            ok, _ = adjust.export_adjusted(src, dest, adjust.AdjustParams(denoise=100), report=report)
            self.assertTrue(ok)
            self.assertGreaterEqual(report["sharp_out"], report["sharp_in"] * 0.98)
            out = QImage(dest)
            self.assertEqual((out.width(), out.height()), (1600, 1300))


if __name__ == "__main__":
    unittest.main()
