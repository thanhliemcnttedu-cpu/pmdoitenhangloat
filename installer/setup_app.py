"""Trình cài đặt "Đổi tên và cắt ảnh" (PySide6), đóng thành một file Setup.exe.

Chạy thử từ mã nguồn:  python installer/setup_app.py   (cần build/payload.zip, xem build_payload.py)
Cài im lặng:           Setup.exe --silent [--dir <thư mục>] [--no-desktop] [--no-startmenu]
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import winreg
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if not getattr(sys, "frozen", False):
    sys.path.insert(0, ROOT)

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QProgressBar, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

import setup_common as sc

if getattr(sys, "frozen", False):
    PAYLOAD = os.path.join(sc.RES_DIR, "payload.zip")
    META = os.path.join(sc.RES_DIR, "setup_meta.json")
    SIDE_IMAGE = os.path.join(sc.RES_DIR, "wizard_side.bmp")
else:
    PAYLOAD = os.path.join(ROOT, "build", "payload.zip")
    META = os.path.join(ROOT, "build", "setup_meta.json")
    SIDE_IMAGE = os.path.join(ROOT, "assets", "installer", "wizard_250.bmp")

with open(META, encoding="utf-8") as _fh:
    _meta = json.load(_fh)
VERSION: str = _meta["version"]
SIZE_MB: int = round(_meta["bytes"] / 1024 / 1024)

W, H, SIDE_W = 880, 540, 282


def install(target: str, desktop: bool, startmenu: bool, progress=None) -> None:
    """Chép phần mềm vào `target`, tạo lối tắt và ghi mục gỡ cài đặt. Lỗi thì ném OSError."""
    if sc.app_is_running(target):
        raise OSError(f"{sc.APP_NAME} đang chạy. Hãy đóng phần mềm rồi cài lại.")
    os.makedirs(target, exist_ok=True)
    old_internal = os.path.join(target, "_internal")
    ours = any(os.path.isfile(os.path.join(target, n)) for n in (sc.APP_EXE, sc.UNINSTALL_EXE))
    if ours and os.path.isdir(old_internal):  # cài đè lên bản của mình: dọn thư viện cũ để không lẫn tệp
        shutil.rmtree(old_internal)
    with zipfile.ZipFile(PAYLOAD) as zf:
        names = zf.namelist()
        for i, name in enumerate(names, 1):
            zf.extract(name, target)
            if progress:
                progress(i, len(names), name)

    exe = os.path.join(target, sc.APP_EXE)
    links = sc.shortcut_paths()
    for key, wanted in (("desktop", desktop), ("startmenu", startmenu)):
        if wanted:
            sc.make_shortcut(links[key], exe)
        else:
            sc.remove_shortcut_to(links[key], target)

    uninstaller = os.path.join(target, sc.UNINSTALL_EXE)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, sc.REG_KEY) as key:
        for name, value in (("DisplayName", sc.APP_NAME), ("DisplayVersion", VERSION),
                            ("DisplayIcon", exe), ("InstallLocation", target),
                            ("UninstallString", f'"{uninstaller}"'),
                            ("QuietUninstallString", f'"{uninstaller}" --silent')):
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        for name, value in (("EstimatedSize", _meta["bytes"] // 1024), ("NoModify", 1), ("NoRepair", 1)):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)


class InstallWorker(QThread):
    progress = Signal(int, int, str)
    failed = Signal(str)

    def __init__(self, target: str, desktop: bool, startmenu: bool):
        super().__init__()
        self.args = (target, desktop, startmenu)

    def run(self):
        try:
            install(*self.args, progress=self.progress.emit)
        except Exception as exc:  # báo mọi lỗi lên giao diện thay vì tắt im lặng
            self.failed.emit(str(exc))


class CheckMark(QWidget):
    """Vòng tròn xanh có dấu tích ở trang Hoàn tất."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(64, 64)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#DCFCE7"))
        p.drawEllipse(0, 0, 64, 64)
        p.setBrush(QColor("#16A34A"))
        p.drawEllipse(10, 10, 44, 44)
        p.setPen(QPen(QColor("#FFFFFF"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline([_pt(22, 33), _pt(29, 40), _pt(43, 25)])


def _pt(x, y):
    from PySide6.QtCore import QPointF
    return QPointF(x, y)


def _label(text: str, role: str = "", wrap: bool = True) -> QLabel:
    lbl = QLabel(text)
    if role:
        lbl.setProperty("role", role)
    lbl.setWordWrap(wrap)
    return lbl


class SetupWindow(QWidget):
    def __init__(self):
        super().__init__(objectName="root")
        self.setWindowTitle(f"Cài đặt {sc.APP_NAME}")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowTitleHint
                            | Qt.WindowType.WindowCloseButtonHint | Qt.WindowType.WindowMinimizeButtonHint)
        self.setFixedSize(W, H)
        self.worker: InstallWorker | None = None
        self.target = sc.previous_install_dir() or sc.default_install_dir()
        self.upgrade = bool(sc.previous_install_dir())

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        side = QLabel()
        side.setFixedSize(SIDE_W, H)
        pm = QPixmap(SIDE_IMAGE)
        dpr = self.devicePixelRatioF()
        pm = pm.scaled(int(SIDE_W * dpr), int(H * dpr), Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        side.setPixmap(pm)
        row.addWidget(side)

        self.stack = QStackedWidget()
        for page in (self._page_welcome(), self._page_progress(), self._page_done(), self._page_error()):
            self.stack.addWidget(page)
        row.addWidget(self.stack, 1)

    # ------------------------------------------------------------------ các trang
    def _page(self) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(36, 34, 36, 26)
        v.setSpacing(12)
        return page, v

    def _page_welcome(self) -> QWidget:
        page, v = self._page()
        badge = _label("CẬP NHẬT" if self.upgrade else "CÀI ĐẶT", "badge", wrap=False)
        hb = QHBoxLayout()
        hb.addWidget(badge)
        hb.addStretch(1)
        v.addLayout(hb)
        v.addWidget(_label(f"Chào mừng bạn đến với\n{sc.APP_NAME}", "heroTitle"))
        intro = ("Máy đã có bản cài trước. Bấm Cập nhật để thay bằng phiên bản " + VERSION
                 + "; cài đặt và nhật ký của bạn được giữ nguyên." if self.upgrade else
                 "Chỉ một lần bấm là xong. Phần mềm chạy hoàn toàn trên máy của bạn và không cần quyền quản trị.")
        v.addWidget(_label(intro, "muted"))
        v.addSpacing(4)

        card = QFrame(objectName="card")
        c = QVBoxLayout(card)
        c.setContentsMargins(18, 16, 18, 16)
        c.setSpacing(10)
        c.addWidget(_label("Nơi cài đặt", "section"))
        prow = QHBoxLayout()
        self.dir_edit = QLineEdit(self.target, readOnly=True)
        self.dir_edit.setCursorPosition(0)
        self.btn_dir = QPushButton("Đổi…")
        self.btn_dir.clicked.connect(self._choose_dir)
        prow.addWidget(self.dir_edit, 1)
        prow.addWidget(self.btn_dir)
        c.addLayout(prow)
        self.chk_desktop = QCheckBox("Tạo lối tắt trên màn hình nền")
        self.chk_desktop.setChecked(True)
        self.chk_start = QCheckBox("Thêm vào Start Menu")
        self.chk_start.setChecked(True)
        c.addWidget(self.chk_desktop)
        c.addWidget(self.chk_start)
        v.addWidget(card)
        v.addStretch(1)

        foot = QHBoxLayout()
        foot.addWidget(_label(f"Phiên bản {VERSION} · cần khoảng {SIZE_MB} MB", "muted", wrap=False))
        foot.addStretch(1)
        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.close)
        self.btn_install = QPushButton("Cập nhật" if self.upgrade else "Cài đặt", objectName="primary")
        self.btn_install.setMinimumWidth(130)
        self.btn_install.setDefault(True)
        self.btn_install.clicked.connect(self._start)
        foot.addWidget(btn_cancel)
        foot.addWidget(self.btn_install)
        v.addLayout(foot)
        return page

    def _page_progress(self) -> QWidget:
        page, v = self._page()
        v.addStretch(1)
        v.addWidget(_label("Đang cài đặt…", "heroTitle"))
        v.addWidget(_label("Vui lòng chờ trong giây lát, đừng đóng cửa sổ này.", "muted"))
        v.addSpacing(10)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        v.addWidget(self.bar)
        self.status = _label("Đang chuẩn bị…", "muted", wrap=False)
        v.addWidget(self.status)
        v.addStretch(2)
        return page

    def _page_done(self) -> QWidget:
        page, v = self._page()
        v.addStretch(1)
        v.addWidget(CheckMark())
        v.addSpacing(6)
        v.addWidget(_label("Đã cập nhật xong" if self.upgrade else "Đã cài xong", "heroTitle"))
        self.done_text = _label("", "muted")
        v.addWidget(self.done_text)
        v.addSpacing(6)
        self.chk_launch = QCheckBox(f"Mở {sc.APP_NAME} ngay")
        self.chk_launch.setChecked(True)
        v.addWidget(self.chk_launch)
        v.addStretch(2)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.btn_finish = QPushButton("Hoàn tất", objectName="primary")
        self.btn_finish.setMinimumWidth(130)
        self.btn_finish.clicked.connect(self._finish)
        foot.addWidget(self.btn_finish)
        v.addLayout(foot)
        return page

    def _page_error(self) -> QWidget:
        page, v = self._page()
        v.addStretch(1)
        v.addWidget(_label("Chưa cài được", "heroTitle"))
        self.error_text = _label("", "muted")
        self.error_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.error_text)
        v.addStretch(2)
        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.close)
        self.btn_retry = QPushButton("Thử lại", objectName="primary")
        self.btn_retry.setMinimumWidth(130)
        self.btn_retry.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        foot.addWidget(btn_close)
        foot.addWidget(self.btn_retry)
        v.addLayout(foot)
        return page

    # ------------------------------------------------------------------ hành vi
    def _choose_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn nơi cài đặt", os.path.dirname(self.target))
        if folder:
            folder = os.path.normpath(folder)
            # Luôn cài vào một thư mục riêng của phần mềm, không rải tệp vào thư mục người dùng chọn
            if os.path.basename(folder).lower() != sc.APP_FOLDER.lower():
                folder = os.path.join(folder, sc.APP_FOLDER)
            self.target = folder
            self.dir_edit.setText(folder)
            self.dir_edit.setCursorPosition(0)

    def _start(self):
        if sc.app_is_running(self.target):
            QMessageBox.information(self, "Phần mềm đang chạy",
                                    f"{sc.APP_NAME} đang mở. Hãy đóng phần mềm rồi bấm lại.")
            return
        self.stack.setCurrentIndex(1)
        self.worker = InstallWorker(self.target, self.chk_desktop.isChecked(), self.chk_start.isChecked())
        self.worker.progress.connect(self._on_progress)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self._failed = False
        self.worker.start()

    def _on_progress(self, done: int, total: int, name: str):
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        self.status.setText(f"Đang chép tệp {done}/{total}")

    def _on_failed(self, message: str):
        self._failed = True
        self.error_text.setText(message)
        self.stack.setCurrentIndex(3)

    def _on_finished(self):
        if self._failed:
            return
        where = []
        if self.chk_desktop.isChecked():
            where.append("màn hình nền")
        if self.chk_start.isChecked():
            where.append("Start Menu")
        hint = f" Bạn có thể mở phần mềm từ {' hoặc '.join(where)}." if where else ""
        self.done_text.setText(f"{sc.APP_NAME} {VERSION} đã sẵn sàng trên máy của bạn.{hint}")
        self.stack.setCurrentIndex(2)
        self.btn_finish.setFocus()

    def _finish(self):
        if self.chk_launch.isChecked():
            subprocess.Popen([os.path.join(self.target, sc.APP_EXE)], cwd=self.target, close_fds=True)
        self.close()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            event.ignore()   # đang chép tệp: không cho đóng giữa chừng
        else:
            event.accept()


def main() -> int:
    args = sys.argv[1:]
    if "--silent" in args:
        target = sc.previous_install_dir() or sc.default_install_dir()
        if "--dir" in args:
            target = os.path.abspath(args[args.index("--dir") + 1])
        app = QApplication(sys.argv)  # noqa: F841 – QStandardPaths và QFile.link cần QApplication
        try:
            install(target, "--no-desktop" not in args, "--no-startmenu" not in args)
        except Exception as exc:
            sys.stderr.write(f"{exc}\n")
            return 1
        return 0
    app = sc.setup_qt_app(sys.argv)
    win = SetupWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
