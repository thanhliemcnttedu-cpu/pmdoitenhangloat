"""Kiểm thử lọc ảnh: phát hiện mờ, gom ảnh chụp liên tiếp, xóa vào thùng rác và hoàn tác."""

import os
import random
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import QCoreApplication, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import cull  # noqa: E402
import cull_page  # noqa: E402

_app = QApplication.instance() or QApplication([])


def scene(seed: int, shift: int = 0) -> QImage:
    """Cảnh giả có nhiều cạnh sắc; cùng seed là cùng cảnh, shift mô phỏng máy xê dịch nhẹ."""
    rnd = random.Random(seed)
    img = QImage(960, 640, QImage.Format.Format_RGB32)
    img.fill(QColor(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)))
    qp = QPainter(img)
    for _ in range(260):
        qp.fillRect(QRect(rnd.randrange(960) + shift, rnd.randrange(640), rnd.randrange(8, 120),
                          rnd.randrange(8, 90)),
                    QColor(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)))
    qp.end()
    return img


def blurred(img: QImage, k: int = 6) -> QImage:
    small = img.scaled(img.width() // k, img.height() // k, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
    return small.scaled(img.width(), img.height(), Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


def make_folder(folder: str):
    """a1..a3: chụp liên tiếp cùng cảnh (a2 bị mờ); b, c, d: cảnh khác; e: cháy trắng."""
    shots = {"a1": scene(1), "a2": blurred(scene(1, 4)), "a3": scene(1, 8), "b": scene(2),
             "c": scene(3), "d": scene(4)}
    white = QImage(960, 640, QImage.Format.Format_RGB32)
    white.fill(QColor(252, 252, 250))
    shots["e"] = white
    for name, img in shots.items():
        img.save(os.path.join(folder, name + ".jpg"), "JPG", 95)


class SuggestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        make_folder(self.tmp.name)
        self.files = sorted(os.path.join(self.tmp.name, n) for n in os.listdir(self.tmp.name))
        self.info = {f: cull.analyse_file(f) for f in self.files}
        self.by = {os.path.basename(f)[:-4]: f for f in self.files}

    def test_blurred_shot_scores_lower(self):
        self.assertLess(self.info[self.by["a2"]]["sharp"], self.info[self.by["a1"]]["sharp"] * cull.BLUR_BURST)

    def test_burst_grouped_and_blurred_one_suggested(self):
        reasons, groups, keep = cull.suggest(self.files, self.info)
        self.assertEqual(groups, [[self.by["a1"], self.by["a2"], self.by["a3"]]])
        self.assertIn(self.by["a2"], reasons)
        self.assertNotIn(self.by["a1"], reasons)
        self.assertNotIn(self.by["b"], reasons)
        self.assertEqual(len(keep), 1)
        self.assertNotIn(self.by["a2"], keep)
        self.assertIn(cull.TOO_BRIGHT, reasons[self.by["e"]])

    def test_unreadable_file(self):
        bad = os.path.join(self.tmp.name, "hong.jpg")
        with open(bad, "wb") as fh:
            fh.write(b"khong phai anh")
        self.assertIsNone(cull.analyse_file(bad))


class CullPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = tempfile.TemporaryDirectory()          # thùng rác giả, không đụng Thùng rác thật
        self.addCleanup(self.bin.cleanup)
        make_folder(self.tmp.name)

        def fake_trash(path):
            dest = os.path.join(self.bin.name, os.path.basename(path))
            shutil.move(path, dest)
            return dest

        patcher = mock.patch.object(cull_page, "move_to_trash", side_effect=fake_trash)
        self.trash = patcher.start()
        self.addCleanup(patcher.stop)
        self.page = cull_page.CullPage(lambda: self.tmp.name)
        self.page.resize(1330, 730)
        self.page.show()
        self.addCleanup(self.page._shutdown)
        self.page.set_folder(self.tmp.name)
        end = time.monotonic() + 30
        while self.page.worker is not None and time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        QCoreApplication.processEvents()

    def name(self):
        return os.path.basename(self.page.current())

    def test_browse_with_arrows(self):
        self.assertEqual(self.name(), "a1.jpg")
        QTest.keyClick(self.page.file_list, Qt.Key.Key_Right)
        self.assertEqual(self.name(), "a2.jpg")
        self.assertIn("mờ", self.page.reason_label.text().lower())
        self.assertEqual(self.page.burst_list.count(), 3)
        QTest.keyClick(self.page.file_list, Qt.Key.Key_Left)
        self.assertEqual(self.name(), "a1.jpg")

    def test_delete_key_then_undo(self):
        self.page.select(os.path.join(self.tmp.name, "a2.jpg"))
        self.page.file_list.setFocus()
        QTest.keyClick(self.page.file_list, Qt.Key.Key_Delete)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "a2.jpg")))
        self.assertEqual(self.name(), "a3.jpg")                  # tự sang ảnh kế tiếp
        self.assertEqual(self.page.file_list.count(), 6)
        QTest.keyClick(self.page.file_list, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "a2.jpg")))
        self.assertEqual(self.page.file_list.count(), 7)
        self.assertEqual(self.name(), "a2.jpg")
        self.assertEqual([self.page.file_list.item(i).text() for i in range(3)], ["a1", "a2", "a3"])

    def test_bulk_delete_asks_first(self):
        self.page.btn_tick.click()
        ticked = self.page.ticked()
        self.assertTrue(ticked)
        with mock.patch.object(cull_page.QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            self.page.btn_delete_ticked.click()
        self.assertEqual(self.trash.call_count, 0)
        with mock.patch.object(cull_page.QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.page.btn_delete_ticked.click()
        self.assertEqual(self.trash.call_count, len(ticked))
        self.assertEqual(self.page.file_list.count(), 7 - len(ticked))
        self.page.undo()
        self.assertEqual(self.page.file_list.count(), 7)

    def test_failed_trash_keeps_file(self):
        self.trash.side_effect = lambda path: None
        with mock.patch.object(cull_page.QMessageBox, "warning") as warn:
            self.page.delete_current()
        warn.assert_called_once()
        self.assertEqual(self.page.file_list.count(), 7)
        self.assertFalse(self.page.btn_undo.isEnabled())

    def test_filter_zoom_and_tick(self):
        self.page.filter_box.setCurrentIndex(self.page.filter_box.findData("burst"))
        self.assertEqual(len(self.page._visible()), 3)
        self.page.toggle_zoom()
        self.page.step(1)
        self.page._render()
        self.assertIsNotNone(self.page._zoom)                    # đổi ảnh vẫn giữ chỗ phóng to
        self.page.toggle_tick()
        self.assertEqual(len(self.page.ticked()), 1)

    def test_delete_everything(self):
        while self.page.current():
            self.page.delete_current()
        self.page._render()
        self.assertEqual(self.page.file_list.count(), 0)
        self.assertFalse(self.page.btn_delete.isEnabled())


if __name__ == "__main__":
    unittest.main()
