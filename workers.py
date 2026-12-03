"""Tác vụ chạy nền để giao diện không bị đứng khi có nhiều file."""

from __future__ import annotations

import os

from PySide6.QtCore import QThread, Signal

import renamer as rn
from history import save_run


def _adjust_for(data):
    """Đổi dữ liệu chỉnh ảnh (dict) thành AdjustParams; None nếu không chỉnh gì."""
    if not data:
        return None
    from adjust import params_from_dict
    p = params_from_dict(data)
    return None if p.is_identity() else p


class PlanWorker(QThread):
    """Tính kế hoạch đổi tên. Kết quả có số thế hệ (gen) để bỏ qua kết quả đã cũ."""

    done = Signal(int, list, str)   # gen, items, lỗi ("" nếu không có lỗi)

    def __init__(self, gen: int, src: str, dest: str, opts: rn.Options):
        super().__init__()
        self.gen, self.src, self.dest, self.opts = gen, src, dest, opts

    def run(self):
        try:
            items = rn.build_plan(self.src, self.dest, self.opts)
            self.done.emit(self.gen, items, "")
        except OSError as exc:
            self.done.emit(self.gen, [], str(exc))


class RenameWorker(QThread):
    """Thực hiện đổi tên, báo tiến trình và cho phép hủy giữa chừng."""

    progress = Signal(int, int)
    completed = Signal(list, str, str)   # kết quả, đường dẫn JSON, đường dẫn TXT

    def __init__(self, plan: list, dest: str, copy_mode: bool, src: str,
                 opts: rn.Options, log_dir: str, write_txt: bool):
        super().__init__()
        self.plan, self.dest, self.copy_mode, self.src = plan, dest, copy_mode, src
        self.opts, self.log_dir, self.write_txt = opts, log_dir, write_txt
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self):
        results = rn.execute_plan(
            self.plan, self.dest, self.copy_mode, self.src,
            progress=lambda d, t: self.progress.emit(d, t),
            cancel=lambda: self._cancel,
        )
        from dataclasses import asdict
        json_path = save_run(self.log_dir, self.src, self.dest, asdict(self.opts),
                             self.copy_mode, results)
        txt_path = ""
        if self.write_txt:
            txt_path = rn.write_log(self.log_dir, self.src, self.dest, self.opts,
                                    self.copy_mode, results)
        self.completed.emit(results, json_path, txt_path)


class StampWorker(QThread):
    """Đóng dấu hàng loạt ảnh, chạy nền để giao diện không bị đứng."""

    progress = Signal(int, int)
    completed = Signal(list)          # danh sách (tên file, thành công, thông báo)

    def __init__(self, files: list[str], cfg, out_dir: str, suffix: str,
                 overrides: dict[str, dict] | None = None, adjust_map: dict | None = None):
        super().__init__()
        self.files, self.cfg, self.out_dir, self.suffix = files, cfg, out_dir, suffix
        self.overrides = overrides or {}
        self.adjust_map = adjust_map or {}
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self):
        import stamp
        logo = stamp.load_logo(self.cfg.logo_path)
        results = []
        total = len(self.files)
        for i, src in enumerate(self.files, 1):
            if self._cancel:
                results.append((os.path.basename(src), False, "Đã hủy"))
                continue
            stem, ext = os.path.splitext(os.path.basename(src))
            dest = os.path.join(self.out_dir, f"{stem}{self.suffix}{ext}")
            file_cfg = stamp.with_override(self.cfg, self.overrides.get(src))
            try:
                ok, msg = stamp.export_one(src, dest, file_cfg, logo,
                                           adjust_params=_adjust_for(self.adjust_map.get(src)))
            except OSError as exc:
                ok, msg = False, str(exc)
            results.append((os.path.basename(src), ok, msg))
            self.progress.emit(i, total)
        self.completed.emit(results)


class CropWorker(QThread):
    """Cắt hàng loạt ảnh về cùng tỷ lệ, chạy nền để giao diện không bị đứng."""

    progress = Signal(int, int)
    completed = Signal(list)          # danh sách (tên file, thành công, thông báo)

    def __init__(self, files: list[str], params: dict, out_dir: str, suffix: str):
        super().__init__()
        self.files, self.params, self.out_dir, self.suffix = files, params, out_dir, suffix
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self):
        import crop
        results = []
        total = len(self.files)
        p = self.params
        for i, src in enumerate(self.files, 1):
            if self._cancel:
                results.append((os.path.basename(src), False, "Đã hủy"))
                continue
            stem, ext = os.path.splitext(os.path.basename(src))
            dest = os.path.join(self.out_dir, f"{stem}{self.suffix}{ext}")
            # Ảnh có vùng riêng dùng vùng của nó; ảnh khác dùng vùng mặc định
            cx, cy, zoom = p.get("regions", {}).get(src, (p["cx"], p["cy"], p["zoom"]))
            try:
                ok, msg = crop.export_one(src, dest, p["rw"], p["rh"], zoom, cx, cy, p["out_width"],
                                          mode=p.get("mode", "crop"), fill=p.get("fill", "#FFFFFF"),
                                          adjust_params=_adjust_for(p.get("adjust_map", {}).get(src)))
            except OSError as exc:
                ok, msg = False, str(exc)
            results.append((os.path.basename(src), ok, msg))
            self.progress.emit(i, total)
        self.completed.emit(results)


class ColorWorker(QThread):
    """Xuất ảnh đã chỉnh màu, mỗi ảnh với đúng bộ chỉnh của nó (chạy nền)."""

    progress = Signal(int, int)
    completed = Signal(list)          # danh sách (tên file, thành công, thông báo)

    def __init__(self, files: list[str], params_map: dict[str, dict], out_dir: str, suffix: str):
        super().__init__()
        self.files, self.params_map, self.out_dir, self.suffix = files, params_map, out_dir, suffix
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self):
        from adjust import export_adjusted, params_from_dict
        results = []
        total = len(self.files)
        for i, src in enumerate(self.files, 1):
            if self._cancel:
                results.append((os.path.basename(src), False, "Đã hủy"))
                continue
            stem, ext = os.path.splitext(os.path.basename(src))
            dest = os.path.join(self.out_dir, f"{stem}{self.suffix}{ext}")
            try:
                ok, msg = export_adjusted(src, dest, params_from_dict(self.params_map.get(src)))
            except OSError as exc:
                ok, msg = False, str(exc)
            results.append((os.path.basename(src), ok, msg))
            self.progress.emit(i, total)
        self.completed.emit(results)
