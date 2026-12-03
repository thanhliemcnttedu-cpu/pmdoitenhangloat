"""Kiểm thử logic đổi tên. Chạy: python -m unittest discover -s tests -v"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import renamer as r  # noqa: E402


def make_files(folder, names):
    for n in names:
        with open(os.path.join(folder, n), "w", encoding="utf-8") as fh:
            fh.write("x")


class ComputeStemTests(unittest.TestCase):
    def test_replace_all_keeps_extension_via_build(self):
        opts = r.Options(mode="replace_all", new_name="Ảnh")
        self.assertEqual(r.compute_stem("abc", 0, 0, opts), "Ảnh")

    def test_replace_all_with_numbering_after(self):
        opts = r.Options(mode="replace_all", new_name="Ảnh", numbering=True,
                         num_start=5, num_pad=2, num_sep="_")
        self.assertEqual(r.compute_stem("abc", 0, 0, opts), "Ảnh_05")
        self.assertEqual(r.compute_stem("abc", 2, 0, opts), "Ảnh_07")

    def test_numbering_before(self):
        opts = r.Options(mode="prefix", prefix="", numbering=True,
                         num_position="before", num_pad=3, num_sep="-")
        self.assertEqual(r.compute_stem("hoa", 1, 0, opts), "002-hoa")

    def test_prefix_and_suffix(self):
        self.assertEqual(r.compute_stem("a", 0, 0, r.Options(mode="prefix", prefix="IMG_")), "IMG_a")
        self.assertEqual(r.compute_stem("a", 0, 0, r.Options(mode="suffix", suffix="_final")), "a_final")

    def test_find_replace_case_insensitive_by_default(self):
        opts = r.Options(mode="find_replace", find="cat", replace="dog")
        self.assertEqual(r.compute_stem("CAT photo", 0, 0, opts), "dog photo")

    def test_find_replace_match_case(self):
        opts = r.Options(mode="find_replace", find="cat", replace="dog", match_case=True)
        self.assertEqual(r.compute_stem("CAT cat", 0, 0, opts), "CAT dog")

    def test_find_replace_empty_find_does_nothing(self):
        opts = r.Options(mode="find_replace", find="", replace="x")
        self.assertEqual(r.compute_stem("abc", 0, 0, opts), "abc")

    def test_delete_first_last_and_text(self):
        # "ABCD-xEF" -> bỏ "-x" -> "ABCDEF" -> bỏ 2 đầu -> "CDEF" -> bỏ 1 cuối -> "CDE"
        opts = r.Options(mode="delete", delete_first=2, delete_last=1, delete_text="-x")
        self.assertEqual(r.compute_stem("ABCD-xEF", 0, 0, opts), "CDE")

    def test_delete_first_last_only(self):
        self.assertEqual(r.compute_stem("abcdef", 0, 0, r.Options(mode="delete", delete_first=2, delete_last=2)), "cd")

    def test_delete_longer_than_name_gives_empty(self):
        self.assertEqual(r.compute_stem("ab", 0, 0, r.Options(mode="delete", delete_first=5)), "")

    def test_case_modes(self):
        self.assertEqual(r.compute_stem("hello world", 0, 0, r.Options(mode="case", case_mode="upper")), "HELLO WORLD")
        self.assertEqual(r.compute_stem("HELLO World", 0, 0, r.Options(mode="case", case_mode="lower")), "hello world")
        self.assertEqual(r.compute_stem("hello WORLD", 0, 0, r.Options(mode="case", case_mode="title")), "Hello World")
        self.assertEqual(r.compute_stem("hello WORLD", 0, 0, r.Options(mode="case", case_mode="sentence")), "Hello world")

    def test_template_tokens(self):
        opts = r.Options(mode="template", template="{ten}_{stt}", num_start=1, num_pad=3)
        self.assertEqual(r.compute_stem("anh", 0, 0, opts), "anh_001")
        self.assertEqual(r.compute_stem("anh", 4, 0, opts), "anh_005")

    def test_template_date_tokens(self):
        import datetime as dt
        ts = dt.datetime(2026, 3, 9, 10, 0).timestamp()
        opts = r.Options(mode="template", template="{ngay}_{ten}")
        self.assertEqual(r.compute_stem("x", 0, ts, opts), "2026-03-09_x")
        opts2 = r.Options(mode="template", template="{nam}.{thang}_{ten}")
        self.assertEqual(r.compute_stem("x", 0, ts, opts2), "2026.03_x")

    def test_remove_diacritics_and_spaces(self):
        opts = r.Options(mode="replace_all", new_name="Ảnh đẹp mùa hè",
                         remove_diacritics=True, space_mode="underscore")
        self.assertEqual(r.compute_stem("a", 0, 0, opts), "Anh_dep_mua_he")

    def test_remove_spaces_mode(self):
        opts = r.Options(mode="replace_all", new_name="a b  c", space_mode="remove")
        self.assertEqual(r.compute_stem("x", 0, 0, opts), "abc")

    def test_invalid_chars_replaced(self):
        opts = r.Options(mode="replace_all", new_name='a:b?c')
        self.assertEqual(r.compute_stem("x", 0, 0, opts), "a_b_c")

    def test_max_length(self):
        opts = r.Options(mode="replace_all", new_name="abcdefghij", max_length=4)
        self.assertEqual(r.compute_stem("x", 0, 0, opts), "abcd")

    def test_remove_diacritics_handles_d_stroke(self):
        self.assertEqual(r.remove_diacritics("Đà Nẵng"), "Da Nang")


class PlanAndExecuteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "nguon")
        self.dst = os.path.join(self.tmp, "dich")
        os.makedirs(self.src)
        os.makedirs(self.dst)
        make_files(self.src, ["file10.jpg", "file2.jpg", "file1.png", "ghi.txt"])

    def test_list_files_natural_sort_and_filter(self):
        names = [os.path.basename(p) for p in r.list_files(self.src)]
        self.assertEqual(names, ["file1.png", "file2.jpg", "file10.jpg", "ghi.txt"])
        only_jpg = [os.path.basename(p) for p in r.list_files(self.src, ["JPG"])]
        self.assertEqual(only_jpg, ["file2.jpg", "file10.jpg"])

    def test_plan_numbering_keeps_extension(self):
        opts = r.Options(mode="replace_all", new_name="Ảnh", numbering=True, num_pad=2,
                         extensions=["jpg", "png"])
        plan = r.build_plan(self.src, self.dst, opts)
        self.assertEqual([p.new_name for p in plan],
                         ["Ảnh_01.png", "Ảnh_02.jpg", "Ảnh_03.jpg"])
        self.assertTrue(all(p.status == "ok" for p in plan))

    def test_plan_does_not_touch_disk(self):
        opts = r.Options(mode="prefix", prefix="X_")
        r.build_plan(self.src, self.dst, opts)
        self.assertEqual(sorted(os.listdir(self.dst)), [])
        self.assertIn("file1.png", os.listdir(self.src))

    def test_duplicate_names_get_suffix(self):
        opts = r.Options(mode="replace_all", new_name="same")
        plan = r.build_plan(self.src, self.dst, opts)
        names = [p.new_name for p in plan]
        self.assertEqual(len(set(n.lower() for n in names)), len(names))
        self.assertIn("same-2.jpg", names)
        self.assertTrue(any(p.status == "renamed_dup" for p in plan))

    def test_existing_file_in_destination_is_not_overwritten(self):
        make_files(self.dst, ["Ảnh_01.png"])
        opts = r.Options(mode="replace_all", new_name="Ảnh", numbering=True, num_pad=2,
                         extensions=["png"])
        plan = r.build_plan(self.src, self.dst, opts)
        self.assertEqual(plan[0].new_name, "Ảnh_02.png")

    def test_empty_result_marks_error(self):
        opts = r.Options(mode="delete", delete_first=99, extensions=["txt"])
        plan = r.build_plan(self.src, self.dst, opts)
        self.assertEqual(plan[0].status, "error")

    def test_copy_mode_keeps_source(self):
        opts = r.Options(mode="prefix", prefix="X_", extensions=["txt"])
        plan = r.build_plan(self.src, self.dst, opts)
        results = r.execute_plan(plan, self.dst, copy_mode=True, src_folder=self.src)
        self.assertTrue(all(x.ok for x in results))
        self.assertTrue(os.path.exists(os.path.join(self.src, "ghi.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.dst, "X_ghi.txt")))

    def test_move_mode_removes_source(self):
        opts = r.Options(mode="prefix", prefix="X_", extensions=["txt"])
        plan = r.build_plan(self.src, self.dst, opts)
        r.execute_plan(plan, self.dst, copy_mode=False, src_folder=self.src)
        self.assertFalse(os.path.exists(os.path.join(self.src, "ghi.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.dst, "X_ghi.txt")))

    def test_same_folder_renames_in_place(self):
        opts = r.Options(mode="replace_all", new_name="Ảnh", numbering=True, num_pad=2,
                         extensions=["jpg"])
        plan = r.build_plan(self.src, self.src, opts)
        results = r.execute_plan(plan, self.src, copy_mode=True, src_folder=self.src)
        self.assertTrue(all(x.ok for x in results))
        self.assertEqual(sorted(os.listdir(self.src)),
                         sorted(["Ảnh_01.jpg", "Ảnh_02.jpg", "file1.png", "ghi.txt"]))

    def test_same_folder_swap_names_no_data_loss(self):
        # a.txt -> b.txt và b.txt -> a.txt: không được làm mất file nào.
        d = os.path.join(self.tmp, "swap")
        os.makedirs(d)
        make_files(d, ["a.txt", "b.txt"])
        opts = r.Options(mode="find_replace", find="a", replace="b", match_case=True,
                         extensions=["txt"])
        plan = r.build_plan(d, d, opts)
        r.execute_plan(plan, d, copy_mode=True, src_folder=d)
        self.assertEqual(len(os.listdir(d)), 2)

    def test_write_log_contains_from_to_and_changes(self):
        opts = r.Options(mode="prefix", prefix="X_", extensions=["txt"])
        plan = r.build_plan(self.src, self.dst, opts)
        results = r.execute_plan(plan, self.dst, copy_mode=True, src_folder=self.src)
        log_dir = os.path.join(self.tmp, "logs")
        path = r.write_log(log_dir, self.src, self.dst, opts, True, results)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(self.src, text)
        self.assertIn(self.dst, text)
        self.assertIn("ghi.txt  ->  X_ghi.txt", text)
        self.assertIn("Thành công: 1", text)


if __name__ == "__main__":
    unittest.main()
