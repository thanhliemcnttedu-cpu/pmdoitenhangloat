"""Kiểm thử chức năng cắt ảnh về cùng tỷ lệ."""

import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import crop  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FrameTests(unittest.TestCase):
    def test_ratio_is_exact_for_all_presets_and_shapes(self):
        for w, h in [(4000, 3000), (3000, 4000), (2000, 2000), (1234, 987)]:
            for key in ["sq", "p34", "l43", "p916", "l169", "l1610"]:
                rw, rh = crop.ratio_of(key)
                fw, fh = crop.frame_size(w, h, rw, rh)
                self.assertLessEqual(fw, w)
                self.assertLessEqual(fh, h)
                self.assertLess(abs(fw / fh - rw / rh), 0.01, f"{w}x{h} {key}")

    def test_flip_swaps_orientation(self):
        self.assertEqual(crop.ratio_of("l169", flip=True), (9.0, 16.0))
        self.assertEqual(crop.ratio_of("p34", flip=False), (3.0, 4.0))

    def test_custom_ratio(self):
        self.assertEqual(crop.ratio_of("custom", 5, 4), (5.0, 4.0))

    def test_square_from_landscape_takes_full_height(self):
        self.assertEqual(crop.frame_size(4000, 3000, 1, 1), (3000, 3000))

    def test_portrait_frame_from_landscape_image(self):
        self.assertEqual(crop.frame_size(4000, 3000, 3, 4), (2250, 3000))

    def test_zoom_shrinks_frame(self):
        full = crop.frame_size(4000, 3000, 16, 9, 1.0)
        zoomed = crop.frame_size(4000, 3000, 16, 9, 2.0)
        self.assertAlmostEqual(zoomed[0], full[0] / 2, delta=1)
        self.assertAlmostEqual(zoomed[1], full[1] / 2, delta=1)

    def test_zoom_is_clamped(self):
        self.assertEqual(crop.frame_size(400, 300, 4, 3, 0.1), crop.frame_size(400, 300, 4, 3, 1.0))

    def test_default_center(self):
        r = crop.crop_rect(4000, 3000, 16, 9, 1.0)
        self.assertEqual(r.x(), 0)
        self.assertEqual(r.y(), (3000 - 2250) // 2)
        self.assertEqual(r.width(), 4000)

    def test_frame_clamped_inside_image(self):
        r = crop.crop_rect(4000, 3000, 16, 9, 2.0, 0.99, 0.99)
        self.assertLessEqual(r.right() + 1, 4000)
        self.assertLessEqual(r.bottom() + 1, 3000)
        r2 = crop.crop_rect(4000, 3000, 16, 9, 2.0, -5, -5)
        self.assertEqual((r2.x(), r2.y()), (0, 0))

    def test_center_roundtrip(self):
        r = crop.crop_rect(4000, 3000, 1, 1, 2.0, 0.5, 0.6)  # zoom 2 để khung còn chỗ dịch
        cx, cy = crop.center_of(r, 4000, 3000)
        self.assertAlmostEqual(cx, 0.5, delta=0.01)
        self.assertAlmostEqual(cy, 0.6, delta=0.01)


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _img(self, w, h, name):
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(QColor(20, 90, 200))
        path = os.path.join(self.tmp, name)
        img.save(path, quality=100)
        return path

    def test_crop_keeps_native_pixels_by_default(self):
        img = QImage(4000, 3000, QImage.Format.Format_RGB32)
        img.fill(QColor(0, 0, 0))
        out = crop.crop_image(img, 16, 9)
        self.assertEqual((out.width(), out.height()), (4000, 2250))

    def test_out_width_resizes_keeping_ratio(self):
        img = QImage(4000, 3000, QImage.Format.Format_RGB32)
        img.fill(QColor(0, 0, 0))
        out = crop.crop_image(img, 16, 9, out_width=1600)
        self.assertEqual(out.width(), 1600)
        self.assertEqual(out.height(), 900)

    def test_batch_mixed_shapes_all_same_ratio(self):
        files = [self._img(4000, 3000, "ngang.jpg"), self._img(3000, 4000, "doc.jpg"),
                 self._img(2000, 2000, "vuong.jpg")]
        ratios = []
        for i, f in enumerate(files):
            dest = os.path.join(self.tmp, "out", f"c{i}.jpg")
            ok, msg = crop.export_one(f, dest, 3, 4, 1.0, 0.5, 0.5)
            self.assertTrue(ok, msg)
            from stamp import load_image
            out = load_image(dest)
            ratios.append(round(out.width() / out.height(), 2))
        self.assertEqual(set(ratios), {0.75})

    def test_export_png_dimensions(self):
        src = self._img(1200, 800, "a.jpg")
        dest = os.path.join(self.tmp, "o", "a.png")
        ok, _ = crop.export_one(src, dest, 1, 1, 1.0, 0.5, 0.5, out_width=500)
        self.assertTrue(ok)
        from stamp import load_image
        self.assertEqual(load_image(dest).size().toTuple(), (500, 500))

    def test_unreadable_file_reports_error(self):
        bad = os.path.join(self.tmp, "bad.jpg")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("không phải ảnh")
        ok, msg = crop.export_one(bad, os.path.join(self.tmp, "x.jpg"), 1, 1, 1.0, 0.5, 0.5)
        self.assertFalse(ok)
        self.assertTrue(msg)


if __name__ == "__main__":
    unittest.main()


class FitTests(unittest.TestCase):
    """Chế độ 'Vừa trọn ảnh': giữ toàn bộ nội dung, thêm nền đến đúng tỷ lệ."""

    def test_fit_keeps_whole_image_and_ratio(self):
        from PySide6.QtGui import QColor, QImage
        img = QImage(800, 1200, QImage.Format.Format_RGB32)
        img.fill(QColor(10, 20, 30))
        out = crop.fit_image(img, 3, 4, "#FFFFFF")
        # Ảnh 2:3 hẹp hơn 3:4 nên thêm nền hai bên: canvas 900 × 1200
        self.assertEqual((out.width(), out.height()), (900, 1200))
        self.assertLess(abs(out.width() / out.height() - 0.75), 0.01)
        # Ảnh gốc nằm trọn giữa canvas: mép trái và mép phải vẫn là nội dung ảnh
        left = (out.width() - 800) // 2
        self.assertEqual(out.pixelColor(left, 600).name(), "#0a141e")
        self.assertEqual(out.pixelColor(left + 799, 600).name(), "#0a141e")
        self.assertEqual(out.pixelColor(0, 600).name(), "#ffffff")

    def test_fit_pads_sides_for_tall_image(self):
        from PySide6.QtGui import QColor, QImage
        img = QImage(600, 800, QImage.Format.Format_RGB32)
        img.fill(QColor(200, 0, 0))
        out = crop.fit_image(img, 16, 9, "#000000")
        self.assertEqual(out.height(), 800)
        self.assertLess(abs(out.width() / out.height() - 16 / 9), 0.01)
        self.assertEqual(out.pixelColor(0, 400).name(), "#000000")       # nền bên trái
        self.assertEqual(out.pixelColor(out.width() // 2, 400).name(), "#c80000")  # ảnh gốc ở giữa

    def test_export_fit_mode(self):
        import tempfile
        from PySide6.QtGui import QColor, QImage
        from stamp import load_image
        tmp = tempfile.mkdtemp()
        try:
            src = os.path.join(tmp, "p.jpg")
            img = QImage(800, 1200, QImage.Format.Format_RGB32)
            img.fill(QColor(250, 246, 236))
            img.save(src, quality=95)
            dest = os.path.join(tmp, "out", "p.jpg")
            ok, _ = crop.export_one(src, dest, 3, 4, 1.0, 0.5, 0.5, mode="fit", fill="#FFFFFF")
            self.assertTrue(ok)
            out = load_image(dest)
            self.assertLess(abs(out.width() / out.height() - 0.75), 0.01)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
