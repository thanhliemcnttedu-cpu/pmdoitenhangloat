"""Phần dùng chung của trình cài đặt và trình gỡ cài đặt."""

from __future__ import annotations

import os
import sys
import winreg

from PySide6.QtCore import QFile, QFileInfo, QStandardPaths
from PySide6.QtGui import QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import QApplication

APP_NAME = "Đổi tên và cắt ảnh"
APP_FOLDER = "DoiTenVaCatAnh"
APP_EXE = "DoiTenVaCatAnh.exe"
UNINSTALL_EXE = "Uninstall.exe"
# Những thứ trình cài đặt đặt vào thư mục cài; trình gỡ chỉ xóa đúng các mục này.
INSTALLED_ITEMS = ("_internal", APP_EXE, UNINSTALL_EXE)
REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\DoiTenVaCatAnh"

RES_DIR = getattr(sys, "_MEIPASS", os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def default_install_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Programs", APP_FOLDER)


def previous_install_dir() -> str:
    """Thư mục của lần cài trước (nếu có) để bản mới cài đè đúng chỗ."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY) as key:
            path = winreg.QueryValueEx(key, "InstallLocation")[0]
            return path if os.path.isdir(path) else ""
    except OSError:
        return ""


def shortcut_paths() -> dict[str, str]:
    loc = QStandardPaths.StandardLocation
    return {
        "desktop": os.path.join(QStandardPaths.writableLocation(loc.DesktopLocation), APP_NAME + ".lnk"),
        "startmenu": os.path.join(QStandardPaths.writableLocation(loc.ApplicationsLocation), APP_NAME + ".lnk"),
    }


def make_shortcut(link: str, target: str) -> None:
    os.makedirs(os.path.dirname(link), exist_ok=True)
    if os.path.lexists(link):
        os.remove(link)
    if not QFile.link(target, link):
        raise OSError(f"Không tạo được lối tắt: {link}")


def remove_shortcut_to(link: str, app_dir: str) -> None:
    """Chỉ xóa lối tắt nếu nó trỏ vào thư mục cài của mình (không đụng lối tắt của bản khác)."""
    if not os.path.lexists(link):
        return
    target = os.path.normcase(os.path.normpath(QFileInfo(link).symLinkTarget()))
    if target.startswith(os.path.normcase(os.path.normpath(app_dir)) + os.sep):
        os.remove(link)


def app_is_running(app_dir: str) -> bool:
    """File exe đang chạy thì Windows không cho mở để ghi."""
    exe = os.path.join(app_dir, APP_EXE)
    if not os.path.isfile(exe):
        return False
    try:
        with open(exe, "r+b"):
            return False
    except OSError:
        return True


def setup_qt_app(argv: list[str]) -> QApplication:
    """QApplication với phông và kiểu giao diện giống phần mềm chính."""
    from theme import build_style
    app = QApplication(argv)
    app.setStyle("Fusion")
    font_dir = os.path.join(RES_DIR, "fonts")
    if os.path.isdir(font_dir):
        for name in sorted(os.listdir(font_dir)):
            QFontDatabase.addApplicationFont(os.path.join(font_dir, name))
    family = "Be Vietnam Pro" if "Be Vietnam Pro" in QFontDatabase.families() else "Segoe UI"
    font = QFont(family, 10)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    app.setStyleSheet(build_style(False))
    icon = os.path.join(RES_DIR, "assets", "icon.ico")
    if os.path.isfile(icon):
        app.setWindowIcon(QIcon(icon))
    return app
