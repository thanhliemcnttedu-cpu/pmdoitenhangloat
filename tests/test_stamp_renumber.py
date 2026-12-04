"""Kiểm thử: đánh số lại sau khi xóa file, sắp xếp A→Z, và đóng dấu ảnh (giữ nguyên kích thước)."""

import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import renamer as rn  # noqa: E402
import stamp  # noqa: E402
from store import SettingsStore  # noqa: E402
from stamp_page import StampPage  # noqa: E402
from workers import StampWorker  # noqa: E402

_app = QApplication.instance() or QApplication([])


def make(folder, names):
    os.makedirs(folder, exist_ok=True)
    for n in names:
        with open(os.path.join(folder, n), "w", encoding="utf-8") as fh:
            fh.write("x")


class RenumberTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "src")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_strip_counter(self):
        self.assertEqual(rn.strip_counter("Anh_003"), "Anh")
        self.assertEqual(rn.strip_counter("file (2)"), "file")
        self.assertEqual(rn.strip_counter("IMG_2023_001"), "IMG_2023")
        self.assertEqual(rn.strip_counter("2023"), "")
        self.assertEqual(rn.strip_counter("Ảnh"), "Ảnh")

    def test_keep_name_closes_gaps_after_deletion(self):
        # Đã xóa Anh_002 và Anh_004: còn lại 001, 003, 005, 006
        make(self.src, ["Anh_001.jpg", "Anh_003.jpg", "Anh_005.jpg", "Anh_006.jpg"])
        opts = rn.Options(renumber_mode="keep_name", num_pad=3, extensions=["jpg"])
        plan = rn.build_plan(self.src, self.src, opts)
        names = [p.new_name for p in plan]
        self.assertEqual(names, ["Anh_001.jpg", "Anh_002.jpg", "Anh_003.jpg", "Anh_004.jpg"])

    def test_keep_name_does_not_stack_numbers(self):
        make(self.src, ["Anh_9.jpg", "Anh_10.jpg"])
        opts = rn.Options(renumber_mode="keep_name", num_pad=2, extensions=["jpg"])
        plan = rn.build_plan(self.src, self.src, opts)
        self.assertEqual([p.new_name for p in plan], ["Anh_01.jpg", "Anh_02.jpg"])

    def test_with_rename_uses_template_then_numbers(self):
        make(self.src, ["x.txt", "y.txt"])
        opts = rn.Options(renumber_mode="with_rename", mode="replace_all", new_name="Hop",
                          num_pad=2, extensions=["txt"])
        plan = rn.build_plan(self.src, self.src, opts)
        self.assertEqual([p.new_name for p in plan], ["Hop_01.txt", "Hop_02.txt"])

    def test_alpha_sort_ignores_diacritics(self):
        make(self.src, ["Zeta.txt", "Ánh.txt", "Bravo.txt", "Đà.txt"])
        names = [os.path.basename(p) for p in rn.list_files(self.src, sort_by="alpha")]
        self.assertEqual(names, ["Ánh.txt", "Bravo.txt", "Đà.txt", "Zeta.txt"])

    def test_numbered_names_never_contain_parentheses(self):
        # Thư mục đích đã có sẵn các số: tên mới phải nhảy số, không được có ngoặc.
        dst = os.path.join(self.tmp, "dst")
        make(self.src, ["Anh_194.jpg", "Anh_195.jpg", "Anh (196).jpg"])
        make(dst, ["Anh_001.jpg", "Anh_002.jpg"])
        opts = rn.Options(mode="replace_all", new_name="Anh", numbering=True, num_pad=3,
                          num_sep="_", extensions=["jpg"])
        plan = rn.build_plan(self.src, dst, opts)
        names = [p.new_name for p in plan]
        self.assertEqual(len(set(n.lower() for n in names)), 3)
        self.assertTrue(all("(" not in n and ")" not in n for n in names), names)
        self.assertNotIn("Anh_001.jpg", names)
        self.assertNotIn("Anh_002.jpg", names)

    def test_default_numbering_unchanged(self):
        make(self.src, ["a.txt"])
        opts = rn.Options(mode="prefix", prefix="P_", extensions=["txt"])
        self.assertEqual(rn.build_plan(self.src, self.src, opts)[0].new_name, "P_a.txt")


class StampTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _image(self, w, h, name="base.png"):
        img = QImage(w, h, QImage.Format.Format_ARGB32)
        img.fill(QColor(40, 90, 160))
        path = os.path.join(self.tmp, name)
        img.save(path)
        return path

    def _logo(self, w=200, h=80):
        logo = QImage(w, h, QImage.Format.Format_ARGB32)
        logo.fill(Qt.GlobalColor.transparent)
        for x in range(w):
            for y in range(h):
                if x < w // 2:
                    logo.setPixelColor(x, y, QColor(255, 0, 0, 255))
        path = os.path.join(self.tmp, "logo.png")
        logo.save(path)
        return path

    def test_render_keeps_size(self):
        base = stamp.load_image(self._image(1234, 777))
        cfg = stamp.StampConfig(text="Hà Nội 2026", text_pos="br")
        out = stamp.render(base, cfg, None)
        self.assertEqual((out.width(), out.height()), (1234, 777))

    def test_export_keeps_size_for_jpg_and_png(self):
        src = self._image(900, 600, "photo.png")
        jpg_src = os.path.join(self.tmp, "photo.jpg")
        stamp.load_image(src).save(jpg_src, quality=100)
        cfg = stamp.StampConfig(text="Bản quyền", text_pos="bc")
        ok, _ = stamp.export_one(src, os.path.join(self.tmp, "out", "photo.png"), cfg, None, size="orig")
        self.assertTrue(ok)
        ok, _ = stamp.export_one(jpg_src, os.path.join(self.tmp, "out", "photo.jpg"), cfg, None, size="orig")
        self.assertTrue(ok)
        self.assertEqual(stamp.load_image(os.path.join(self.tmp, "out", "photo.png")).size().toTuple(), (900, 600))
        self.assertEqual(stamp.load_image(os.path.join(self.tmp, "out", "photo.jpg")).size().toTuple(), (900, 600))

    def test_stamp_actually_changes_pixels(self):
        base = stamp.load_image(self._image(400, 300))
        out = stamp.render(base, stamp.StampConfig(text="ABC", text_pos="mc", color="#FFFFFF"), None)
        self.assertNotEqual(out.pixelColor(200, 150).name(), base.pixelColor(200, 150).name())

    def test_logo_transparent_background_preserved(self):
        base = stamp.load_image(self._image(500, 500))
        logo = stamp.load_logo(self._logo())
        cfg = stamp.StampConfig(logo_path="x", logo_pct=20, logo_pos="tl", margin_pct=0, logo_opacity=100)
        out = stamp.render(base, cfg, logo)
        # Góc dưới phải của ảnh nằm ngoài logo: phải còn đúng màu nền ảnh gốc
        self.assertEqual(out.pixelColor(480, 480).name(), base.pixelColor(480, 480).name())
        # Vùng đặt logo (góc trên trái, nửa trái logo màu đỏ) phải đổi màu
        self.assertEqual(out.pixelColor(5, 5).name(), "#ff0000")

    def test_position_anchors(self):
        self.assertEqual(stamp._anchor("tl", 100, 100, 10, 10, 5), (5, 5))
        self.assertEqual(stamp._anchor("br", 100, 100, 10, 10, 5), (85, 85))
        self.assertEqual(stamp._anchor("mc", 100, 100, 20, 20, 0), (40, 40))

    def test_config_roundtrip_ignores_unknown_keys(self):
        cfg = stamp.config_from_dict({"text": "a", "unknown": 1})
        self.assertEqual(cfg.text, "a")

    def test_no_overwrite_guard_in_export_is_size_check(self):
        # export_one ghi đúng đường dẫn đích; việc chống ghi đè do trang giao diện kiểm tra.
        src = self._image(50, 40, "s.png")
        ok, msg = stamp.export_one(src, os.path.join(self.tmp, "o", "s.png"), stamp.StampConfig(text="x"), None)
        self.assertTrue(ok, msg)

    def test_presets_only_use_known_fields(self):
        for name, values in stamp.PRESETS.items():
            cfg = stamp.config_from_dict({**stamp.config_to_dict(stamp.StampConfig()), **values})
            self.assertIn(cfg.text_pos, stamp.POSITIONS, name)

    def test_hollow_text_leaves_fill_transparent(self):
        base = stamp.load_image(self._image(600, 300))
        solid = stamp.render(base, stamp.StampConfig(text="HELLO", fill="solid", color="#FFFF00",
                                                     outline=False, shadow=False, text_pos="mc",
                                                     text_opacity=100), None)
        hollow = stamp.render(base, stamp.StampConfig(text="HELLO", fill="hollow", color="#FFFF00",
                                                      outline=True, outline_color="#FFFFFF",
                                                      shadow=False, text_pos="mc", text_opacity=100), None)
        def count_yellow(img):
            n = 0
            for x in range(img.width()):
                for y in range(img.height()):
                    c = img.pixelColor(x, y)
                    if c.red() > 200 and c.green() > 200 and c.blue() < 80:
                        n += 1
            return n
        # Chữ đặc có nhiều điểm vàng hơn chữ chỉ có viền (viền trắng, không tô vàng)
        self.assertGreater(count_yellow(solid), count_yellow(hollow) * 2)
        self.assertGreater(count_yellow(solid), 0)

    def test_outline_color_is_used(self):
        base = stamp.load_image(self._image(600, 300))
        out = stamp.render(base, stamp.StampConfig(text="I", font_pct=12, fill="hollow",
                                                   outline=True, outline_color="#00FF00",
                                                   shadow=False, text_pos="mc", text_opacity=100,
                                                   outline_pct=0.5), None)
        found = any(out.pixelColor(x, y).green() > 200 and out.pixelColor(x, y).red() < 80
                    for x in range(out.width()) for y in range(out.height()))
        self.assertTrue(found)

    def test_box_background_drawn_behind_text(self):
        base = stamp.load_image(self._image(400, 300))
        cfg = stamp.StampConfig(text="x", font_pct=4, box=True, box_color="#FFFFFF", box_opacity=100,
                                outline=False, shadow=False, color="#000000", text_pos="mc",
                                box_pad_pct=3, text_opacity=100)
        out = stamp.render(base, cfg, None)
        lay = stamp.layout(cfg, 400, 300)
        r = lay["text"]
        # Điểm nằm trong khối nền nhưng ngoài nét chữ phải là trắng
        self.assertEqual(out.pixelColor(int(r.left()) + 2, int(r.top()) + 2).name(), "#ffffff")

    def test_free_position_places_block_and_clamps(self):
        cfg = stamp.StampConfig(text="abc", text_pos="free", text_x=0.5, text_y=0.5)
        r = stamp.layout(cfg, 400, 300)["text"]
        self.assertAlmostEqual(r.x(), 200, delta=0.5)
        self.assertAlmostEqual(r.y(), 150, delta=0.5)
        cfg2 = stamp.StampConfig(text="abc", text_pos="free", text_x=1.5, text_y=-0.4)
        r2 = stamp.layout(cfg2, 400, 300)["text"]
        self.assertGreaterEqual(r2.x(), 0)
        self.assertLessEqual(r2.right(), 400 + 0.5)
        self.assertGreaterEqual(r2.y(), 0)

    def test_free_logo_position(self):
        logo = stamp.load_logo(self._logo())
        cfg = stamp.StampConfig(logo_path="x", logo_pos="free", logo_x=0.1, logo_y=0.2, logo_pct=20)
        r = stamp.layout(cfg, 500, 500, logo)["logo"]
        self.assertAlmostEqual(r.x(), 50, delta=1)
        self.assertAlmostEqual(r.y(), 100, delta=1)

    def test_with_override_does_not_mutate_base(self):
        base = stamp.StampConfig(text="Hi", text_pos="bc", text_x=0.2, text_y=0.8)
        ov = stamp.with_override(base, {"text_pos": "free", "text_x": 0.1, "text_y": 0.1})
        self.assertEqual(base.text_pos, "bc")
        self.assertEqual(ov.text_pos, "free")
        self.assertAlmostEqual(ov.text_x, 0.1)
        self.assertAlmostEqual(ov.text_y, 0.1)

    def test_stamp_worker_applies_per_image_override(self):
        img1 = self._image(200, 200, "a.png")
        img2 = self._image(200, 200, "b.png")
        out_dir = os.path.join(self.tmp, "out")
        cfg = stamp.StampConfig(text="X", text_pos="tl", color="#FFFFFF", outline=False,
                                shadow=False, font_pct=15, margin_pct=0, text_opacity=100)
        overrides = {img2: {"text_pos": "br", "text_x": 0.8, "text_y": 0.8,
                           "logo_pos": "br", "logo_x": 0.8, "logo_y": 0.8}}
        worker = StampWorker([img1, img2], cfg, out_dir, "", overrides=overrides, size="orig")
        results = []
        worker.completed.connect(results.extend)
        worker.run()
        self.assertEqual(len(results), 2)
        self.assertTrue(all(ok for _, ok, _ in results))
        out1 = stamp.load_image(os.path.join(out_dir, "a.png"))
        out2 = stamp.load_image(os.path.join(out_dir, "b.png"))
        # Ảnh 1 đóng ở góc trên-trái, ảnh 2 đóng ở góc dưới-phải
        tl_1 = any(out1.pixelColor(x, y).red() > 200 for x in range(60) for y in range(60))
        tl_2 = any(out2.pixelColor(x, y).red() > 200 for x in range(60) for y in range(60))
        br_2 = any(out2.pixelColor(x, y).red() > 200 for x in range(140, 200) for y in range(140, 200))
        self.assertTrue(tl_1)
        self.assertFalse(tl_2)
        self.assertTrue(br_2)


class StampPageMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.img_dir = os.path.join(self.tmp, "photos")
        os.makedirs(self.img_dir)
        for name in ("p1.png", "p2.png"):
            img = QImage(200, 150, QImage.Format.Format_ARGB32)
            img.fill(QColor(30, 60, 120))
            img.save(os.path.join(self.img_dir, name))
        self.settings_path = os.path.join(self.tmp, "settings.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stamp_page_persists_and_restores_settings_and_overrides(self):
        from PySide6.QtWidgets import QApplication
        _qapp = QApplication.instance() or QApplication([])

        s1 = SettingsStore(self.settings_path)
        page1 = StampPage(lambda: "", settings=s1)
        page1.set_folder(self.img_dir)
        page1.text_edit.setPlainText("Bản quyền 2026")
        page1.suffix_edit.setText("_signed")
        page1.chk_per_image.setChecked(True)
        page1.text_pos_btns["free"].setChecked(True)
        page1.free["text"] = (0.12, 0.34)
        page1._pin_current()
        page1.save_state()

        # Tạo lại trang với cùng SettingsStore (giả lập mở lại phần mềm)
        s2 = SettingsStore(self.settings_path)
        page2 = StampPage(lambda: "", settings=s2)
        self.assertEqual(page2.text_edit.toPlainText(), "Bản quyền 2026")
        self.assertEqual(page2.suffix_edit.text(), "_signed")
        self.assertTrue(page2.chk_per_image.isChecked())
        self.assertEqual(page2.folder, os.path.abspath(self.img_dir))
        p1_path = os.path.join(os.path.abspath(self.img_dir), "p1.png")
        self.assertIn(p1_path, page2.overrides)
        self.assertAlmostEqual(page2.overrides[p1_path]["text_x"], 0.12)
        self.assertAlmostEqual(page2.overrides[p1_path]["text_y"], 0.34)
        self.assertIn("✎ vị trí riêng", page2.file_list.item(0).text())

    def test_main_window_and_themes_initialize_cleanly(self):
        import main as app_main
        orig_settings, orig_profiles, orig_logs = app_main.SETTINGS_FILE, app_main.PROFILE_FILE, app_main.LOG_DIR
        app_main.SETTINGS_FILE = self.settings_path
        app_main.PROFILE_FILE = os.path.join(self.tmp, "profiles.json")
        app_main.LOG_DIR = os.path.join(self.tmp, "logs")
        try:
            app_main.load_app_font(_app)
            for dark in (False, True):
                qss = app_main.build_style(dark)
                self.assertIn("Be Vietnam Pro", qss)
            win = app_main.MainWindow()
            self.assertIsNotNone(win.stamp_page.settings)
            self.assertIsNotNone(win.crop_page.settings)
            win.showMaximized()
            self.assertTrue(win.isMaximized())
            win.close()
        finally:
            app_main.SETTINGS_FILE = orig_settings
            app_main.PROFILE_FILE = orig_profiles
            app_main.LOG_DIR = orig_logs


if __name__ == "__main__":
    unittest.main()
