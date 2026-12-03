"""Nén dist/DoiTenVaCatAnh thành build/payload.zip để nhúng vào Setup.exe.

Chạy sau khi PyInstaller build xong phần mềm (installer/app.spec).
"""
import json
import os
import re
import shutil
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "dist", "DoiTenVaCatAnh")
OUT = os.path.join(ROOT, "build")


def main():
    with open(os.path.join(ROOT, "main.py"), encoding="utf-8") as fh:
        version = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', fh.read(), re.M).group(1)
    os.makedirs(OUT, exist_ok=True)
    total = count = 0
    with zipfile.ZipFile(os.path.join(OUT, "payload.zip"), "w", zipfile.ZIP_LZMA) as zf:
        for folder, _, files in os.walk(SRC):
            for name in files:
                path = os.path.join(folder, name)
                zf.write(path, os.path.relpath(path, SRC))
                total += os.path.getsize(path)
                count += 1
    with open(os.path.join(OUT, "setup_meta.json"), "w", encoding="utf-8") as fh:
        json.dump({"version": version, "bytes": total, "files": count}, fh)
    shutil.copyfile(os.path.join(ROOT, "assets", "installer", "wizard_250.bmp"),
                    os.path.join(OUT, "wizard_side.bmp"))
    size = os.path.getsize(os.path.join(OUT, "payload.zip"))
    print(f"payload.zip: {count} tep, {total / 1e6:.1f} MB -> {size / 1e6:.1f} MB, phien ban {version}")


if __name__ == "__main__":
    main()
