"""Kiểm thử chế độ làm đều cả bộ ảnh (Cách C) và phân nhóm sáng tối."""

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

_app = QGuiApplication.instance() or QGuiApplication([])


def scene(level: int, seed: int = 5) -> QImage:
    rnd = random.Random(seed)
    img = QImage(480, 320, QImage.Format.Format_RGB32)
    img.fill(QColor(level, level, level))
    qp = QPainter(img)
    for _ in range(300):
        d = [max(0, min(255, level + rnd.randrange(-55, 56))) for _ in range(3)]
        qp.fillRect(QRect(rnd.randrange(480), rnd.randrange(320), 30, 24), QColor(*d))
    qp.end()
    return img


class MatchTests(unittest.TestCase):
    def test_groups(self):
        for level, group in ((55, "dark"), (205, "bright")):
            self.assertEqual(adjust.classify(adjust.photo_stats(scene(level))), group)

    def test_dark_and_bright_end_up_alike(self):
        means = []
        for level in (60, 100, 140, 200):
            img = scene(level)
            p, _ = adjust.match_params(img)
            means.append(adjust.photo_stats(adjust.apply_adjust(img, p))["mean"])
        # ảnh tối và ảnh vừa về đúng mức chung; ảnh vốn rất sáng được giữ trong hơn một chút
        self.assertTrue(all(abs(m - adjust.TARGET_MEAN) < 8 for m in means[:3]), means)
        self.assertTrue(0 <= means[3] - adjust.TARGET_MEAN < 20, means)

    def test_no_new_blown_highlights_when_brightening(self):
        img = scene(60)
        out = adjust.apply_adjust(img, adjust.match_params(img)[0])
        self.assertLess(adjust.photo_stats(out)["clip"], 0.02)

    def test_darkening_keeps_shadows(self):
        hard = adjust.build_lut(gamma=0.5)
        soft = adjust.build_lut(gamma=0.5, keep_shadows=True)
        self.assertLess(hard[40], 12)                       # gamma thường dìm vùng tối
        self.assertGreater(soft[40], 28)                    # đường cong mới gần như giữ nguyên
        self.assertLess(soft[190], 160)                     # vùng sáng vẫn được hạ
        self.assertEqual((soft[0], soft[255]), (0, 255))
        self.assertEqual(list(soft), sorted(soft))          # không đảo thứ tự sáng tối

    def test_export_reports_steps_and_quality(self):
        with tempfile.TemporaryDirectory() as d:
            src, dest = os.path.join(d, "a.jpg"), os.path.join(d, "ra", "a.jpg")
            scene(60).save(src, "JPG", 95)
            steps, report = [], {}
            ok, _ = adjust.export_adjusted(src, dest, None, match=adjust.TARGET_MEAN,
                                           on_step=steps.append, report=report, size="orig")
            self.assertTrue(ok)
            self.assertEqual(steps, [0, 1, 2, 3, 4])
            self.assertEqual((report["width"], report["height"]), (480, 320))
            self.assertGreater(report["after"], report["before"] + 40)
            self.assertEqual(report["verdict"], "Đạt")
            self.assertIn("kéo sáng", report["ops"])
            self.assertEqual(report["bytes"], os.path.getsize(dest))

    def test_levels_and_smooth_survive_save(self):
        p = adjust.AdjustParams(low=20, high=230, smooth=15)
        self.assertFalse(p.is_identity())
        self.assertEqual(adjust.params_from_dict(adjust.params_to_dict(p)), p)


if __name__ == "__main__":
    unittest.main()
