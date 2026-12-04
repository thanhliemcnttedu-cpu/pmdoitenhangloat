"""Kiểm thử các lỗi mất dữ liệu đã sửa: không file nào được kẹt, bị ghi đè hay bị xóa nhầm."""

import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import history as hs  # noqa: E402
import renamer as rn  # noqa: E402
from store import ProfileStore, SettingsStore  # noqa: E402
from workers import check_outputs  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "nguon")
        self.logs = os.path.join(self.tmp, "logs")
        os.makedirs(self.src)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, *names):
        for name in names:
            with open(os.path.join(self.src, name), "w", encoding="utf-8") as fh:
                fh.write(name)            # nội dung = tên gốc để lần lại được file

    def contents(self):
        out = {}
        for name in os.listdir(self.src):
            with open(os.path.join(self.src, name), encoding="utf-8") as fh:
                out[name] = fh.read()
        return out

    def renumber(self, start):
        opts = rn.Options(renumber_mode="keep_name", num_start=start, num_pad=3, num_sep="_")
        return rn.build_plan(self.src, self.src, opts)

    def run_plan(self, plan, **kw):
        return rn.execute_plan(plan, self.src, False, self.src, **kw)


class TwoPhaseTests(Base):
    def setUp(self):
        super().setUp()
        self.make("a_001.txt", "a_002.txt", "a_003.txt")
        self.before = self.contents()

    def test_cancel_during_chain_leaves_no_hidden_file(self):
        calls = []
        self.run_plan(self.renumber(2), cancel=lambda: calls.append(1) or len(calls) > 1)
        self.assertEqual(self.contents(), self.before)

    def test_unchecked_file_keeps_its_name_and_others_stay_visible(self):
        plan = self.renumber(2)
        plan[2].enabled = False
        results = self.run_plan(plan)
        self.assertEqual(self.contents(), self.before)
        self.assertFalse(any(r.ok for r in results))

    @unittest.skipUnless(os.name == "nt", "khóa file chỉ có trên Windows")
    def test_locked_file_leaves_no_hidden_file(self):
        with open(os.path.join(self.src, "a_003.txt")):
            self.run_plan(self.renumber(2))
        self.assertEqual(self.contents(), self.before)

    def undo_all(self, plan):
        results = self.run_plan(plan)
        self.assertTrue(all(r.ok for r in results), [r.message for r in results])
        path = hs.save_run(self.logs, self.src, self.src, {}, False, results)
        report = hs.undo_run(path)
        self.assertEqual(report["problems"], [])
        self.assertEqual(self.contents(), self.before)

    def test_undo_upward_renumber(self):
        self.undo_all(self.renumber(2))

    def test_undo_case_only_rename(self):
        self.undo_all(rn.build_plan(self.src, self.src, rn.Options(mode="case", case_mode="upper")))


class UndoSafetyTests(Base):
    def test_edited_copy_is_not_deleted(self):
        self.make("c.txt")
        dst = os.path.join(self.tmp, "dich")
        plan = rn.build_plan(self.src, dst, rn.Options(mode="prefix", prefix="K_"))
        results = rn.execute_plan(plan, dst, True, self.src)
        path = hs.save_run(self.logs, self.src, dst, {}, True, results)
        with open(os.path.join(dst, "K_c.txt"), "w", encoding="utf-8") as fh:
            fh.write("đã sửa")
        report = hs.undo_run(path, include_copies=True)
        self.assertEqual(report["removed"], 0)
        self.assertTrue(os.path.exists(os.path.join(dst, "K_c.txt")))

    def test_blocked_undo_can_be_retried(self):
        self.make("m.txt")
        results = self.run_plan(rn.build_plan(self.src, self.src, rn.Options(mode="prefix", prefix="Z_")))
        path = hs.save_run(self.logs, self.src, self.src, {}, False, results)
        self.make("m.txt")
        self.assertEqual(hs.undo_run(path)["restored"], 0)
        os.remove(os.path.join(self.src, "m.txt"))
        self.assertEqual(hs.undo_run(path)["restored"], 1)


class StoreTests(Base):
    def test_bom_profiles_are_read(self):
        path = os.path.join(self.tmp, "profiles.json")
        with open(path, "w", encoding="utf-8-sig") as fh:
            fh.write('{"A": {"mode": "case"}}')
        self.assertTrue(ProfileStore(path).is_custom("A"))

    def test_corrupt_file_is_backed_up(self):
        path = os.path.join(self.tmp, "profiles.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{hỏng")
        ProfileStore(path)
        self.assertTrue(os.path.exists(path + ".bak"))

    def test_null_recent_does_not_crash(self):
        path = os.path.join(self.tmp, "settings.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"recent": null}')
        self.assertEqual(SettingsStore(path).recent_folders(), [])


class ExportGuardTests(Base):
    def test_suffix_hitting_a_selected_original_is_refused(self):
        self.make("Anh.jpg", "Anh_1.jpg")
        files = [os.path.join(self.src, n) for n in ("Anh.jpg", "Anh_1.jpg")]
        error, _ = check_outputs(files, self.src, "_1")
        self.assertIn("Anh_1.jpg", error)

    def test_existing_output_needs_confirmation(self):
        self.make("Anh.jpg", "Anh_1.jpg")
        error, warning = check_outputs([os.path.join(self.src, "Anh.jpg")], self.src, "_1")
        self.assertEqual(error, "")
        self.assertIn("GHI ĐÈ", warning)

    def test_invalid_suffix_is_refused(self):
        error, _ = check_outputs([], self.src, ":v2")
        self.assertTrue(error)


if __name__ == "__main__":
    unittest.main()
