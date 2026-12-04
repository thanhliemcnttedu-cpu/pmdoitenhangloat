"""Kiểm thử 1.4.3: ảnh xuất ra tối thiểu 2K, ảnh lớn giữ gốc; có thể chọn 2K, Full HD, 3K, cỡ gốc."""

import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtGui import QColor, QColorSpace, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import adjust  # noqa: E402
import color_page  # noqa: E402
import crop  # noqa: E402
import crop_page  # noqa: E402
import export_size  # noqa: E402
import stamp  # noqa: E402
import stamp_page  # noqa: E402
from tests.test_color_page import FakeSettings, answer_size, pump  # noqa: E402

_app = QApplication.instance() or QApplication([])


def picture(path: str, w: int, h: int) -> str:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(90, 110, 130))
    qp = QPainter(img)
    qp.fillRect(w // 4, h // 4, w // 2, h // 2, QColor(200, 60, 40))
    qp.end()
    img.save(path, quality=95)
    return path


def size_of(path: str) -> tuple[int, int]:
    return stamp.load_image(path).size().toTuple()


class ResizeTests(unittest.TestCase):
    def test_default_never_shrinks_and_lifts_small_pictures_to_2k(self):
        self.assertEqual(export_size.DEFAULT, "auto")
        for size, expected in {(6000, 3376): (6000, 3376), (3376, 6000): (3376, 6000), (2560, 1440): (2560, 1440),
                               (800, 600): (2560, 1920), (900, 1600): (1440, 2560)}.items():
            self.assertEqual(export_size.target_size(*size), expected, size)

    def test_long_edge_follows_the_level_and_ratio_is_kept(self):
        cases = {(6000, 3376, "2k"): (2560, 1440), (3376, 6000, "2k"): (1440, 2560),
                 (4000, 4000, "2k"): (2560, 2560), (6000, 4000, "fhd"): (1920, 1280),
                 (3840, 2160, "fhd"): (1920, 1080), (6000, 3376, "3k"): (3072, 1729),
                 (800, 600, "2k"): (2560, 1920), (6000, 3376, "orig"): (6000, 3376),
                 (10000, 2, "2k"): (2560, 1)}
        for (w, h, key), expected in cases.items():
            self.assertEqual(export_size.target_size(w, h, key), expected, (w, h, key))

    def test_resize_keeps_color_profile_and_colors(self):
        img = QImage(400, 300, QImage.Format.Format_RGB32)
        img.fill(QColor(120, 80, 40))
        img.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.AdobeRgb))
        out = export_size.resize(img, "2k")
        self.assertEqual(out.size().toTuple(), (2560, 1920))
        self.assertEqual(out.colorSpace(), img.colorSpace())
        self.assertEqual(out.pixelColor(1000, 900).getRgb()[:3], (120, 80, 40))

    def test_resize_keeps_transparency(self):
        img = QImage(200, 100, QImage.Format.Format_ARGB32)
        img.fill(QColor(0, 0, 0, 0))
        qp = QPainter(img)
        qp.fillRect(0, 0, 100, 100, QColor(255, 0, 0, 255))
        qp.end()
        out = export_size.resize(img, "fhd")
        self.assertEqual(out.pixelColor(200, 400).getRgb(), (255, 0, 0, 255))
        self.assertEqual(out.pixelColor(1700, 400).alpha(), 0)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = picture(os.path.join(self.tmp.name, "a.jpg"), 4000, 3000)
        self.tall = picture(os.path.join(self.tmp.name, "b.png"), 900, 1600)

    def dest(self, name: str) -> str:
        return os.path.join(self.tmp.name, "ra", name)

    def test_color_export_keeps_large_original_unless_asked(self):
        report = {}
        ok, msg = adjust.export_adjusted(self.src, self.dest("c.jpg"), adjust.AdjustParams(brightness=10),
                                         report=report)
        self.assertTrue(ok, msg)
        self.assertEqual(size_of(self.dest("c.jpg")), (4000, 3000))
        self.assertEqual(msg, "4000×3000 px")
        self.assertEqual((report["width"], report["height"], report["source_width"], report["size"]),
                         (4000, 3000, 4000, "auto"))
        for key, expected in {"2k": (2560, 1920), "fhd": (1920, 1440), "3k": (3072, 2304), "orig": (4000, 3000)}.items():
            adjust.export_adjusted(self.src, self.dest(key + ".jpg"), adjust.AdjustParams(brightness=10), size=key)
            self.assertEqual(size_of(self.dest(key + ".jpg")), expected, key)

    def test_stamp_export_lifts_small_portrait_to_2k(self):
        cfg = stamp.StampConfig(text="Bản quyền")
        ok, msg = stamp.export_one(self.tall, self.dest("s.png"), cfg, None)
        self.assertTrue(ok, msg)
        self.assertEqual(size_of(self.dest("s.png")), (1440, 2560))
        stamp.export_one(self.tall, self.dest("s3.png"), cfg, None, size="3k")
        self.assertEqual(size_of(self.dest("s3.png")), (1728, 3072))

    def test_crop_export_default_and_fixed_width(self):
        ok, msg = crop.export_one(self.src, self.dest("k.jpg"), 16, 9, 1.0, 0.5, 0.5)
        self.assertTrue(ok, msg)
        self.assertEqual(size_of(self.dest("k.jpg")), (4000, 2250))
        crop.export_one(self.tall, self.dest("n.png"), 1, 1, 1.0, 0.5, 0.5)
        self.assertEqual(size_of(self.dest("n.png")), (2560, 2560))
        crop.export_one(self.src, self.dest("f.jpg"), 16, 9, 1.0, 0.5, 0.5, mode="fit", size="fhd")
        self.assertEqual(size_of(self.dest("f.jpg")), (1920, 1080))
        crop.export_one(self.src, self.dest("w.jpg"), 1, 1, 1.0, 0.5, 0.5, out_width=500)
        self.assertEqual(size_of(self.dest("w.jpg")), (500, 500))


