"""Kiểm thử chỉnh sáng, tương phản, gamma và tự cân chỉnh."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor, QImage  # noqa: E402

import adjust  # noqa: E402

_app = QApplication.instance() or QApplication([])


def solid(w, h, rgb, alpha=255):
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(rgb[0], rgb[1], rgb[2], alpha))
    return img


class LutTests(unittest.TestCase):
    def test_identity_lut(self):
        lut = adjust.build_lut()
        self.assertEqual(list(lut), list(range(256)))

    def test_brightness_raises_values(self):
        lut = adjust.build_lut(brightness=40)
        self.assertGreater(lut[100], 100)
        self.assertEqual(lut[255], 255)

    def test_gamma_above_one_brightens_midtones_not_white(self):
        lut = adjust.build_lut(gamma=1.8)
        self.assertGreater(lut[64], 64)
        self.assertEqual(lut[255], 255)
        self.assertEqual(lut[0], 0)

    def test_contrast_increases_spread(self):
        lut = adjust.build_lut(contrast=60)
        self.assertLess(lut[64], 64)
        self.assertGreater(lut[192], 192)


class ApplyTests(unittest.TestCase):
    def test_identity_returns_same_image(self):
        img = solid(20, 10, (30, 60, 90))
        self.assertIs(adjust.apply_adjust(img, adjust.AdjustParams()), img)

    def test_dark_image_gets_brighter(self):
        dark = solid(40, 30, (25, 25, 30))
        out = adjust.apply_adjust(dark, adjust.AdjustParams(brightness=40, gamma=1.6))
        self.assertGreater(out.pixelColor(5, 5).red(), 25)
        self.assertGreater(out.pixelColor(5, 5).lightness(), dark.pixelColor(5, 5).lightness())

    def test_size_and_alpha_preserved(self):
        img = solid(64, 48, (10, 200, 10), alpha=128)
        out = adjust.apply_adjust(img, adjust.AdjustParams(brightness=30))
        self.assertEqual((out.width(), out.height()), (64, 48))
        self.assertEqual(out.pixelColor(3, 3).alpha(), 128)

    def test_auto_brightens_dark_photo(self):
        dark = solid(200, 150, (20, 22, 26))
        p = adjust.auto_params(dark)
        self.assertGreater(p.gamma, 1.0)
        out = adjust.apply_adjust(dark, adjust.AdjustParams(auto=True))
        self.assertGreater(out.pixelColor(10, 10).lightness(), dark.pixelColor(10, 10).lightness() + 30)

    def test_auto_leaves_bright_photo_nearly_unchanged(self):
        bright = solid(200, 150, (200, 205, 210))
        p = adjust.auto_params(bright)
        self.assertLessEqual(p.gamma, 1.0)

    def test_params_roundtrip_and_clamp(self):
        p = adjust.params_from_dict({"brightness": 999, "contrast": -999, "gamma": 9, "auto": 1, "x": 1})
        self.assertEqual((p.brightness, p.contrast, p.gamma, p.auto), (100, -100, 3.0, True))
        self.assertEqual(adjust.params_from_dict(None), adjust.AdjustParams())


class ColorTests(unittest.TestCase):
    def test_warm_temperature_raises_red_lowers_blue(self):
        img = solid(20, 20, (120, 120, 120))
        out = adjust.apply_adjust(img, adjust.AdjustParams(temperature=80))
        c = out.pixelColor(5, 5)
        self.assertGreater(c.red(), 120)
        self.assertLess(c.blue(), 120)

    def test_cool_temperature_lowers_red_raises_blue(self):
        img = solid(20, 20, (120, 120, 120))
        out = adjust.apply_adjust(img, adjust.AdjustParams(temperature=-80))
        c = out.pixelColor(5, 5)
        self.assertLess(c.red(), 120)
        self.assertGreater(c.blue(), 120)

    def test_saturation_minus_100_is_grayscale(self):
        img = solid(20, 20, (200, 60, 30))
        c = adjust.apply_adjust(img, adjust.AdjustParams(saturation=-100)).pixelColor(3, 3)
        self.assertEqual(c.red(), c.green())
        self.assertEqual(c.green(), c.blue())

    def test_saturation_plus_increases_color_spread(self):
        img = solid(20, 20, (200, 120, 110))
        before = 200 - 110
        c = adjust.apply_adjust(img, adjust.AdjustParams(saturation=60)).pixelColor(3, 3)
        self.assertGreater(c.red() - c.blue(), before)

    def test_params_clamp_new_fields(self):
        p = adjust.params_from_dict({"saturation": 500, "temperature": -500})
        self.assertEqual((p.saturation, p.temperature), (100, -100))
        self.assertFalse(adjust.AdjustParams(temperature=5).is_identity())


def checker(w, h, a=(60, 60, 60), b=(180, 180, 180), cell=8):
    """Ảnh bàn cờ: có nhiều cạnh để thử độ nét."""
    img = QImage(w, h, QImage.Format.Format_RGB32)
    for y in range(h):
        for x in range(w):
            c = a if ((x // cell) + (y // cell)) % 2 == 0 else b
            img.setPixelColor(x, y, QColor(*c))
    return img


class FastPathTests(unittest.TestCase):
    def test_sharpen_is_not_identity_and_clamps(self):
        self.assertFalse(adjust.AdjustParams(sharpen=10).is_identity())
        self.assertEqual(adjust.params_from_dict({"sharpen": 999}).sharpen, 100)
        self.assertEqual(adjust.params_from_dict({"sharpen": -5}).sharpen, 0)

    def test_old_saved_edits_without_sharpen_still_load(self):
        p = adjust.params_from_dict({"brightness": 5, "saturation": 10})
        self.assertEqual((p.brightness, p.saturation, p.sharpen), (5, 10, 0))

    def test_sharpen_increases_edge_contrast_and_keeps_flat_areas(self):
        img = checker(64, 64)
        out = adjust.apply_adjust(img, adjust.AdjustParams(sharpen=80))
        self.assertEqual((out.width(), out.height()), (64, 64))
        # sát cạnh: ô tối tối hơn, ô sáng sáng hơn
        self.assertLess(out.pixelColor(7, 3).red(), 60)
        self.assertGreater(out.pixelColor(8, 3).red(), 180)
        flat = solid(64, 64, (90, 120, 150))
        c = adjust.apply_adjust(flat, adjust.AdjustParams(sharpen=80)).pixelColor(30, 30)
        self.assertEqual((c.red(), c.green(), c.blue()), (90, 120, 150))

    def test_saturation_keeps_gray_pixels_gray(self):
        img = solid(20, 20, (128, 128, 128))
        c = adjust.apply_adjust(img, adjust.AdjustParams(saturation=80)).pixelColor(5, 5)
        self.assertEqual((c.red(), c.green(), c.blue()), (128, 128, 128))

    def test_saturation_and_sharpen_together_keep_alpha(self):
        img = solid(48, 48, (200, 90, 60), alpha=77)
        out = adjust.apply_adjust(img, adjust.AdjustParams(saturation=40, sharpen=50, contrast=10))
        c = out.pixelColor(20, 20)
        self.assertEqual(c.alpha(), 77)
        self.assertGreater(c.red() - c.blue(), 200 - 60)

    def test_input_image_is_not_modified(self):
        img = solid(32, 32, (100, 50, 25))
        adjust.apply_adjust(img, adjust.AdjustParams(saturation=50, sharpen=50, brightness=20))
        c = img.pixelColor(4, 4)
        self.assertEqual((c.red(), c.green(), c.blue()), (100, 50, 25))

    def test_auto_enhance_dark_dull_photo(self):
        p, notes = adjust.auto_enhance(solid(300, 200, (30, 34, 40)))
        self.assertGreater(p.gamma, 1.0)
        self.assertTrue(notes)
        self.assertEqual(p.sharpen, 0)       # ảnh nhỏ: không đoán độ nét

    def test_auto_enhance_soft_large_photo_gets_sharpen(self):
        soft = solid(1600, 1300, (120, 120, 120))
        self.assertIsNotNone(adjust.sharpness(soft))
        self.assertGreater(adjust.auto_enhance(soft)[0].sharpen, 0)
        self.assertIsNone(adjust.sharpness(solid(400, 300, (1, 2, 3))))


class ExportTests(unittest.TestCase):
    def test_worker_exports_all_files_in_order_with_progress(self):
        import tempfile
        from workers import ColorWorker
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for i in range(5):
                path = os.path.join(tmp, f"a{i}.jpg")
                solid(120, 80, (40 + i * 10, 50, 60)).save(path, "JPG", 95)
                files.append(path)
            files.append(os.path.join(tmp, "khong_co.jpg"))
            out = os.path.join(tmp, "ra")
            params = {f: {"brightness": 20, "saturation": 30, "sharpen": 20} for f in files}
            worker = ColorWorker(files, params, out, "_x", size="orig")
            seen, items = [], []
            worker.progress.connect(lambda d, t: seen.append((d, t)), Qt.ConnectionType.DirectConnection)
            worker.item_done.connect(lambda p, ok: items.append((os.path.basename(p), ok)),
                                     Qt.ConnectionType.DirectConnection)
            results = []
            worker.completed.connect(results.extend, Qt.ConnectionType.DirectConnection)
            worker.run()
            self.assertEqual([r[0] for r in results], [os.path.basename(f) for f in files])
            self.assertEqual([r[1] for r in results], [True] * 5 + [False])
            self.assertEqual(sorted(seen), [(i, 6) for i in range(1, 7)])
            self.assertEqual(len(items), 6)
            self.assertEqual(sorted(os.listdir(out)), [f"a{i}_x.jpg" for i in range(5)])
            done = QImage(os.path.join(out, "a0_x.jpg"))
            self.assertEqual((done.width(), done.height()), (120, 80))
            self.assertGreater(done.pixelColor(10, 10).red(), 40)

    def test_worker_auto_each_and_cancel(self):
        import tempfile
        from workers import ColorWorker
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "toi.png")
            solid(100, 60, (20, 22, 26)).save(path, "PNG")
            out = os.path.join(tmp, "ra")
            worker = ColorWorker([path], {}, out, "", auto_each=True)
            worker.run()
            self.assertGreater(QImage(os.path.join(out, "toi.png")).pixelColor(5, 5).lightness(), 40)
            stopped = ColorWorker([path], {}, os.path.join(tmp, "ra2"), "", auto_each=True)
            stopped.cancel()
            got = []
            stopped.completed.connect(got.extend, Qt.ConnectionType.DirectConnection)
            stopped.run()
            self.assertEqual(got, [("toi.png", False, "Đã hủy")])
            self.assertFalse(os.path.exists(os.path.join(tmp, "ra2")))


if __name__ == "__main__":
    unittest.main()
