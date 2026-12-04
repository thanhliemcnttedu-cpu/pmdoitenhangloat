"""Logic đổi tên file hàng loạt (không phụ thuộc giao diện, dễ kiểm thử).

Luồng xử lý:
1. list_files()    – liệt kê file (lọc đuôi, tùy chọn thư mục con, sắp xếp).
2. build_plan()    – tính tên mới cho từng file, KHÔNG đụng vào ổ đĩa.
3. execute_plan()  – sao chép / di chuyển / đổi tên, có tiến trình và hủy giữa chừng.
4. write_log()     – nhật ký dạng chữ (đọc bằng mắt). Nhật ký JSON để hoàn tác nằm ở history.py.

Đuôi file luôn được giữ nguyên: phần mềm chỉ đổi tên, không đổi định dạng.
"""

from __future__ import annotations

import datetime as _dt
import os
import re
import shutil
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field, fields
from typing import Callable, Iterable

# Ký tự Windows không cho phép trong tên file.
INVALID_CHARS = '<>:"/\\|?*'

MODES = {
    "replace_all": "Thay toàn bộ tên bằng tên mới",
    "prefix": "Thêm tiền tố (phía trước tên)",
    "suffix": "Thêm hậu tố (phía sau tên)",
    "find_replace": "Tìm và thay thế",
    "delete": "Xóa ký tự",
    "case": "Đổi chữ hoa / chữ thường",
    "template": "Mẫu tùy chỉnh",
}

CASE_MODES = {
    "none": "Không đổi",
    "upper": "CHỮ HOA TOÀN BỘ",
    "lower": "chữ thường toàn bộ",
    "title": "Viết Hoa Chữ Đầu Mỗi Từ",
    "sentence": "Viết hoa chữ đầu câu",
}

SPACE_MODES = {
    "keep": "Giữ nguyên khoảng trắng",
    "underscore": "Thay bằng dấu _",
    "dash": "Thay bằng dấu -",
    "remove": "Xóa khoảng trắng",
}

NUMBER_POSITIONS = {
    "after": "Đặt số phía sau tên",
    "before": "Đặt số phía trước tên",
}

SORT_MODES = {
    "name": "Theo tên (tự nhiên)",
    "alpha": "Theo bảng chữ cái (A → Z)",
    "mtime": "Theo ngày sửa đổi",
    "size": "Theo kích thước",
}

# Đánh số lại sau khi đã xóa bớt file (tránh số bị khuyết).
RENUMBER_MODES = {
    "off": "Không đánh lại số",
    "keep_name": "Giữ tên, chỉ đánh lại số",
    "with_rename": "Đổi tên theo mẫu và đánh lại số",
}

_COUNTER_RE = re.compile(r"^(.*?)[\s_\-.]*\(?\d+\)?$")

# Các mục kiểm tra quy chuẩn (khóa -> mô tả).
AUDIT_CHECKS = {
    "space": "Có khoảng trắng",
    "diacritics": "Có dấu tiếng Việt",
    "uppercase": "Có chữ hoa",
    "unsafe": "Có ký tự không nên dùng",
    "edge": "Bắt đầu/kết thúc bằng khoảng trắng hoặc dấu chấm",
    "length": "Vượt độ dài tối đa",
}

TEMPLATE_TOKENS = "{ten}  {stt}  {ngay}  {nam}  {thang}"


@dataclass
class Options:
    mode: str = "replace_all"
    new_name: str = ""
    prefix: str = ""
    suffix: str = ""
    find: str = ""
    replace: str = ""
    match_case: bool = False
    delete_first: int = 0
    delete_last: int = 0
    delete_text: str = ""
    case_mode: str = "upper"
    template: str = "{ten}_{stt}"

    # Tùy chọn áp dụng cho mọi chế độ
    remove_diacritics: bool = False
    space_mode: str = "keep"
    trim_spaces: bool = True       # gộp khoảng trắng thừa và bỏ khoảng trắng đầu/cuối
    max_length: int = 0            # 0 = không giới hạn
    numbering: bool = False
    num_start: int = 1
    num_step: int = 1
    num_pad: int = 3
    num_position: str = "after"
    num_sep: str = "_"

    # Nguồn và thứ tự
    extensions: list[str] = field(default_factory=list)
    include_subfolders: bool = False
    keep_structure: bool = True    # khi có thư mục con: giữ cấu trúc khi xuất ra
    sort_by: str = "name"
    renumber_mode: str = "off"     # off | keep_name | with_rename


