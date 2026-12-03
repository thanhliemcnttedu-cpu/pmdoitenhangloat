"""Luồng chỉnh sáng theo TỪNG ẢNH: chỉnh một ảnh mẫu, sao chép, dán cho các ảnh đã chọn, rồi lưu.

- Mỗi ảnh có bộ chỉnh riêng (overrides). Ảnh chưa chỉnh thì không bị đổi màu khi lưu.
- Thẻ chỉnh (AdjustPanel) luôn hiển thị bộ chỉnh của ảnh đang chọn.
- Sao chép: lấy bộ chỉnh của ảnh đang chọn vào bộ nhớ đệm (dùng chung giữa các trang).
- Dán: ghi bộ chỉnh đã sao chép cho các ảnh đang được tích chọn.
- Lưu ảnh: mỗi ảnh được xuất với đúng bộ chỉnh của nó.
"""

from __future__ import annotations

from adjust import AdjustParams, params_from_dict, params_to_dict

# Bộ nhớ đệm chung giữa các trang (sao chép ở trang này, dán ở trang khác vẫn được).
_CLIPBOARD: dict | None = None


class AdjustFlow:
    def __init__(self, panel, settings=None, key: str = "adjust_overrides"):
        self.panel = panel
        self._settings = settings
        self._key = key
        self.overrides: dict[str, dict] = {}
        self._load()

    # ------------------------------------------------------------ lưu/đọc
    def _load(self):
        if self._settings is None:
            return
        raw = self._settings.get(self._key, {})
        if isinstance(raw, dict):
            self.overrides = {p: dict(v) for p, v in raw.items() if isinstance(v, dict)}

    def save(self):
        if self._settings is None:
            return
        self._settings.set(self._key, self.overrides)

    # ------------------------------------------------------------ truy vấn
    def has(self, path: str) -> bool:
        return path in self.overrides

    def adjust_map(self, files: list[str]) -> dict[str, dict]:
        """Bộ chỉnh cho từng file sẽ xuất (chỉ các ảnh có chỉnh)."""
        return {f: dict(self.overrides[f]) for f in files if f in self.overrides}

    # ------------------------------------------------------------ sự kiện
    def on_selection(self, path: str | None):
        """Ảnh đang chọn đổi: thẻ hiển thị đúng bộ chỉnh của ảnh đó (không ghi lại)."""
        p = params_from_dict(self.overrides.get(path)) if path in self.overrides else AdjustParams()
        self.panel.set_params(p)

    def on_edit(self, path: str | None):
        """Người dùng vừa chỉnh thẻ: ghi bộ chỉnh cho ảnh đang chọn."""
        if not path:
            return
        p = self.panel.params()
        if p.is_identity():
            self.overrides.pop(path, None)
        else:
            self.overrides[path] = params_to_dict(p)
        self.save()

    def copy(self, path: str | None) -> bool:
        """Sao chép bộ chỉnh của ảnh đang chọn. Trả về False nếu ảnh chưa có chỉnh nào."""
        global _CLIPBOARD
        if path and path in self.overrides:
            _CLIPBOARD = dict(self.overrides[path])
        else:
            _CLIPBOARD = params_to_dict(self.panel.params())
        return not AdjustParams(**{k: v for k, v in _CLIPBOARD.items()}).is_identity()

    def has_clipboard(self) -> bool:
        return _CLIPBOARD is not None

    def paste(self, paths: list[str]) -> int:
        """Dán bộ chỉnh đã sao chép cho các ảnh được chọn. Trả về số ảnh đã dán."""
        if _CLIPBOARD is None:
            return 0
        p = params_from_dict(_CLIPBOARD)
        n = 0
        for path in paths:
            if p.is_identity():
                self.overrides.pop(path, None)
            else:
                self.overrides[path] = dict(_CLIPBOARD)
            n += 1
        self.save()
        return n

    def clear(self, path: str | None) -> bool:
        if path and path in self.overrides:
            del self.overrides[path]
            self.save()
            return True
        return False

    def clear_all(self):
        self.overrides.clear()
        self.save()
