"""Kiểm thử luồng trang Chỉnh màu: chọn thư mục, tự chỉnh, lưu, sao chép, chọn ảnh, dán, xác nhận, xuất."""

import os
import sys
import tempfile
import time
import unittest
from unittest import mock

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


def answer_size(case, key="orig"):
    """Thay hộp hỏi độ phân giải (hộp thoại chặn) bằng câu trả lời có sẵn."""
    patcher = mock.patch.object(color_page.export_size, "ask_export_size", return_value=key)
    case.ask_size = patcher.start()
    case.addCleanup(patcher.stop)


class ColorPageFlowTests(unittest.TestCase):
    def setUp(self):
        answer_size(self)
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
        self.assertIn("ảnh mẫu «anh_0.jpg» cho 6 ảnh", page.bar_label.text())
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
        # mọi ảnh được dán đều được lưu đúng thông số của ảnh mẫu
        edits = self.settings.data[color_page.EDITS_KEY]
        self.assertEqual(len(edits), 6)
        self.assertEqual(len({str(sorted(v.items())) for v in edits.values()}), 1)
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

    def test_controls_in_section_2_only_change_sample(self):
        page = self.page
        page.set_folder(self.tmp.name)
        page.btn_all.click()
        page.btn_auto.click()
        page.adjust_panel.chk_auto.setChecked(True)
        page.adjust_panel.btn_dark.click()
        self.assertIsNone(page.worker)                                # không có gì được xuất
        self.assertEqual(self.settings.data.get(color_page.EDITS_KEY, {}), {})   # chưa lưu cho ảnh nào
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, color_page.OUT_DIR_NAME)))
        self.assertEqual(page.btn_auto_each.text(), "Máy tự chỉnh tối ưu 6 ảnh đã chọn")

    def test_split_divider_can_be_dragged(self):
        page = self.page
        page.set_folder(self.tmp.name)
        page._render()
        pm = page.preview.pixmap()
        left = (page.preview.width() - pm.width()) // 2
        y = page.preview.height() // 2
        QTest.mousePress(page.preview, Qt.MouseButton.LeftButton, pos=QPoint(left + pm.width() // 4, y))
        self.assertAlmostEqual(page._split, 0.25, delta=0.02)
        QTest.mouseMove(page.preview, QPoint(left + pm.width() * 3 // 4, y))
        QTest.mouseRelease(page.preview, Qt.MouseButton.LeftButton, pos=QPoint(left + pm.width() * 3 // 4, y))
        self.assertAlmostEqual(page._split, 0.75, delta=0.02)
        # kéo quá mép: dừng ở mép
        QTest.mousePress(page.preview, Qt.MouseButton.LeftButton, pos=QPoint(page.preview.width() - 1, y))
        self.assertEqual(page._split, 1.0)
        # trái vạch chia là ảnh gốc (tối), phải là ảnh sau chỉnh (sáng hơn)
        QTest.mousePress(page.preview, Qt.MouseButton.LeftButton, pos=QPoint(left + pm.width() // 2, y))
        img = page.preview.pixmap().toImage()
        self.assertLess(img.pixelColor(img.width() // 4, img.height() - 5).lightness(),
                        img.pixelColor(img.width() * 3 // 4, img.height() - 5).lightness())
        # chế độ khác: bấm vào ảnh không dời vạch chia
        page.view_buttons["after"].click()
        QTest.mousePress(page.preview, Qt.MouseButton.LeftButton, pos=QPoint(left + 3, y))
        self.assertAlmostEqual(page._split, 0.5, delta=0.02)

    def test_match_mode_exports_even_brightness(self):
        page = self.page
        page.set_folder(self.tmp.name)
        page.btn_all.click()
        page.btn_try.click()
        self.assertIn("xem thử", page.notes.text())
        self.assertIsNone(page.worker)
        page.btn_match.click()
        self.assertIn("làm đều", page.bar_label.text())
        page.btn_confirm.click()
        self.assertTrue(pump(lambda: page._mode == "done"))
        out = os.path.join(self.tmp.name, color_page.OUT_DIR_NAME)
        light = [QImage(os.path.join(out, f"anh_{i}.jpg")).pixelColor(80, 50).lightness() for i in range(6)]
        self.assertLess(max(light) - min(light), 14, light)
        self.assertGreater(min(light), 100, light)
        self.assertEqual(self.settings.data.get(color_page.EDITS_KEY, {}), {})

    def test_filter_by_group_then_select_all(self):
        bright = QImage(160, 100, QImage.Format.Format_RGB32)
        bright.fill(QColor(225, 225, 222))
        bright.save(os.path.join(self.tmp.name, "z_sang.jpg"), "JPG", 95)
        page = self.page
        page.set_folder(self.tmp.name)
        self.assertTrue(pump(lambda: all(page.file_list.item(i).data(color_page.GROUP_ROLE)
                                         for i in range(page.file_list.count()))))
        page.filter_box.setCurrentIndex(page.filter_box.findData("bright"))
        page.btn_all.click()
        self.assertEqual([os.path.basename(f) for f in page._checked_files()], ["z_sang.jpg"])
        page.filter_box.setCurrentIndex(0)
        page.btn_all.click()
        self.assertEqual(len(page._checked_files()), 7)

    def test_empty_folder(self):
        with tempfile.TemporaryDirectory() as empty:
            self.page.set_folder(empty)
            self.assertEqual(self.page.file_list.count(), 0)
            self.assertEqual(self.page._step(), 1)
            self.assertIn("không có ảnh", self.page.preview.text())


if __name__ == "__main__":
    unittest.main()
