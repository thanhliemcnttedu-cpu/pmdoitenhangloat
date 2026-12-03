"""Kiểm thử các tính năng nâng cấp: hoàn tác, quy chuẩn, thư mục con, hồ sơ, đổi tên vòng tròn."""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import history as hs  # noqa: E402
import renamer as rn  # noqa: E402
from store import PRESETS, ProfileStore, SettingsStore  # noqa: E402


def make(folder, names, content="x"):
    os.makedirs(folder, exist_ok=True)
    for n in names:
        path = os.path.join(folder, n)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "nguon")
        self.dst = os.path.join(self.tmp, "dich")
        self.logs = os.path.join(self.tmp, "logs")
        os.makedirs(self.src)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class ExecuteAndUndoTests(Base):
    def run_and_save(self, plan, dest, copy_mode, src):
        results = rn.execute_plan(plan, dest, copy_mode, src)
        path = hs.save_run(self.logs, src, dest, rn.options_to_dict(rn.Options()), copy_mode, results)
        return results, path

    def test_inplace_swap_cycle_is_safe(self):
        # Hoán đổi vòng tròn: a.txt -> b.txt và b.txt -> a.txt trong cùng một thư mục.
        make(self.src, ["a.txt"], "A-CONTENT")
        make(self.src, ["b.txt"], "B-CONTENT")
        a, b = os.path.join(self.src, "a.txt"), os.path.join(self.src, "b.txt")
        plan = [
            rn.PlanItem(src_path=a, old_name="a.txt", new_name="b.txt", status="ok",
                        target_dir=self.src),
            rn.PlanItem(src_path=b, old_name="b.txt", new_name="a.txt", status="ok",
                        target_dir=self.src),
        ]
        results = rn.execute_plan(plan, self.src, True, self.src)
        self.assertTrue(all(r.ok for r in results), [r.message for r in results])
        with open(os.path.join(self.src, "b.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "A-CONTENT")
        with open(os.path.join(self.src, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "B-CONTENT")
        self.assertEqual(sorted(os.listdir(self.src)), ["a.txt", "b.txt"])

    def test_inplace_numbering_renames_all(self):
        make(self.src, ["x.txt", "y.txt"])
        opts = rn.Options(mode="replace_all", new_name="tam", numbering=True, num_pad=1,
                          extensions=["txt"])
        plan = rn.build_plan(self.src, self.src, opts)
        results = rn.execute_plan(plan, self.src, True, self.src)
        self.assertTrue(all(r.ok for r in results))
        self.assertEqual(sorted(os.listdir(self.src)), ["tam_1.txt", "tam_2.txt"])

    def test_undo_move_restores_original_names(self):
        make(self.src, ["x1.jpg", "x2.jpg"])
        opts = rn.Options(mode="replace_all", new_name="Anh", numbering=True, num_pad=2,
                          extensions=["jpg"])
        plan = rn.build_plan(self.src, self.dst, opts)
        results, path = self.run_and_save(plan, self.dst, False, self.src)
        self.assertEqual(sorted(os.listdir(self.src)), [])
        self.assertEqual(sorted(os.listdir(self.dst)), ["Anh_01.jpg", "Anh_02.jpg"])

        report = hs.undo_run(path)
        self.assertEqual(report["restored"], 2)
        self.assertEqual(sorted(os.listdir(self.src)), ["x1.jpg", "x2.jpg"])
        self.assertEqual(os.listdir(self.dst), [])
        self.assertTrue(hs.load_run(path)["undone"])
        with self.assertRaises(ValueError):
            hs.undo_run(path)

    def test_undo_copy_keeps_copies_unless_confirmed(self):
        make(self.src, ["c.txt"])
        opts = rn.Options(mode="prefix", prefix="K_", extensions=["txt"])
        plan = rn.build_plan(self.src, self.dst, opts)
        _, path = self.run_and_save(plan, self.dst, True, self.src)
        self.assertTrue(os.path.exists(os.path.join(self.dst, "K_c.txt")))

        report = hs.undo_run(path, include_copies=False)
        self.assertEqual(report["removed"], 0)
        self.assertTrue(os.path.exists(os.path.join(self.dst, "K_c.txt")))
        self.assertEqual(len(report["kept"]), 1)   # giữ lại là lựa chọn, không phải lỗi
        self.assertEqual(report["problems"], [])

    def test_undo_skips_when_original_name_is_taken(self):
        make(self.src, ["m.txt"])
        opts = rn.Options(mode="prefix", prefix="Z_", extensions=["txt"])
        plan = rn.build_plan(self.src, self.dst, opts)
        _, path = self.run_and_save(plan, self.dst, False, self.src)
        make(self.src, ["m.txt"], "moi")  # tạo lại file cũ
        report = hs.undo_run(path)
        self.assertEqual(report["restored"], 0)
        self.assertTrue(any("Đã có file" in p for p in report["problems"]))
        self.assertTrue(os.path.exists(os.path.join(self.dst, "Z_m.txt")))

    def test_list_runs_sorted_and_marks_undone(self):
        make(self.src, ["r.txt"])
        opts = rn.Options(mode="prefix", prefix="R_", extensions=["txt"])
        _, path = self.run_and_save(rn.build_plan(self.src, self.dst, opts), self.dst, True, self.src)
        runs = hs.list_runs(self.logs)
        self.assertEqual(len(runs), 1)
        self.assertFalse(runs[0]["undone"])
        self.assertEqual(runs[0]["copies"], 1)
        hs.undo_run(path, include_copies=True)
        self.assertTrue(hs.list_runs(self.logs)[0]["undone"])


class RecursiveAndSortTests(Base):
    def test_recursive_keeps_structure(self):
        make(self.src, ["top.jpg", "sub/inner.jpg", "sub/deep/x.jpg"])
        opts = rn.Options(mode="prefix", prefix="P_", include_subfolders=True, keep_structure=True,
                          extensions=["jpg"])
        plan = rn.build_plan(self.src, self.dst, opts)
        targets = {p.old_name: os.path.relpath(p.dst_path, self.dst) for p in plan}
        self.assertEqual(targets["top.jpg"], "P_top.jpg")
        self.assertEqual(targets["inner.jpg"], os.path.join("sub", "P_inner.jpg"))
        self.assertEqual(targets["x.jpg"], os.path.join("sub", "deep", "P_x.jpg"))

    def test_recursive_flat_output(self):
        make(self.src, ["sub/a.jpg", "sub/b.jpg"])
        opts = rn.Options(mode="prefix", prefix="F_", include_subfolders=True, keep_structure=False,
                          extensions=["jpg"])
        plan = rn.build_plan(self.src, self.dst, opts)
        self.assertTrue(all(os.path.normcase(p.target_dir) == os.path.normcase(self.dst) for p in plan))

    def test_sort_by_size(self):
        make(self.src, ["big.txt"], "x" * 500)
        make(self.src, ["small.txt"], "x")
        names = [os.path.basename(p) for p in rn.list_files(self.src, sort_by="size")]
        self.assertEqual(names, ["small.txt", "big.txt"])

    def test_hidden_temp_files_ignored(self):
        make(self.src, ["visible.txt", ".__rn_temp.tmp"])
        names = [os.path.basename(p) for p in rn.list_files(self.src)]
        self.assertEqual(names, ["visible.txt"])


class ProgressAndCancelTests(Base):
    def test_progress_reports_each_item(self):
        make(self.src, ["p1.txt", "p2.txt", "p3.txt"])
        opts = rn.Options(mode="prefix", prefix="Q_", extensions=["txt"])
        plan = rn.build_plan(self.src, self.dst, opts)
        seen = []
        rn.execute_plan(plan, self.dst, True, self.src, progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(seen, [(1, 3), (2, 3), (3, 3)])

    def test_cancel_stops_remaining_items(self):
        make(self.src, ["c1.txt", "c2.txt", "c3.txt"])
        opts = rn.Options(mode="prefix", prefix="Q_", extensions=["txt"])
        plan = rn.build_plan(self.src, self.dst, opts)
        calls = {"n": 0}

        def cancel():
            calls["n"] += 1
            return calls["n"] > 1  # hủy từ file thứ hai

        results = rn.execute_plan(plan, self.dst, True, self.src, cancel=cancel)
        ok = [r for r in results if r.ok]
        cancelled = [r for r in results if r.message == "Đã hủy"]
        self.assertEqual(len(ok), 1)
        self.assertEqual(len(cancelled), 2)
        self.assertEqual(len(os.listdir(self.dst)), 1)

    def test_disabled_items_are_skipped(self):
        make(self.src, ["d1.txt", "d2.txt"])
        opts = rn.Options(mode="prefix", prefix="D_", extensions=["txt"])
        plan = rn.build_plan(self.src, self.dst, opts)
        plan[0].enabled = False
        results = rn.execute_plan(plan, self.dst, True, self.src)
        self.assertEqual(len(results), 1)
        self.assertEqual(os.listdir(self.dst), ["D_d2.txt"])


class AuditTests(Base):
    def test_audit_reports_each_issue(self):
        make(self.src, ["Ảnh đẹp.jpg", "good_name.jpg", "bad name!.jpg"])
        total, bad = rn.audit_folder(self.src, ["space", "diacritics", "uppercase", "unsafe"])
        self.assertEqual(total, 3)
        by_name = {name: issues for _, name, issues in bad}
        self.assertNotIn("good_name.jpg", by_name)
        self.assertIn("Có khoảng trắng", by_name["Ảnh đẹp.jpg"])
        self.assertIn("Có dấu tiếng Việt", by_name["Ảnh đẹp.jpg"])
        self.assertIn("Có chữ hoa", by_name["Ảnh đẹp.jpg"])
        self.assertIn("Có ký tự không nên dùng", by_name["bad name!.jpg"])

    def test_length_check(self):
        issues = rn.audit_name("a" * 70 + ".txt", ["length"], max_len=60)
        self.assertEqual(len(issues), 1)
        self.assertEqual(rn.audit_name("short.txt", ["length"], max_len=60), [])

    def test_trim_option(self):
        opts = rn.Options(mode="replace_all", new_name="  nhieu   khoang  trang  ", trim_spaces=True)
        self.assertEqual(rn.compute_stem("x", 0, 0, opts), "nhieu khoang trang")
        opts.trim_spaces = False
        # Tắt gộp: khoảng trắng giữa các từ được giữ nguyên; chỉ đầu/cuối bị bỏ bởi sanitize.
        self.assertEqual(rn.compute_stem("x", 0, 0, opts), "nhieu   khoang  trang")


class ProfileAndSettingsTests(Base):
    def test_presets_are_valid_options(self):
        base = rn.options_to_dict(rn.Options())
        for name, values in PRESETS.items():
            opts = rn.options_from_dict({**base, **values})
            self.assertIn(opts.mode, rn.MODES, name)

    def test_custom_profile_roundtrip(self):
        path = os.path.join(self.tmp, "profiles.json")
        store = ProfileStore(path)
        values = {"mode": "case", "case_mode": "lower", "space_mode": "dash"}
        store.save("Của tôi", values)
        again = ProfileStore(path)
        self.assertTrue(again.is_custom("Của tôi"))
        self.assertEqual(again.get("Của tôi"), values)
        self.assertTrue(again.delete("Của tôi"))
        self.assertFalse(ProfileStore(path).is_custom("Của tôi"))

    def test_profile_file_corrupt_falls_back(self):
        path = os.path.join(self.tmp, "profiles.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{ không phải json")
        store = ProfileStore(path)
        self.assertEqual(store.custom, {})
        self.assertIn("Chuẩn snake_case (chữ thường, _)", store.names())

    def test_recent_folders_dedupe_and_limit(self):
        path = os.path.join(self.tmp, "settings.json")
        store = SettingsStore(path)
        dirs = []
        for i in range(10):
            d = os.path.join(self.tmp, f"d{i}")
            os.makedirs(d)
            dirs.append(d)
            store.add_recent(d)
        store.add_recent(dirs[0])  # đưa lên đầu, không lặp
        recent = SettingsStore(path).recent_folders()
        self.assertEqual(len(recent), SettingsStore.MAX_RECENT)
        self.assertEqual(recent[0], os.path.abspath(dirs[0]))
        self.assertEqual(len(set(recent)), len(recent))


if __name__ == "__main__":
    unittest.main()