@dataclass
class PlanItem:
    src_path: str
    old_name: str
    new_name: str = ""
    status: str = "ok"             # ok | renamed_dup | unchanged | error
    message: str = ""
    target_dir: str = ""
    mtime: float = 0.0
    size: int = 0
    enabled: bool = True           # người dùng có bỏ chọn file này không

    @property
    def dst_path(self) -> str:
        return os.path.join(self.target_dir, self.new_name)

    @property
    def will_change(self) -> bool:
        return self.status in ("ok", "renamed_dup") and self.new_name != self.old_name


@dataclass
class ResultItem:
    old_name: str
    new_name: str
    ok: bool
    message: str = ""
    src_path: str = ""
    dst_path: str = ""
    action: str = ""               # rename | move | copy | "" (bỏ qua / lỗi)


# ---------------------------------------------------------------- cấu hình

def options_to_dict(opts: Options) -> dict:
    return asdict(opts)


def options_from_dict(data: dict) -> Options:
    known = {f.name for f in fields(Options)}
    return Options(**{k: v for k, v in data.items() if k in known})


# ---------------------------------------------------------------- tiện ích

def natural_key(text: str):
    """Sắp xếp kiểu tự nhiên: file2 đứng trước file10."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", text)]


def remove_diacritics(text: str) -> str:
    """Bỏ dấu tiếng Việt: 'Ảnh đẹp' -> 'Anh dep'."""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def sanitize(text: str) -> str:
    """Thay ký tự không hợp lệ bằng '_' và bỏ dấu chấm/khoảng trắng ở đầu-cuối."""
    cleaned = "".join("_" if c in INVALID_CHARS or ord(c) < 32 else c for c in text)
    return cleaned.strip().rstrip(".").strip()


def apply_case(text: str, case_mode: str) -> str:
    if case_mode == "upper":
        return text.upper()
    if case_mode == "lower":
        return text.lower()
    if case_mode == "title":
        return " ".join(w[:1].upper() + w[1:].lower() for w in text.split(" "))
    if case_mode == "sentence":
        return text[:1].upper() + text[1:].lower()
    return text


def _replace_ci(text: str, find: str, replace: str, match_case: bool) -> str:
    flags = 0 if match_case else re.IGNORECASE
    return re.sub(re.escape(find), lambda _m: replace, text, flags=flags)


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


# ---------------------------------------------------------------- tính tên mới

def strip_counter(stem: str) -> str:
    """Bỏ phần số đếm ở cuối tên: 'Anh_003' -> 'Anh', 'file (2)' -> 'file', '2023' -> ''."""
    m = _COUNTER_RE.match(stem)
    if not m:
        return stem
    return m.group(1).rstrip(" _-.")


def _transform_stem(stem: str, index: int, mtime: float, opts: Options) -> str:
    """Áp dụng chế độ chính lên phần tên (không gồm đuôi file)."""
    if opts.renumber_mode == "keep_name":
        return strip_counter(stem)   # giữ tên, chỉ đánh lại số ở bước sau
    mode = opts.mode
    if mode == "replace_all":
        return opts.new_name
    if mode == "prefix":
        return opts.prefix + stem
    if mode == "suffix":
        return stem + opts.suffix
    if mode == "find_replace":
        if not opts.find:
            return stem
        return _replace_ci(stem, opts.find, opts.replace, opts.match_case)
    if mode == "delete":
        out = stem
        if opts.delete_text:
            out = _replace_ci(out, opts.delete_text, "", opts.match_case)
        if opts.delete_first > 0:
            out = out[opts.delete_first:]
        if opts.delete_last > 0:
            out = out[: max(0, len(out) - opts.delete_last)]
        return out
    if mode == "case":
        return apply_case(stem, opts.case_mode)
    if mode == "template":
        when = _dt.datetime.fromtimestamp(mtime) if mtime else _dt.datetime.now()
        number = str(opts.num_start + index * opts.num_step).zfill(opts.num_pad)
        return (
            opts.template.replace("{ten}", stem)
            .replace("{stt}", number)
            .replace("{ngay}", when.strftime("%Y-%m-%d"))
            .replace("{nam}", when.strftime("%Y"))
            .replace("{thang}", when.strftime("%m"))
        )
    return stem


def compute_stem(stem: str, index: int, mtime: float, opts: Options,
                 number: int | None = None) -> str:
    """Tính phần tên mới đầy đủ (chưa có đuôi, chưa xử lý trùng).

    number: nếu có, dùng số này thay cho số tính theo vị trí (dùng khi phải nhảy số để tránh trùng).
    """
    out = _transform_stem(stem, index, mtime, opts)

    if opts.trim_spaces:
        out = re.sub(r"\s+", " ", out).strip()

    if opts.remove_diacritics:
        out = remove_diacritics(out)

    if opts.space_mode == "underscore":
        out = re.sub(r"\s+", "_", out)
    elif opts.space_mode == "dash":
        out = re.sub(r"\s+", "-", out)
    elif opts.space_mode == "remove":
        out = re.sub(r"\s+", "", out)

    out = sanitize(out)

    if opts.max_length > 0:
        out = out[: opts.max_length].rstrip()

    if opts.numbering or opts.renumber_mode != "off":
        if number is None:
            number = opts.num_start + index * opts.num_step
        number_text = str(number).zfill(opts.num_pad)
        sep = opts.num_sep
        if opts.num_position == "before":
            out = f"{number_text}{sep}{out}" if out else number_text
        else:
            out = f"{out}{sep}{number_text}" if out else number_text

    return sanitize(out)


# ---------------------------------------------------------------- liệt kê và sắp xếp

def _stat(path: str) -> tuple[float, int]:
    try:
        st = os.stat(path)
        return st.st_mtime, st.st_size
    except OSError:
        return 0.0, 0


def list_files(folder: str, extensions: Iterable[str] = (), recursive: bool = False,
               sort_by: str = "name") -> list[str]:
    """Trả về đường dẫn đầy đủ các file trong thư mục, đã sắp xếp.

    Bỏ qua file ẩn/tạm (tên bắt đầu bằng dấu chấm).
    """
    wanted = {e.lower().lstrip(".") for e in extensions if e.strip()}
    paths: list[str] = []
    if recursive:
        for root, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            paths.extend(os.path.join(root, f) for f in files if not f.startswith("."))
    else:
        with os.scandir(folder) as it:
            paths = [e.path for e in it if e.is_file() and not e.name.startswith(".")]

    if wanted:
        paths = [p for p in paths
                 if os.path.splitext(p)[1].lower().lstrip(".") in wanted]

    if sort_by == "alpha":
        # Bỏ dấu rồi so sánh để chữ Việt đứng theo đúng gốc chữ cái (Ă ~ A, Đ ~ D).
        paths.sort(key=lambda p: remove_diacritics(os.path.basename(p)).lower())
    elif sort_by == "mtime":
        paths.sort(key=lambda p: (_stat(p)[0], natural_key(os.path.basename(p))))
    elif sort_by == "size":
        paths.sort(key=lambda p: (_stat(p)[1], natural_key(os.path.basename(p))))
    else:
        paths.sort(key=lambda p: natural_key(os.path.basename(p)))
    return paths


# ---------------------------------------------------------------- kế hoạch

def build_plan(src_folder: str, dest_folder: str, opts: Options,
               files: list[str] | None = None) -> list[PlanItem]:
    """Tính kế hoạch đổi tên. Không ghi gì xuống ổ đĩa."""
    src_abs = os.path.abspath(src_folder)
    dest_abs = os.path.abspath(dest_folder)
    if files is None:
        files = list_files(src_folder, opts.extensions, opts.include_subfolders, opts.sort_by)

    items: list[PlanItem] = []
    for index, path in enumerate(files):
        path = os.path.abspath(path)
        old_name = os.path.basename(path)
        stem, ext = os.path.splitext(old_name)
        mtime, size = _stat(path)
        rel_dir = os.path.relpath(os.path.dirname(path), src_abs)
        if opts.keep_structure and rel_dir != ".":
            target_dir = os.path.join(dest_abs, rel_dir)
        else:
            target_dir = dest_abs
        item = PlanItem(src_path=path, old_name=old_name, target_dir=target_dir,
                        mtime=mtime, size=size)
        new_stem = compute_stem(stem, index, mtime, opts)
        if not new_stem:
            item.status = "error"
            item.new_name = old_name
            item.message = "Tên mới bị trống sau khi xử lý"
            items.append(item)
            continue
        item.new_name = new_stem + ext
        items.append(item)

    # Các file đổi tên ngay trong thư mục của chúng ("tại chỗ").
    in_place_keys = {(_norm(i.target_dir), i.old_name.lower())
                     for i in items if _in_place(i)}

    # Tên đã có sẵn trong thư mục đích.
    existing_cache: dict[str, set[str]] = {}

    def existing(folder: str) -> set[str]:
        key = _norm(folder)
        if key not in existing_cache:
            try:
                existing_cache[key] = {n.lower() for n in os.listdir(folder)}
            except OSError:
                existing_cache[key] = set()
        return existing_cache[key]

    used: set[tuple[str, str]] = set()

    # Bước 1: file giữ nguyên tên tại chỗ đã "chiếm" tên của nó trước.
    for item in items:
        if item.status == "error":
            continue
        if _in_place(item) and item.new_name == item.old_name:
            item.status = "unchanged"
            item.message = "Tên không đổi"
            used.add((_norm(item.target_dir), item.new_name.lower()))

    # Bước 2: gán tên mới, tránh trùng với tên đã dùng và tên đã có.
    for index, item in enumerate(items):
        if item.status in ("error", "unchanged"):
            continue
        stem, ext = os.path.splitext(item.new_name)
        base = stem
        orig_stem = os.path.splitext(item.old_name)[0]
        numbered = opts.numbering or opts.renumber_mode != "off"
        base_number = opts.num_start + index * opts.num_step
        tdir = _norm(item.target_dir)
        counter = 2
        bump = 0
        dup = False

        def taken(name: str) -> bool:
            key = (tdir, name.lower())
            if key in used:
                return True
            if name.lower() in existing(item.target_dir):
                # Tên của file đang đổi tại chỗ sẽ được giải phóng, nên không tính là đã có.
                return key not in in_place_keys
            return False

        final = item.new_name
        while taken(final):
            dup = True
            if numbered and bump < 10000:
                # Đang đánh số: nhảy sang số kế tiếp còn trống, không thêm ngoặc.
                bump += 1
                final = compute_stem(orig_stem, index, item.mtime, opts,
                                     number=base_number + bump * opts.num_step) + ext
            else:
                # Không đánh số: thêm "-2", "-3"... (không dùng ngoặc).
                final = f"{base}-{counter}{ext}"
                counter += 1

        item.new_name = final
        used.add((tdir, final.lower()))
        if _in_place(item) and final == item.old_name:
            item.status = "unchanged"
            item.message = "Tên không đổi"
        elif dup:
            item.status = "renamed_dup"
            item.message = "Trùng tên, đã đổi sang tên khác để tránh ghi đè"
        else:
            item.status = "ok"
            item.message = "Sẵn sàng"

    return items


def _in_place(item: PlanItem) -> bool:
    return _norm(item.target_dir) == _norm(os.path.dirname(item.src_path))


# ---------------------------------------------------------------- thực thi

def execute_plan(plan: list[PlanItem], dest_folder: str, copy_mode: bool,
                 src_folder: str,
                 progress: Callable[[int, int], None] | None = None,
                 cancel: Callable[[], bool] | None = None) -> list[ResultItem]:
    """Thực hiện kế hoạch.

    - File đổi tên tại chỗ: đổi qua tên tạm trước, nên các hoán đổi vòng tròn (a->b, b->a) an toàn.
    - File xuất sang thư mục khác: sao chép (copy_mode=True) hoặc di chuyển.
    - progress(đã_xong, tổng) được gọi sau mỗi file; cancel() trả True để dừng sớm.
    - File bị bỏ chọn (enabled=False) được bỏ qua.
    """
    results: list[ResultItem] = []
    todo: list[PlanItem] = []
    for item in plan:
        if item.status == "error":
            results.append(ResultItem(item.old_name, item.new_name, False, item.message,
                                      item.src_path, item.dst_path))
        elif not item.enabled:
            continue
        elif item.status == "unchanged":
            results.append(ResultItem(item.old_name, item.new_name, True,
                                      "Bỏ qua (tên không đổi)", item.src_path, item.dst_path))
        else:
            todo.append(item)

    total = len(todo)
    done = 0

    def tick():
        nonlocal done
        done += 1
        if progress:
            progress(done, total)

    def cancelled() -> bool:
        return bool(cancel and cancel())

    in_place = [i for i in todo if _in_place(i)]
    others = [i for i in todo if not _in_place(i)]

    # Đổi tên tại chỗ qua tên tạm (hai pha).
    def report(index: int, ok: bool, message: str) -> None:
        item = in_place[index]
        results.append(ResultItem(item.old_name, item.new_name, ok, message,
                                  item.src_path, item.dst_path, "rename" if ok else ""))
        tick()

    move_in_two_phases([(i.src_path, i.dst_path) for i in in_place], report, cancelled)

    # Sao chép hoặc di chuyển sang thư mục khác.
    for item in others:
        if cancelled():
            results.append(ResultItem(item.old_name, item.new_name, False, "Đã hủy",
                                      item.src_path, item.dst_path))
            tick()
            continue
        try:
            os.makedirs(item.target_dir, exist_ok=True)
            if os.path.exists(item.dst_path):
                raise FileExistsError("Tệp đích đã tồn tại")
            if copy_mode:
                shutil.copy2(item.src_path, item.dst_path)
                action = "copy"
            else:
                shutil.move(item.src_path, item.dst_path)
                action = "move"
            results.append(ResultItem(item.old_name, item.new_name, True, "Thành công",
                                      item.src_path, item.dst_path, action))
        except OSError as exc:
            results.append(ResultItem(item.old_name, item.new_name, False, str(exc),
                                      item.src_path, item.dst_path))
        tick()

    return results


def move_in_two_phases(pairs: list[tuple[str, str]],
                       report: Callable[[int, bool, str], None],
                       cancel: Callable[[], bool] | None = None) -> None:
    """Đổi tên một nhóm file (nguồn, đích) qua tên tạm, nên hoán đổi và dịch số đều an toàn.

    Không file nào được phép bị kẹt ở tên tạm: file có tên đích đang bị một file đứng yên
    giữ (bỏ chọn, đang mở, lỗi...) sẽ bị loại TRƯỚC khi file khác chiếm tên cũ của nó.
    report(vị_trí, thành_công, thông_báo) được gọi đúng một lần cho mỗi cặp.
    """
    taken_message = "Đã có file mang tên đích (hoặc file giữ tên đó không đổi được)"
    moving = set(range(len(pairs)))

    def drop(index: int, message: str) -> None:
        moving.discard(index)
        report(index, False, message)

    changed = True
    while changed:
        changed = False
        sources = {_norm(pairs[i][0]) for i in moving}
        for i in sorted(moving):
            src, dst = pairs[i]
            if not os.path.exists(src):
                drop(i, "Không còn file nguồn")
                changed = True
            elif os.path.exists(dst) and _norm(dst) not in sources:
                drop(i, taken_message)
                changed = True

    # Pha 1: đổi sang tên tạm. Hủy ở pha này thì trả lại tất cả.
    temps: dict[int, str] = {}
    stopped = False
    for i in sorted(moving):
        stopped = stopped or bool(cancel and cancel())
        if stopped:
            break
        src = pairs[i][0]
        tmp = os.path.join(os.path.dirname(src), f".__rn_{uuid.uuid4().hex}.tmp")
        try:
            os.rename(src, tmp)
            temps[i] = tmp
        except OSError as exc:
            drop(i, str(exc))
    if stopped:
        for i in sorted(moving):
            message = "Đã hủy"
            if i in temps:
                message = _restored_message(temps[i], pairs[i][0], message)
            drop(i, message)
        return

    # Nếu có file không rời được tên cũ, các file định chiếm tên đó cũng phải quay về.
    changed = True
    while changed:
        changed = False
        for i in sorted(moving):
            src, dst = pairs[i]
            if os.path.exists(dst):
                drop(i, _restored_message(temps[i], src, taken_message))
                changed = True

    # Pha 2: tên tạm -> tên đích. Khi các file nối đuôi nhau (a->b, b->c) thì phải làm trọn.
    sources = {i: _norm(pairs[i][0]) for i in moving}
    all_sources = set(sources.values())
    chained = any(_norm(pairs[i][1]) in all_sources - {sources[i]} for i in moving)
    for i in sorted(moving):
        src, dst = pairs[i]
        if not chained and cancel and cancel():
            report(i, False, _restored_message(temps[i], src, "Đã hủy"))
            continue
        try:
            if os.path.exists(dst):
                raise FileExistsError("Tệp đích đã tồn tại")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(temps[i], dst)
        except OSError as exc:
            report(i, False, _restored_message(temps[i], src, str(exc)))
            continue
        report(i, True, "Thành công")


def _restored_message(tmp: str, original: str, message: str) -> str:
    """Trả file từ tên tạm về tên gốc. Nếu tên gốc đã bị chiếm thì dùng tên nhìn thấy được."""
    stem, ext = os.path.splitext(original)
    candidates = [original, f"{stem} (khôi phục){ext}"]
    candidates += [f"{stem} (khôi phục {n}){ext}" for n in range(2, 100)]
    for path in candidates:
        if os.path.exists(path):
            continue
        try:
            os.rename(tmp, path)
        except OSError:
            continue
        return message if path == original else f"{message}. File được giữ tại: {path}"
    return f"{message}. File đang nằm tại: {tmp}"


# ---------------------------------------------------------------- kiểm tra quy chuẩn

def audit_name(name: str, checks: Iterable[str], max_len: int = 60) -> list[str]:
    """Trả về danh sách vấn đề của một tên file (không tính đuôi)."""
    checks = set(checks)
    stem = os.path.splitext(name)[0]
    issues: list[str] = []
    if "space" in checks and " " in stem:
        issues.append("Có khoảng trắng")
    if "diacritics" in checks and remove_diacritics(stem) != stem:
        issues.append("Có dấu tiếng Việt")
    if "uppercase" in checks and stem != stem.lower():
        issues.append("Có chữ hoa")
    if "unsafe" in checks and any(not (c.isalnum() or c in "_- .") for c in stem):
        issues.append("Có ký tự không nên dùng")
    if "edge" in checks and (stem != stem.strip() or stem.endswith(".") or stem.startswith(".")):
        issues.append("Bắt đầu/kết thúc bằng khoảng trắng hoặc dấu chấm")
    if "length" in checks and max_len > 0 and len(stem) > max_len:
        issues.append(f"Dài {len(stem)} ký tự (tối đa {max_len})")
    return issues


def audit_folder(folder: str, checks: Iterable[str], max_len: int = 60,
                 recursive: bool = False, extensions: Iterable[str] = ()):
    """Quét thư mục. Trả về (tổng số file, danh sách (đường_dẫn, tên, vấn_đề))."""
    files = list_files(folder, extensions, recursive, "name")
    bad = []
    for path in files:
        name = os.path.basename(path)
        issues = audit_name(name, checks, max_len)
        if issues:
            bad.append((path, name, issues))
    return len(files), bad


# ---------------------------------------------------------------- nhật ký chữ

def write_log(log_dir: str, src_folder: str, dest_folder: str, opts: Options,
              copy_mode: bool, results: list[ResultItem]) -> str:
    """Ghi nhật ký dạng chữ cho một lần đổi tên. Trả về đường dẫn file."""
    os.makedirs(log_dir, exist_ok=True)
    now = _dt.datetime.now()
    name = now.strftime("doi_ten_%Y%m%d_%H%M%S_%f.txt")
    path = os.path.join(log_dir, name)

    ok = sum(1 for r in results if r.ok)
    fail = len(results) - ok
    how = "Sao chép (giữ file gốc)" if copy_mode else "Di chuyển / đổi tên"
    if copy_mode and any(r.action == "rename" for r in results):
        how = "Đổi tên trực tiếp với file nằm sẵn trong thư mục đích; file khác được sao chép"
    lines = [
        "NHẬT KÝ ĐỔI TÊN FILE HÀNG LOẠT",
        f"Thời gian      : {now.strftime('%d/%m/%Y %H:%M:%S')}",
        f"Thư mục nguồn  : {src_folder}",
        f"Thư mục đích   : {dest_folder}",
        f"Chế độ         : {MODES.get(opts.mode, opts.mode)}",
        f"Cách thực hiện : {how}",
        f"Tổng số file   : {len(results)}  |  Thành công: {ok}  |  Lỗi: {fail}",
        "-" * 70,
    ]
    for r in results:
        status = "OK  " if r.ok else "LỖI "
        lines.append(f"[{status}] {r.old_name}  ->  {r.new_name}   ({r.message})")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path