class DialogTests(unittest.TestCase):
    def test_auto_is_preselected_every_time(self):
        first = export_size.ExportSizeDialog(None, "t", "m")
        self.assertEqual(first.choice(), "auto")
        self.assertEqual(list(first.buttons), ["auto", "2k", "fhd", "3k", "orig"])
        first.buttons["fhd"].setChecked(True)
        self.assertEqual(first.choice(), "fhd")
        self.assertEqual(export_size.ExportSizeDialog(None, "t", "m").choice(), "auto")

    def test_fixed_width_is_offered_only_when_set(self):
        dialog = export_size.ExportSizeDialog(None, "t", "m", fixed_width=1200)
        self.assertIn(export_size.FIXED_WIDTH, dialog.buttons)
        self.assertEqual(dialog.choice(), "auto")

    def test_cancel_returns_none(self):
        with mock.patch.object(export_size.ExportSizeDialog, "exec", return_value=0):
            self.assertIsNone(export_size.ask_export_size(None, "t", "m"))
        with mock.patch.object(export_size.ExportSizeDialog, "exec", return_value=1):
            self.assertEqual(export_size.ask_export_size(None, "t", "m"), "auto")


class PageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = picture(os.path.join(self.tmp.name, "a.jpg"), 640, 480)
        self.out = os.path.join(self.tmp.name, "ra")

    def prepare(self, page):
        self.addCleanup(page.deleteLater)
        if hasattr(page, "chk_open"):
            page.chk_open.setChecked(False)
        page.set_folder(self.tmp.name, out_dir=self.out)
        page.btn_all.click()
        return page

    def wait(self, page):
        self.assertTrue(pump(lambda: page.worker is not None and page.worker.isFinished()))
        pump(lambda: page.btn_run.isEnabled())

    def test_crop_page(self):
        page = self.prepare(crop_page.CropPage(lambda: self.tmp.name, settings=FakeSettings()))
        page.ratio_combo.setCurrentIndex(page.ratio_combo.findData("l169"))
        with mock.patch.object(export_size, "ask_export_size", return_value=None):
            page.run_crop()
        self.assertIsNone(page.worker)
        self.assertFalse(os.path.exists(self.out))
        for choice, width, expected in (("auto", 0, (2560, 1440)), ("2k", 0, (2560, 1440)), ("2k", 400, (2560, 1440)),
                                        (export_size.FIXED_WIDTH, 400, (400, 225)), ("orig", 400, (640, 360))):
            page.out_width.setValue(width)
            page.suffix_edit.setText(f"_{choice}_{width}")
            with mock.patch.object(export_size, "ask_export_size", return_value=choice):
                page.run_crop()
            self.wait(page)
            self.assertEqual(size_of(os.path.join(self.out, f"a_{choice}_{width}.jpg")), expected, (choice, width))

    def test_stamp_page(self):
        page = self.prepare(stamp_page.StampPage(lambda: self.tmp.name, settings=FakeSettings()))
        page.text_edit.setPlainText("ABC")
        with mock.patch.object(export_size, "ask_export_size", return_value="fhd") as ask:
            page.run_stamp()
        ask.assert_called_once()
        self.wait(page)
        self.assertEqual(size_of(os.path.join(self.out, "a.jpg")), (1920, 1440))

    def test_color_page_default_and_cancel(self):
        answer_size(self, None)
        page = color_page.ColorPage(lambda: self.tmp.name, settings=FakeSettings())
        self.addCleanup(page._shutdown)
        page.chk_open.setChecked(False)
        page.set_files([self.src])
        page.adjust_panel.sl_brightness.setValue(20)
        page.btn_export.click()
        self.assertIsNone(page.worker)                       # bấm Hủy: không xuất, không lưu chỉnh sửa
        self.assertNotIn(self.src, page.saved)
        self.ask_size.return_value = export_size.DEFAULT
        page.btn_export.click()
        self.assertTrue(pump(lambda: page._mode == "done"))
        out = os.path.join(self.tmp.name, color_page.OUT_DIR_NAME, "a.jpg")
        self.assertEqual(size_of(out), (2560, 1920))


if __name__ == "__main__":
    unittest.main()
