"""Kiểm thử các nâng cấp 1.4.2 của trang Chỉnh màu: mở một hay nhiều ảnh, xuất riêng một ảnh,
chỉnh sáng vùng sáng và chỉnh riêng từng màu."""

import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QDropEvent, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import adjust  # noqa: E402
import color_page  # noqa: E402
import vision  # noqa: E402
import workers  # noqa: E402
from tests.test_color_page import FakeSettings, answer_size, pump  # noqa: E402

_app = QApplication.instance() or QApplication([])

PATCHES = {"red": (200, 40, 40), "yellow": (220, 200, 40), "green": (40, 160, 60), "blue": (40, 80, 200),
           "white": (225, 225, 225), "gray": (100, 100, 100)}


def palette() -> QImage:
    img = QImage(60 * len(PATCHES), 60, QImage.Format.Format_RGB32)
    qp = QPainter(img)
    for i, rgb in enumerate(PATCHES.values()):
        qp.fillRect(i * 60, 0, 60, 60, QColor(*rgb))
    qp.end()
    return img


def patch(img: QImage, name: str) -> QColor:
    return img.pixelColor(list(PATCHES).index(name) * 60 + 30, 30)


def gray(value: int, **params) -> int:
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    img.fill(QColor(value, value, value))
    return adjust.apply_adjust(img, adjust.AdjustParams(**params)).pixelColor(4, 4).red()


class HighlightTests(unittest.TestCase):
    def test_brightens_bright_areas_only(self):
        self.assertEqual(gray(60, highlights=80), 60)
        self.assertGreater(gray(190, highlights=80), 200)

    def test_negative_recovers_bright_areas(self):
        self.assertEqual(gray(60, highlights=-80), 60)
        self.assertLess(gray(250, highlights=-80), 215)

    def test_tone_curve_never_inverts(self):
        for amount in (-100, 100):
            table = adjust.build_lut(highlights=amount)
            self.assertEqual(list(table), sorted(table), amount)


@unittest.skipUnless(vision.has_cv(), "cần OpenCV")
class ColorMixTests(unittest.TestCase):
    def test_each_color_changes_only_itself(self):
        source = palette()
        for key in ("red", "yellow", "green", "blue"):
            out = adjust.apply_adjust(source, adjust.AdjustParams(**{key + "_sat": -100}))
            c = patch(out, key)
            self.assertLessEqual(max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()), 4, key)
            for other in PATCHES:
                if other != key:
                    a, b = patch(source, other), patch(out, other)
                    self.assertLessEqual(abs(a.red() - b.red()) + abs(a.green() - b.green())
                                         + abs(a.blue() - b.blue()), 6, (key, other))

    def test_color_brightness(self):
        out = adjust.apply_adjust(palette(), adjust.AdjustParams(blue_light=-80))
        self.assertLess(patch(out, "blue").blue(), 170)
        self.assertEqual(patch(out, "red").red(), 200)

    def test_white_brightness_and_warmth(self):
        out = adjust.apply_adjust(palette(), adjust.AdjustParams(white_light=60))
        self.assertGreater(patch(out, "white").red(), 245)
        self.assertEqual(patch(out, "gray").red(), 100)
        warm = patch(adjust.apply_adjust(palette(), adjust.AdjustParams(white_warm=80)), "white")
        self.assertGreater(warm.red(), warm.blue() + 20)

    def test_large_image_uses_strips_and_keeps_size(self):
        img = palette().scaled(500, 900)
        out = adjust.apply_adjust(img, adjust.AdjustParams(red_sat=-100))
        self.assertEqual(out.size(), img.size())
        top, bottom = out.pixelColor(10, 5), out.pixelColor(10, 890)
        self.assertEqual(top, bottom)

    def test_params_survive_saving_and_are_clamped(self):
        p = adjust.AdjustParams(highlights=30, red_sat=-40, white_light=15)
        self.assertFalse(p.is_identity())
        self.assertEqual(adjust.params_from_dict(adjust.params_to_dict(p)), p)
        self.assertEqual(adjust.params_from_dict({"blue_sat": 999}).blue_sat, 100)
        self.assertIn("màu đỏ", adjust.describe(p))


