# -*- mode: python ; coding: utf-8 -*-
# Build:  python -m PyInstaller installer/app.spec --noconfirm
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

INST = os.path.join(ROOT, "installer")
EXCLUDES = ["tkinter", "unittest", "pydoc", "PIL",
            "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
            "PySide6.QtOpenGL", "PySide6.QtDBus"]
# Bỏ phần Qt không dùng tới để bộ cài nhẹ hơn (app chỉ dùng QtCore/QtGui/QtWidgets + ảnh).
_DROP = ("opengl32sw.dll", "qt6pdf.dll", "qt6network.dll", "qt6qml", "qt6quick",
         "qt6opengl.dll", "qt6virtualkeyboard", "qpdf.dll", "qtuiotouchplugin",
         "qnetworklistmanager", "qtvirtualkeyboardplugin", "qoffscreen.dll", "qminimal.dll",
         "qdirect2d.dll", "qcertonlybackend", "qopensslbackend", "qschannelbackend",
         "opencv_videoio_ffmpeg")       # phần đọc video của OpenCV (39 MB), app không dùng


def slim(an):
    an.binaries = [b for b in an.binaries if not any(k in b[0].lower() for k in _DROP)]
    # Chỉ giữ bản dịch Qt tiếng Anh (app tự có giao diện tiếng Việt)
    an.datas = [d for d in an.datas
                if "translations" not in d[0].replace("\\", "/").lower().split("/")]
    return an


a = slim(Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    datas=[
        (os.path.join(ROOT, "fonts", "*.ttf"), "fonts"),
        (os.path.join(ROOT, "assets", "*.png"), "assets"),
        (os.path.join(ROOT, "assets", "*.ico"), "assets"),
        (os.path.join(ROOT, "assets", "*.svg"), "assets"),
        (os.path.join(ROOT, "assets", "models", "*.onnx"), os.path.join("assets", "models")),   # mô hình tìm khuôn mặt
    ],
    hiddenimports=["cv2", "numpy"],        # vision.py nạp OpenCV trong try/except nên phải khai báo rõ
    excludes=EXCLUDES,
    noarchive=False,
))
# Trình gỡ cài đặt: exe thứ hai, dùng chung thư mục _internal với phần mềm
u = slim(Analysis([os.path.join(INST, "uninstall_app.py")], pathex=[ROOT, INST], excludes=EXCLUDES))

pyz = PYZ(a.pure)
upyz = PYZ(u.pure)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="DoiTenVaCatAnh",
    console=False,
    icon=os.path.join(ROOT, "assets", "icon.ico"),
    version=os.path.join(ROOT, "installer", "version_info.txt"),
    upx=False,
)
uexe = EXE(
    upyz, u.scripts, [],
    exclude_binaries=True,
    name="Uninstall",
    console=False,
    icon=os.path.join(ROOT, "assets", "icon.ico"),
    upx=False,
)

coll = COLLECT(exe, uexe, a.binaries, a.datas, u.binaries, u.datas, upx=False, name="DoiTenVaCatAnh")
