"""Kiểm thử luồng trang Chỉnh màu: chọn thư mục, tự chỉnh, lưu, sao chép, chọn ảnh, dán, xác nhận, xuất."""

import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import QCoreApplication, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import color_page  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakeSettings:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


def pump(until, timeout=20.0):
    end = time.monotonic() + timeout
    while not until() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)
    return until()


class ColorPageFlowTests(unittest.TestCase):
    def setUp(self):
        color_page._CLIP = None
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for i in range(6):
            img = QImage(160, 100, QImage.Format.Format_RGB32)
            img.fill(QColor(30 + i * 3, 34, 40))
            img.save(os.path.join(self.tmp.name, f"anh_{i}.jpg"), "JPG", 95)
        with open(os.path.join(self.tmp.name, "ghi_chu.txt"), "w") as fh:
            fh.write("khong phai anh")
        self.toasts = []
        self.settings = FakeSettings()
        self.page = color_page.ColorPage(lambda: self.tmp.name, settings=self.settings)
        self.page.toast.connect(self.toasts.append)
        self.page.chk_open.setChecked(False)          # không mở Explorer khi chạy test
        self.page.resize(1330, 730)
        self.page.show()
        self.addCleanup(self.page._shutdown)

    def test_starts_at_step_one(self):
        self.assertEqual(self.page._step(), 1)
        self.assertEqual(self.page.btn_next.text(), "Chọn thư mục ảnh…")
        self.assertFalse(self.page.btn_paste.isEnabled())

    def test_full_flow_save_copy_select_paste_confirm_export(self):
        page = self.page
        page.set_folder(self.tmp.name)
        self.assertEqual(page.file_list.count(), 6)                 # bỏ qua file không phải ảnh
        # Bước 2: máy tự chỉnh ảnh mẫu tối ngay khi chọn
        self.assertEqual(page._step(), 2)
        self.assertGreater(page.adjust_panel.params().gamma, 1.0)
        self.assertIn("thiếu sáng", page.notes.text())
        self.assertFalse(page.btn_copy.isEnabled())
        page.btn_next.click()                                       # Lưu chỉnh sửa
        self.assertEqual(page._step(), 3)
        self.assertIn(page._current_path(), self.settings.data[color_page.EDITS_KEY])
        page.btn_next.click()                                       # Sao chép chỉnh sửa
        self.assertEqual(page._step(), 4)
        self.assertEqual(color_page._CLIP["name"], "anh_0.jpg")
        # Bước 4: dán khi chưa chọn ảnh thì nút xác nhận bị khóa
        page.btn_paste.click()
        self.assertTrue(page.btn_confirm.isVisible())
        self.assertFalse(page.btn_confirm.isEnabled())
        page.btn_all.click()
        self.assertTrue(page.btn_confirm.isEnabled())
        self.assertEqual(page.btn_confirm.text(), "Xác nhận áp dụng cho 6 ảnh")
        self.assertIn("«anh_0.jpg» cho 6 ảnh", page.bar_label.text())
        # Bước 5: xác nhận, theo dõi tiến độ
        texts = []
        page.btn_confirm.click()
        page.worker.progress.connect(lambda *_: texts.append(page.bar_label.text()))
        self.assertTrue(pump(lambda: page._mode == "done"))
        self.assertIn("Đã xử lý ảnh 6/6 · 100%", texts)
        self.assertIn("đã lưu 6/6 ảnh", page.bar_label.text())
        self.assertTrue(page.btn_open.isVisible())
        out = os.path.join(self.tmp.name, color_page.OUT_DIR_NAME)
        self.assertEqual(sorted(os.listdir(out)), [f"anh_{i}.jpg" for i in range(6)])
        done = QImage(os.path.join(out, "anh_3.jpg"))
        self.assertEqual((done.width(), done.height()), (160, 100))
        self.assertGreater(done.pixelColor(5, 5).lightness(), 60)   # ảnh tối đã sáng lên
        self.assertEqual(page.file_list.item(3).data(color_page.STATE_ROLE), "done")
        # ảnh gốc không bị đụng tới
        self.assertLess(QImage(os.path.join(self.tmp.name, "anh_3.jpg")).pixelColor(5, 5).lightness(), 50)
        page.btn_done.click()
        self.assertEqual(page._mode, "edit")

    def test_cancel_confirm_and_overwrite_guard(self):
        page = self.page
        page.set_folder(self.tmp.name)
        page.btn_save.click()
        page.btn_copy.click()
        page.btn_all.click()
        page.btn_paste.click()
        page.btn_cancel_paste.click()
        self.assertEqual(page._mode, "edit")
        self.assertIsNone(page.worker)
        # xuất trùng thư mục gốc mà không có hậu tố: không được chạy
        page.out_edit.setText(self.tmp.name)
        page.btn_paste.click()
        from unittest import mock
        with mock.patch.object(color_page.QMessageBox, "warning") as warn:
            page.btn_confirm.click()
        warn.assert_called_once()
        self.assertIsNone(page.worker)

    def test_ticking_does_not_change_sample_image(self):
        page = self.page
        page.set_folder(self.tmp.name)
        lst = page.file_list
        rect = lst.visualItemRect(lst.item(1))
        before = page._current_path()
        QTest.mouseClick(lst.viewport(), Qt.MouseButton.LeftButton, pos=rect.topLeft() + QPoint(18, 18))
        self.assertEqual(lst.item(1).checkState(), Qt.CheckState.Checked)
        self.assertEqual(page._current_path(), before)
        self.assertIn("đã chọn 1", page.count_label.text())
        QTest.mouseClick(lst.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        self.assertEqual(os.path.basename(page._current_path()), "anh_1.jpg")

    def test_auto_each_mode_exports_without_sample(self):
        page = self.page
        page.set_folder(self.tmp.name)
        page.file_list.item(0).setCheckState(Qt.CheckState.Checked)
        page.file_list.item(1).setCheckState(Qt.CheckState.Checked)
        page.suffix_edit.setText("_td")
        page.btn_auto_each.click()
        self.assertIn("tự chỉnh riêng từng ảnh cho 2 ảnh", page.bar_label.text())
        page.btn_confirm.click()
        self.assertTrue(pump(lambda: page._mode == "done"))
        out = os.path.join(self.tmp.name, color_page.OUT_DIR_NAME)
        self.assertEqual(sorted(os.listdir(out)), ["anh_0_td.jpg", "anh_1_td.jpg"])

    def test_empty_folder(self):
        with tempfile.TemporaryDirectory() as empty:
            self.page.set_folder(empty)
            self.assertEqual(self.page.file_list.count(), 0)
            self.assertEqual(self.page._step(), 1)
            self.assertIn("không có ảnh", self.page.preview.text())


if __name__ == "__main__":
    unittest.main()
