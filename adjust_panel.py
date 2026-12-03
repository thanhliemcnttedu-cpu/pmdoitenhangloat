"""Thẻ giao diện 'Chỉnh sáng và màu' dùng chung cho trang Crop và trang Đóng dấu.

Thẻ luôn hiển thị bộ chỉnh của ảnh đang chọn. Các nút: sao chép, dán cho ảnh đã chọn,
bỏ chỉnh của ảnh này, làm sáng ảnh tối và đặt lại.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSlider, QVBoxLayout)

from adjust import AdjustParams


class AdjustPanel(QFrame):
    """Các thanh trượt (sáng, tương phản, vùng tối, bão hòa, nhiệt độ màu, độ nét, khử nhiễu, sáng chủ thể,
    da mịn) và nút sao chép/dán."""

    changed = Signal()          # người dùng vừa chỉnh
    copy_clicked = Signal()
    paste_clicked = Signal()
    clear_clicked = Signal()

    def __init__(self, title: str = "Chỉnh sáng và màu", flow_buttons: bool = True,
                 hint: str = "Chỉnh một ảnh mẫu, bấm Sao chép, tích các ảnh cần, bấm Dán."):
        super().__init__(objectName="card")
        self._loading = False
        self._gains = (1.0, 1.0, 1.0)  # cân bằng trắng do chế độ tự động đặt
        self._levels = (0, 255, False) # mức đen, mức trắng, giữ vùng tối (do chế độ làm đều đặt)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QLabel(title)
        head.setProperty("role", "section")
        lay.addWidget(head)
        hint = QLabel(hint)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.sl_brightness, self.lb_brightness = self._slider(-100, 100, 0)
        self.sl_contrast, self.lb_contrast = self._slider(-100, 100, 0)
        self.sl_gamma, self.lb_gamma = self._slider(40, 300, 100)  # 0.40 .. 3.00
        self.sl_saturation, self.lb_saturation = self._slider(-100, 100, 0)
        self.sl_temperature, self.lb_temperature = self._slider(-100, 100, 0)
        self.sl_sharpen, self.lb_sharpen = self._slider(0, 100, 0)
        self._smooth = 0               # "làm mịn" kiểu cũ của bộ chỉnh đã lưu: giữ nguyên, không còn thanh trượt
        self.sl_denoise, self.lb_denoise = self._slider(0, 100, 0)
        self.sl_denoise.setToolTip("Khử nhiễu màu và hạt nhiễu (ảnh chụp thiếu sáng, ISO cao) mà vẫn giữ đường nét.")
        self.sl_subject, self.lb_subject = self._slider(0, 100, 0)
        self.sl_subject.setToolTip("Làm sáng riêng người trong ảnh (quanh khuôn mặt và thân), nền gần như giữ nguyên.\n"
                                   "Chỉ có tác dụng khi máy tìm thấy khuôn mặt.")
        self.sl_skin, self.lb_skin = self._slider(0, 100, 0)
        self.sl_skin.setToolTip("Làm mịn da trên các khuôn mặt máy tìm thấy; mắt, môi, tóc và nền vẫn nét.")
        self.sl_sky, self.lb_sky = self._slider(0, 100, 0)
        self.sl_sky.setToolTip("Nhuộm xanh bầu trời đang trắng xóa (ảnh ngoài trời). Chỉ có tác dụng khi máy nhận ra bầu trời; 0 = giữ nguyên.")
        rows = [("Độ sáng", self.sl_brightness, self.lb_brightness),
                ("Tương phản", self.sl_contrast, self.lb_contrast),
                ("Sáng vùng tối", self.sl_gamma, self.lb_gamma),
                ("Bão hòa", self.sl_saturation, self.lb_saturation),
                ("Nhiệt độ màu", self.sl_temperature, self.lb_temperature),
                ("Độ nét", self.sl_sharpen, self.lb_sharpen),
                ("Khử nhiễu", self.sl_denoise, self.lb_denoise),
                ("Sáng chủ thể", self.sl_subject, self.lb_subject),
                ("Da mịn", self.sl_skin, self.lb_skin),
                ("Trời xanh", self.sl_sky, self.lb_sky)]
        for r, (name, sl, lb) in enumerate(rows):
            grid.addWidget(QLabel(name), r, 0)
            grid.addWidget(sl, r, 1)
            grid.addWidget(lb, r, 2)
        lay.addLayout(grid)

        self.chk_auto = QCheckBox("Tự cân chỉnh theo từng ảnh")
        self.chk_auto.setToolTip("Ô này đi theo bộ chỉnh: dán bộ chỉnh cho ảnh nào thì ảnh đó tự tính độ sáng,\n"
                                 "tương phản và vùng tối theo chính nó, thay vì dùng y nguyên số của ảnh mẫu.")
        lay.addWidget(self.chk_auto)

        row1 = QHBoxLayout()
        self.btn_copy = QPushButton("Sao chép chỉnh sửa")
        self.btn_paste = QPushButton("Dán cho ảnh đã chọn")
        row1.addWidget(self.btn_copy)
        row1.addWidget(self.btn_paste)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        self.btn_dark = QPushButton("Làm sáng ảnh tối")
        self.btn_dark.setToolTip("Chỉ đổi ảnh đang xem: bật tự cân chỉnh và tăng nhẹ vùng tối; hợp ảnh chụp thiếu sáng.\n"
                                 "Muốn áp cho nhiều ảnh: lưu, sao chép rồi dán cho các ảnh đã tích.")
        self.btn_clear = QPushButton("Bỏ chỉnh ảnh này")
        self.btn_reset = QPushButton("Đặt lại")
        row2.addWidget(self.btn_dark)
        row2.addWidget(self.btn_clear)
        row2.addWidget(self.btn_reset)
        lay.addLayout(row2)

        if not flow_buttons:
            self.btn_copy.hide()
            self.btn_paste.hide()
            self.btn_clear.hide()
        for sl in (self.sl_brightness, self.sl_contrast, self.sl_gamma,
                   self.sl_saturation, self.sl_temperature, self.sl_sharpen, self.sl_denoise,
                   self.sl_subject, self.sl_skin, self.sl_sky):
            sl.valueChanged.connect(self._on_slider)
        self.chk_auto.toggled.connect(self._on_slider)
        self.btn_dark.clicked.connect(self._make_dark_friendly)
        self.btn_reset.clicked.connect(self._reset)
        self.btn_copy.clicked.connect(self.copy_clicked)
        self.btn_paste.clicked.connect(self.paste_clicked)
        self.btn_clear.clicked.connect(self.clear_clicked)
        self._refresh_labels()

    def _slider(self, lo: int, hi: int, value: int):
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(value)
        sl.setMinimumWidth(120)
        lb = QLabel()
        lb.setMinimumWidth(52)
        lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return sl, lb

    # ------------------------------------------------------------ giá trị
    def params(self) -> AdjustParams:
        return AdjustParams(
            brightness=self.sl_brightness.value(),
            contrast=self.sl_contrast.value(),
            gamma=self.sl_gamma.value() / 100.0,
            saturation=self.sl_saturation.value(),
            temperature=self.sl_temperature.value(),
            gain_r=self._gains[0], gain_g=self._gains[1], gain_b=self._gains[2],
            auto=self.chk_auto.isChecked(),
            sharpen=self.sl_sharpen.value(),
            smooth=self._smooth,
            denoise=self.sl_denoise.value(), subject=self.sl_subject.value(), skin=self.sl_skin.value(),
            sky=self.sl_sky.value(),
            low=self._levels[0], high=self._levels[1], keep_shadows=self._levels[2],
        )

    def set_params(self, p: AdjustParams) -> None:
        """Nạp bộ chỉnh vào thẻ mà KHÔNG phát tín hiệu changed."""
        self._loading = True
        try:
            self.sl_brightness.setValue(p.brightness)
            self.sl_contrast.setValue(p.contrast)
            self.sl_gamma.setValue(round(p.gamma * 100))
            self.sl_saturation.setValue(p.saturation)
            self.sl_temperature.setValue(p.temperature)
            self.sl_sharpen.setValue(p.sharpen)
            self._smooth = p.smooth
            self.sl_denoise.setValue(p.denoise)
            self.sl_subject.setValue(p.subject)
            self.sl_skin.setValue(p.skin)
            self.sl_sky.setValue(p.sky)
            self._gains = (p.gain_r, p.gain_g, p.gain_b)
            self._levels = (p.low, p.high, p.keep_shadows)
            self.chk_auto.setChecked(p.auto)
        finally:
            self._loading = False
        self._refresh_labels()

    def _refresh_labels(self):
        self.lb_brightness.setText(f"{self.sl_brightness.value():+d}")
        self.lb_contrast.setText(f"{self.sl_contrast.value():+d}")
        self.lb_gamma.setText(f"×{self.sl_gamma.value() / 100:.2f}")
        self.lb_saturation.setText(f"{self.sl_saturation.value():+d}")
        self.lb_sharpen.setText(f"{self.sl_sharpen.value():d}")
        self.lb_denoise.setText(f"{self.sl_denoise.value():d}")
        self.lb_subject.setText(f"{self.sl_subject.value():d}")
        self.lb_skin.setText(f"{self.sl_skin.value():d}")
        self.lb_sky.setText(f"{self.sl_sky.value():d}")
        t = self.sl_temperature.value()
        self.lb_temperature.setText(("ấm " if t > 0 else "lạnh " if t < 0 else "") + f"{abs(t)}" if t else "0")

    # ------------------------------------------------------------ sự kiện
    def _on_slider(self, *_):
        self._refresh_labels()
        if not self._loading:
            self.changed.emit()

    def _make_dark_friendly(self):
        self._loading = True
        try:
            self.chk_auto.setChecked(True)
            self.sl_brightness.setValue(max(self.sl_brightness.value(), 10))
            self.sl_gamma.setValue(max(self.sl_gamma.value(), 130))
        finally:
            self._loading = False
        self._refresh_labels()
        self.changed.emit()

    def _reset(self):
        self.set_params(AdjustParams())
        self.changed.emit()
