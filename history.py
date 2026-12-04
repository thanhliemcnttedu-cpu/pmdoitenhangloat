"""Nhật ký JSON và hoàn tác.

Mỗi lần đổi tên lưu một file JSON trong thư mục logs/. Nhờ đó có thể:
- liệt kê lịch sử các lần đổi tên;
- hoàn tác lần đổi gần nhất: đưa file đã di chuyển/đổi tên về vị trí cũ,
  và (khi được xác nhận) xóa các bản sao đã tạo.
"""

from __future__ import annotations

import datetime as _dt
import filecmp
import glob
import json
import os
import uuid

from renamer import ResultItem, move_in_two_phases

PREFIX = "doi_ten_"


def save_run(log_dir: str, src: str, dest: str, opts_dict: dict, copy_mode: bool,
             results: list[ResultItem]) -> str:
    """Lưu một lần đổi tên thành JSON. Trả về đường dẫn file."""
    os.makedirs(log_dir, exist_ok=True)
    now = _dt.datetime.now()
    run_id = f"{now.strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:6]}"
    path = os.path.join(log_dir, f"{PREFIX}{run_id}.json")
    data = {
        "id": run_id,
        "time": now.isoformat(timespec="seconds"),
        "source": src,
        "dest": dest,
        "mode": opts_dict.get("mode", ""),
        "copy_mode": copy_mode,
        "total": len(results),
        "ok": sum(1 for r in results if r.ok),
        "undone": False,
        "items": [
            {
                "old_name": r.old_name,
                "new_name": r.new_name,
                "ok": r.ok,
                "message": r.message,
                "src": r.src_path,
                "dst": r.dst_path,
                "action": r.action,
            }
            for r in results
        ],
    }
    _write_json(path, data)
    return path


def _write_json(path: str, data: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_run(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def list_runs(log_dir: str) -> list[dict]:
    """Danh sách tóm tắt các lần đổi tên, mới nhất trước."""
    runs = []
    for path in glob.glob(os.path.join(log_dir, f"{PREFIX}*.json")):
        try:
            data = load_run(path)
        except (OSError, ValueError):
            continue  # file hỏng: bỏ qua
        copies = sum(1 for it in data.get("items", []) if it.get("ok") and it.get("action") == "copy")
        runs.append({
            "path": path,
            "id": data.get("id", ""),
            "time": data.get("time", ""),
            "source": data.get("source", ""),
            "dest": data.get("dest", ""),
            "total": data.get("total", 0),
            "ok": data.get("ok", 0),
            "copies": copies,
            "undone": bool(data.get("undone", False)),
        })
    runs.sort(key=lambda r: r["time"], reverse=True)
    return runs


def undo_run(path: str, include_copies: bool = False) -> dict:
    """Hoàn tác một lần đổi tên.

    - File đã đổi tên / di chuyển: trả về vị trí cũ (bỏ qua nếu vị trí cũ đã có file khác).
    - Bản sao: chỉ xóa khi include_copies=True (người dùng đã xác nhận).
    Trả về báo cáo: {"restored", "removed", "problems"}.
    """
    data = load_run(path)
    if data.get("undone"):
        raise ValueError("Lần đổi tên này đã được hoàn tác")

    restored = 0
    removed = 0
    retry = False             # còn file có thể hoàn tác ở lần sau
    kept: list[str] = []      # bản sao được giữ lại theo lựa chọn của người dùng (không phải lỗi)
    problems: list[str] = []  # lỗi thật sự: không hoàn tác được
    todo = [it for it in reversed(data.get("items", [])) if it.get("ok") and not it.get("undone")]

    moves = [it for it in todo if it.get("action") in ("rename", "move")]

    def report(index: int, ok: bool, message: str) -> None:
        nonlocal restored, retry
        it = moves[index]
        if ok:
            it["undone"] = True
            restored += 1
        elif not os.path.exists(it.get("dst", "")):
            problems.append(f"Không còn ở vị trí mới ({message}): {it.get('dst', '')}")
        else:
            retry = True
            problems.append(f"{message}, không hoàn tác: {it.get('src', '')}")

    # Đưa về cùng lúc qua tên tạm: đổi hoa/thường, dịch số, hoán đổi đều hoàn tác được.
    move_in_two_phases([(it.get("dst", ""), it.get("src", "")) for it in moves], report)

    for it in todo:
        if it.get("action") != "copy":
            continue
        src, dst = it.get("src", ""), it.get("dst", "")
        if not include_copies:
            kept.append(dst)
            continue
        if not os.path.exists(dst):
            continue
        try:
            # chỉ xóa khi nội dung còn y hệt file gốc: xóa xong không mất gì
            if not (os.path.isfile(src) and filecmp.cmp(src, dst, shallow=False)):
                problems.append(f"Giữ lại vì file gốc không còn hoặc nội dung đã khác: {dst}")
                continue
            os.remove(dst)
            it["undone"] = True
            removed += 1
        except OSError as exc:
            retry = True
            problems.append(f"{dst}: {exc}")

    data["undone"] = not retry
    data["undone_at"] = _dt.datetime.now().isoformat(timespec="seconds")
    data["undo_report"] = {"restored": restored, "removed": removed, "kept": len(kept),
                           "problems": len(problems)}
    _write_json(path, data)
    return {"restored": restored, "removed": removed, "kept": kept, "problems": problems}