class ColorPageFilesTests(unittest.TestCase):
    def setUp(self):
        answer_size(self)
        color_page._CLIP = None
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.files = []
        for i in range(4):
            path = os.path.join(self.tmp.name, f"anh_{i}.jpg")
            img = QImage(160, 100, QImage.Format.Format_RGB32)
            img.fill(QColor(90 + i * 20, 100, 110))
            img.save(path, "JPG", 95)
            self.files.append(path)
        self.toasts = []
        self.settings = FakeSettings()
        self.page = color_page.ColorPage(lambda: self.tmp.name, settings=self.settings)
        self.page.toast.connect(self.toasts.append)
        self.page.chk_open.setChecked(False)
        self.page.resize(1330, 730)
        self.page.show()
        self.addCleanup(self.page._shutdown)
        self.out = os.path.join(self.tmp.name, color_page.OUT_DIR_NAME)

    def test_open_one_picture(self):
        self.page.set_files([self.files[2]])
        self.assertEqual(self.page.file_list.count(), 1)
        self.assertEqual(self.page._checked_files(), [self.files[2]])
        self.assertEqual(self.page._current_path(), self.files[2])
        self.assertEqual(self.page.out_edit.text(), self.out)

    def test_open_several_pictures_skips_other_files_and_duplicates(self):
        note = os.path.join(self.tmp.name, "ghi_chu.txt")
        open(note, "w").close()
        self.page.set_files([self.files[0], self.files[1], note, self.files[0]])
        self.assertEqual(self.page._checked_files(), self.files[:2])

    def test_drop_pictures_on_page(self):
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(p) for p in self.files[1:3]])
        event = QDropEvent(QPointF(QPoint(10, 10)), Qt.DropAction.CopyAction, data,
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.page.dropEvent(event)
        self.assertEqual([os.path.normcase(f) for f in self.page._checked_files()],
                         [os.path.normcase(f) for f in self.files[1:3]])

    def test_export_only_the_picture_being_viewed(self):
        page = self.page
        page.set_folder(self.tmp.name)
        page.file_list.setCurrentRow(1)
        page.file_list.item(3).setCheckState(Qt.CheckState.Checked)     # tích ảnh khác cũng không bị xuất theo
        page.adjust_panel.set_params(adjust.AdjustParams())
        page.adjust_panel.sl_brightness.setValue(40)
        self.assertTrue(page.btn_export.isEnabled())
        page.btn_export.click()
        self.assertTrue(pump(lambda: page._mode == "done"))
        self.assertEqual(os.listdir(self.out), ["anh_1.jpg"])
        before = QImage(self.files[1]).pixelColor(50, 50).red()
        after = QImage(os.path.join(self.out, "anh_1.jpg")).pixelColor(50, 50).red()
        self.assertGreater(after, before + 25)                          # đúng chỉnh tay, không phải máy tự tính
        self.assertEqual(page.saved[self.files[1]]["brightness"], 40)
        page.file_list.setCurrentRow(0)                                 # làm tiếp ảnh khác rồi xuất tiếp
        page.adjust_panel.sl_highlights.setValue(50)
        page.btn_export_card.click()
        self.assertTrue(pump(lambda: page._mode == "done" and len(os.listdir(self.out)) == 2))

    def test_export_without_any_edit_is_refused(self):
        self.page.set_files([self.files[0]])
        self.page.adjust_panel.set_params(adjust.AdjustParams())
        self.page._refresh_state()
        self.assertFalse(self.page.btn_export.isEnabled())
        self.page._export_current()
        self.assertFalse(os.path.exists(self.out))

    def test_old_saved_edit_is_not_shown_as_unsaved(self):
        self.page.saved[self.files[0]] = {"brightness": 12}             # bản lưu từ 1.4.1 không có trường mới
        self.page.set_files([self.files[0]])
        self.assertFalse(self.page._is_unsaved())

    def test_color_sliders_follow_the_chosen_color(self):
        page = self.page
        page.set_files([self.files[0]])
        panel = page.adjust_panel
        panel.set_params(adjust.AdjustParams())
        panel.sl_color_a.setValue(-30)                                  # đỏ
        panel.color_buttons["white"].click()
        self.assertEqual(panel.sl_color_a.value(), 0)
        panel.sl_color_b.setValue(25)
        panel.color_buttons["red"].click()
        self.assertEqual(panel.sl_color_a.value(), -30)
        p = panel.params()
        self.assertEqual((p.red_sat, p.white_light, p.blue_sat), (-30, 25, 0))
        panel.btn_color_reset.click()
        self.assertFalse(panel.params().has_color_mix())

    def test_same_name_from_two_folders_is_refused(self):
        other = os.path.join(self.tmp.name, "khac")
        os.makedirs(other)
        twin = os.path.join(other, "anh_0.jpg")
        QImage(self.files[0]).save(twin, "JPG", 95)
        error, _ = workers.check_outputs([self.files[0], twin], self.out, "")
        self.assertIn("cùng một file", error)


if __name__ == "__main__":
    unittest.main()
