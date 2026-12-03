"""Trình gỡ cài đặt, nằm cạnh phần mềm sau khi cài ({thư mục cài}\\Uninstall.exe).

Chỉ xóa những gì trình cài đặt đã đặt vào; dữ liệu người dùng trong AppData được giữ lại.
Gỡ im lặng:  Uninstall.exe --silent
"""

from __future__ import annotations

import os
import subprocess
import sys
import winreg

from PySide6.QtWidgets import QApplication, QMessageBox

import setup_common as sc


def unregister(app_dir: str) -> None:
    """Xóa lối tắt và mục gỡ cài đặt trong Windows."""
    for link in sc.shortcut_paths().values():
        sc.remove_shortcut_to(link, app_dir)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sc.REG_KEY)
    except OSError:
        pass


def remove_files_after_exit(app_dir: str) -> None:
    """Trình gỡ chạy từ chính thư mục cần xóa, nên giao việc xóa cho cmd sau khi mình thoát.

    Gọi hàm này ngay trước khi thoát.
    """
    parts = ["ping -n 3 127.0.0.1 >nul"]
    for item in sc.INSTALLED_ITEMS:
        path = os.path.join(app_dir, item)
        parts.append(f'rmdir /s /q "{path}"' if item == "_internal" else f'del /f /q "{path}"')
    parts.append(f'rmdir "{app_dir}"')          # chỉ xóa thư mục nếu đã trống
    subprocess.Popen("cmd /c " + " & ".join(parts), cwd=os.environ.get("TEMP", "C:\\"),
                     creationflags=0x08000000, close_fds=True)  # CREATE_NO_WINDOW


def main() -> int:
    if not getattr(sys, "frozen", False):
        sys.stderr.write("Trình gỡ chỉ chạy từ bản đã cài.\n")
        return 2
    app_dir = os.path.dirname(os.path.abspath(sys.executable))
    if "--silent" in sys.argv[1:]:
        app = QApplication(sys.argv)  # noqa: F841 – QStandardPaths cần QApplication
        if sc.app_is_running(app_dir):
            return 1
        unregister(app_dir)
        remove_files_after_exit(app_dir)
        return 0

    app = sc.setup_qt_app(sys.argv)  # noqa: F841
    box = QMessageBox()
    box.setWindowTitle(f"Gỡ cài đặt {sc.APP_NAME}")
    box.setIcon(QMessageBox.Icon.Question)
    box.setText(f"Gỡ {sc.APP_NAME} khỏi máy tính này?")
    box.setInformativeText("Nhật ký đổi tên, cài đặt và các mẫu bạn đã lưu vẫn được giữ lại.")
    btn_ok = box.addButton("Gỡ cài đặt", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Hủy", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is not btn_ok:
        return 0
    if sc.app_is_running(app_dir):
        QMessageBox.information(None, "Phần mềm đang chạy",
                                f"{sc.APP_NAME} đang mở. Hãy đóng phần mềm rồi gỡ lại.")
        return 1
    unregister(app_dir)
    QMessageBox.information(None, "Đã gỡ xong", f"Đã gỡ {sc.APP_NAME} khỏi máy tính của bạn.")
    remove_files_after_exit(app_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
