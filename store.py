"""Lưu hồ sơ quy chuẩn đặt tên và cài đặt người dùng (file JSON cạnh chương trình)."""

from __future__ import annotations

import json
import os
import shutil

# Các hồ sơ có sẵn. Chỉ ghi các khóa cần thay đổi so với mặc định.
PRESETS: dict[str, dict] = {
    "Chuẩn snake_case (chữ thường, _)": {
        "mode": "case", "case_mode": "lower", "remove_diacritics": True,
        "space_mode": "underscore",
    },
    "Chuẩn kebab-case (chữ thường, -)": {
        "mode": "case", "case_mode": "lower", "remove_diacritics": True,
        "space_mode": "dash",
    },
    "Ngày trước tên (YYYY-MM-DD_tên)": {
        "mode": "template", "template": "{ngay}_{ten}", "remove_diacritics": True,
        "space_mode": "underscore",
    },
    "Đánh số ảnh (Anh_001)": {
        "mode": "replace_all", "new_name": "Anh", "numbering": True, "num_pad": 3,
        "num_sep": "_", "remove_diacritics": True, "space_mode": "underscore",
    },
    "Chỉ bỏ dấu và khoảng trắng": {
        "mode": "case", "case_mode": "none", "remove_diacritics": True,
        "space_mode": "underscore",
    },
}


class JsonStore:
    def __init__(self, path: str):
        self.path = path

    def read(self, default):
        try:
            with open(self.path, encoding="utf-8-sig") as fh:     # chấp nhận file có BOM (sửa bằng Notepad)
                return json.load(fh)
        except OSError:
            return default
        except ValueError:
            try:                    # file hỏng: giữ lại một bản trước khi lần lưu sau ghi đè
                shutil.copyfile(self.path, self.path + ".bak")
            except OSError:
                pass
            return default

    def write(self, data) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)


class ProfileStore(JsonStore):
    """Hồ sơ do người dùng tự lưu. Hồ sơ có sẵn nằm trong PRESETS."""

    def __init__(self, path: str):
        super().__init__(path)
        data = self.read({})
        self.custom: dict[str, dict] = data if isinstance(data, dict) else {}

    def names(self) -> list[str]:
        return list(PRESETS) + list(self.custom)

    def is_custom(self, name: str) -> bool:
        return name in self.custom

    def get(self, name: str) -> dict:
        if name in self.custom:
            return dict(self.custom[name])
        return dict(PRESETS.get(name, {}))

    def save(self, name: str, values: dict) -> None:
        self.custom[name] = values
        self.write(self.custom)

    def delete(self, name: str) -> bool:
        if name not in self.custom:
            return False
        del self.custom[name]
        self.write(self.custom)
        return True


class SettingsStore(JsonStore):
    MAX_RECENT = 8

    def __init__(self, path: str):
        super().__init__(path)
        data = self.read({})
        self.data: dict = data if isinstance(data, dict) else {}

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value) -> None:
        self.data[key] = value
        self._save()

    def _save(self) -> None:
        try:
            self.write(self.data)
        except OSError:
            pass                    # không lưu được thiết lập thì phần mềm vẫn chạy tiếp

    def _recent(self) -> list[str]:
        recent = self.data.get("recent")
        return [f for f in recent if isinstance(f, str)] if isinstance(recent, list) else []

    def recent_folders(self) -> list[str]:
        return [f for f in self._recent() if os.path.isdir(f)]

    def add_recent(self, folder: str) -> None:
        folder = os.path.abspath(folder)
        recent = [f for f in self._recent() if f != folder]
        recent.insert(0, folder)
        self.data["recent"] = recent[: self.MAX_RECENT]
        self._save()
