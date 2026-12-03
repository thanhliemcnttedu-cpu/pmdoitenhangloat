# -*- mode: python ; coding: utf-8 -*-
# Đóng trình cài đặt thành MỘT file:  python -m PyInstaller installer/setup.spec --noconfirm
# Cần chạy trước: installer/app.spec (build phần mềm) rồi installer/build_payload.py.
import json
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
INST = os.path.join(ROOT, "installer")
BUILD = os.path.join(ROOT, "build")
with open(os.path.join(BUILD, "setup_meta.json"), encoding="utf-8") as fh:
    VERSION = json.load(fh)["version"]

_DROP = ("opengl32sw.dll", "qt6pdf.dll", "qt6network.dll", "qt6qml", "qt6quick",
         "qt6opengl.dll", "qt6virtualkeyboard", "qpdf.dll", "qtuiotouchplugin",
         "qnetworklistmanager", "qtvirtualkeyboardplugin", "qoffscreen.dll", "qminimal.dll",
         "qdirect2d.dll", "qcertonlybackend", "qopensslbackend", "qschannelbackend",
         "qgif.dll", "qicns.dll", "qjpeg.dll", "qtga.dll", "qtiff.dll", "qwbmp.dll", "qwebp.dll",
         "libcrypto", "_hashlib")

a = Analysis(
    [os.path.join(INST, "setup_app.py")],
    pathex=[ROOT, INST],
    datas=[
        (os.path.join(BUILD, "payload.zip"), "."),
        (os.path.join(BUILD, "setup_meta.json"), "."),
        (os.path.join(BUILD, "wizard_side.bmp"), "."),
        (os.path.join(ROOT, "fonts", "*.ttf"), "fonts"),
        (os.path.join(ROOT, "assets", "icon.ico"), "assets"),
        (os.path.join(ROOT, "assets", "check.png"), "assets"),
    ],
    excludes=["tkinter", "unittest", "pydoc", "PIL", "numpy",
              "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
              "PySide6.QtOpenGL", "PySide6.QtDBus"],
)
a.binaries = [b for b in a.binaries if not any(k in b[0].lower() for k in _DROP)]
a.datas = [d for d in a.datas if "translations" not in d[0].replace("\\", "/").lower().split("/")]

pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name=f"Setup-DoiTenVaCatAnh-{VERSION}",
    console=False,
    icon=os.path.join(ROOT, "assets", "icon.ico"),
    upx=False,
    runtime_tmpdir=None,
)
