"""Tác vụ chạy nền để giao diện không bị đứng khi có nhiều file."""

from __future__ import annotations

import os
import tempfile

from PySide6.QtCore import QThread, Signal

import export_size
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
        from dataclasses import asdict
        try:        # không ghi được nhật ký thì không có hoàn tác: dừng trước khi đụng vào file
            os.makedirs(self.log_dir, exist_ok=True)
            with tempfile.TemporaryFile(dir=self.log_dir):
                pass
        except OSError as exc:
            failure = rn.ResultItem("Nhật ký", "", False,
                                    f"Không ghi được nhật ký, chưa đổi file nào: {exc}")
            self.completed.emit([failure], "", "")
            return
        results = rn.execute_plan(
            self.plan, self.dest, self.copy_mode, self.src,
            progress=lambda d, t: self.progress.emit(d, t),
            cancel=lambda: self._cancel,
        )
        json_path = txt_path = ""
        try:
            json_path = save_run(self.log_dir, self.src, self.dest, asdict(self.opts),
                                 self.copy_mode, results)
            if self.write_txt:
                txt_path = rn.write_log(self.log_dir, self.src, self.dest, self.opts,
                                        self.copy_mode, results)
        except OSError as exc:
            results.append(rn.ResultItem("Nhật ký", "", False, f"Đã xử lý file nhưng không lưu được nhật ký: {exc}"))
        self.completed.emit(results, json_path, txt_path)


def output_path(src: str, out_dir: str, suffix: str) -> str:
    stem, ext = os.path.splitext(os.path.basename(src))
    return os.path.join(out_dir, f"{stem}{suffix}{ext}")


def check_outputs(files: list[str], out_dir: str, suffix: str) -> tuple[str, str]:
    """Kiểm tra trước khi xuất ảnh. Trả về (lỗi phải dừng, cảnh báo ghi đè cần hỏi lại)."""
    bad = [c for c in rn.INVALID_CHARS if c in suffix]
    if bad:
        return f"Hậu tố không được chứa ký tự: {' '.join(bad)}", ""

    def real(path: str) -> str:               # đi xuyên lối tắt thư mục (junction) để so đúng file
        return os.path.normcase(os.path.realpath(path))

    sources = {real(f) for f in files}
    existing = []
    planned: dict[str, str] = {}
    for src in files:
        dest = output_path(src, out_dir, suffix)
        other = planned.setdefault(real(dest), src)
        if other != src:
            return (f"Hai ảnh sẽ xuất ra cùng một file «{os.path.basename(dest)}»:\n{other}\n{src}\n"
                    "Hãy xuất riêng từng ảnh hoặc đổi tên một ảnh."), ""
        if real(dest) in sources:
            return (f"File xuất «{os.path.basename(dest)}» trùng với một ảnh gốc đang chọn.\n"
                    "Hãy chọn thư mục khác hoặc đổi hậu tố để không ghi đè ảnh gốc."), ""
        if os.path.exists(dest):
            existing.append(os.path.basename(dest))
    if not existing:
        return "", ""
    names = ", ".join(existing[:5]) + (" …" if len(existing) > 5 else "")
    return "", f"\n\n⚠ {len(existing)} file đã có sẵn trong thư mục xuất sẽ bị GHI ĐÈ: {names}"


class StampWorker(QThread):
    """Đóng dấu hàng loạt ảnh, chạy nền để giao diện không bị đứng."""

    progress = Signal(int, int)
    current = Signal(str, int, int)   # đường dẫn ảnh đang làm, thứ tự, tổng số
    completed = Signal(list)          # danh sách (tên file, thành công, thông báo)

    def __init__(self, files: list[str], cfg, out_dir: str, suffix: str,
                 overrides: dict[str, dict] | None = None, adjust_map: dict | None = None,
                 size: str = export_size.DEFAULT):
        super().__init__()
        self.files, self.cfg, self.out_dir, self.suffix = files, cfg, out_dir, suffix
        self.size = size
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
            self.current.emit(src, i, total)
            dest = output_path(src, self.out_dir, self.suffix)
            file_cfg = stamp.with_override(self.cfg, self.overrides.get(src))
            try:
                ok, msg = stamp.export_one(src, dest, file_cfg, logo,
                                           adjust_params=_adjust_for(self.adjust_map.get(src)), size=self.size)
            except Exception as exc:        # một ảnh lỗi (kể cả cv2.error) không được làm treo cả loạt
                ok, msg = False, str(exc) or "Thiếu bộ nhớ"
            results.append((os.path.basename(src), ok, msg))
            self.progress.emit(i, total)
        self.completed.emit(results)


class CropWorker(QThread):
    """Cắt hàng loạt ảnh về cùng tỷ lệ, chạy nền để giao diện không bị đứng."""

    progress = Signal(int, int)
    current = Signal(str, int, int)   # đường dẫn ảnh đang làm, thứ tự, tổng số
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
            self.current.emit(src, i, total)
            dest = output_path(src, self.out_dir, self.suffix)
            # Ảnh có vùng riêng dùng vùng của nó; ảnh khác dùng vùng mặc định
            cx, cy, zoom = p.get("regions", {}).get(src, (p["cx"], p["cy"], p["zoom"]))
            try:
                ok, msg = crop.export_one(src, dest, p["rw"], p["rh"], zoom, cx, cy, p["out_width"],
                                          mode=p.get("mode", "crop"), fill=p.get("fill", "#FFFFFF"),
                                          adjust_params=_adjust_for(p.get("adjust_map", {}).get(src)),
                                          size=p.get("size", export_size.DEFAULT))
            except Exception as exc:
                ok, msg = False, str(exc) or "Thiếu bộ nhớ"
            results.append((os.path.basename(src), ok, msg))
            self.progress.emit(i, total)
        self.completed.emit(results)


