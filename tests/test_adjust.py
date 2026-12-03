"""Kiểm thử chỉnh sáng, tương phản, gamma và tự cân chỉnh."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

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


if __name__ == "__main__":
    unittest.main()