def _worker_count() -> int:
    """Số luồng xuất ảnh: theo số nhân và RAM còn trống (mỗi ảnh 24 MP cần khoảng 0,6 GB)."""
    cpu = os.cpu_count() or 2
    free_gb = 2.0
    try:
        import ctypes

        class _Mem(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                       [(n, ctypes.c_ulonglong) for n in ("total", "avail", "a", "b", "c", "d", "e")]

        mem = _Mem()
        mem.length = ctypes.sizeof(_Mem)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            free_gb = mem.avail / 2 ** 30
    except (AttributeError, OSError):
        pass
    return max(1, min(4, cpu, int(free_gb / 0.8)))


class ColorWorker(QThread):
    """Xuất ảnh đã chỉnh màu bằng vài luồng song song, mỗi ảnh với đúng bộ chỉnh của nó.

    auto_each=True: không dùng params_map, mỗi ảnh được máy phân tích và chỉnh riêng.
    match=mức sáng chung: mỗi ảnh được chỉnh để cả bộ về cùng mức sáng và độ tươi màu.
    """

    progress = Signal(int, int)
    item_done = Signal(str, bool)     # đường dẫn ảnh nguồn, thành công
    completed = Signal(list)          # danh sách (tên file, thành công, thông báo) theo thứ tự files
    stage = Signal(str, int)          # đường dẫn ảnh nguồn, bước đang làm (chỉ số trong adjust.STAGES)
    report = Signal(str, bool, object)  # đường dẫn ảnh nguồn, thành công, số đo trước/sau hoặc {"error": ...}

    def __init__(self, files: list[str], params_map: dict[str, dict], out_dir: str, suffix: str,
                 auto_each: bool = False, match: float | None = None, extras: dict | None = None,
                 size: str = export_size.DEFAULT):
        super().__init__()
        self.files, self.params_map, self.out_dir, self.suffix = files, params_map, out_dir, suffix
        self.size = size
        self.auto_each, self.match, self.extras = auto_each, match, extras
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def _one(self, src: str) -> tuple[str, bool, str]:
        from adjust import export_adjusted, params_from_dict
        name = os.path.basename(src)
        if self._cancel:
            return name, False, "Đã hủy"
        dest = output_path(src, self.out_dir, self.suffix)
        info: dict = {}
        try:
            params = None if self.auto_each else params_from_dict(self.params_map.get(src))
            ok, msg = export_adjusted(src, dest, params, match=self.match, extras=self.extras, size=self.size,
                                      on_step=lambda i: self.stage.emit(src, i), report=info)
        except Exception as exc:
            ok, msg = False, str(exc) or "Thiếu bộ nhớ"
        self.report.emit(src, ok, info if ok else {"error": msg})
        return name, ok, msg

    def run(self):
        from concurrent.futures import ThreadPoolExecutor, as_completed
        results: dict[str, tuple] = {}
        total = len(self.files)
        with ThreadPoolExecutor(_worker_count()) as pool:
            futures = {pool.submit(self._one, src): src for src in self.files}
            for done, fut in enumerate(as_completed(futures), 1):
                src = futures[fut]
                results[src] = fut.result()
                self.item_done.emit(src, results[src][1])
                self.progress.emit(done, total)
        self.completed.emit([results[src] for src in self.files])


class CullWorker(QThread):
    """Phân tích ảnh để lọc: độ nét, chữ ký (tìm ảnh chụp liên tiếp), sáng tối, mắt nhắm; kèm ảnh thu nhỏ."""

    item = Signal(int, str, object, object)   # số thế hệ, đường dẫn, số đo (None nếu lỗi), ảnh thu nhỏ
    completed = Signal(int)

    def __init__(self, gen: int, files: list[str], thumb: int):
        super().__init__()
        self.gen, self.files, self.thumb = gen, files, thumb
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def _one(self, path: str):
        from PySide6.QtCore import Qt

        import cull
        if self._cancel:
            return path, None, None
        try:
            img = cull.read_small(path)
            if img.isNull():
                return path, None, None
            info = cull.analyse_image(img)
            info.update(cull.eye_check(path))
        except Exception:
            return path, None, None
        return path, info, img.scaled(self.thumb, self.thumb, Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)

    def run(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(_worker_count()) as pool:
            for path, info, thumb in pool.map(self._one, self.files):
                if self._cancel:
                    continue
                self.item.emit(self.gen, path, info, thumb)
        if not self._cancel:
            self.completed.emit(self.gen)


class ThumbWorker(QThread):
    """Đọc ảnh thu nhỏ cho lưới ảnh (JPEG được giải mã thẳng ở cỡ nhỏ nên rất nhanh)."""

    ready = Signal(int, str, object, str)  # số thế hệ, đường dẫn, QImage, nhóm sáng tối (adjust.classify)

    def __init__(self, gen: int, files: list[str], size: int):
        super().__init__()
        self.gen, self.files, self.size = gen, files, size
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self):
        from PySide6.QtCore import QSize, Qt
        from PySide6.QtGui import QImageReader

        from adjust import classify, photo_stats
        for path in self.files:
            if self._cancel:
                return
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(QSize(self.size, self.size),
                                                 Qt.AspectRatioMode.KeepAspectRatio))
            img = reader.read()
            if not img.isNull():
                self.ready.emit(self.gen, path, img, classify(photo_stats(img)))
