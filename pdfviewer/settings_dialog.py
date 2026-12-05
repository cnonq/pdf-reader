import os

from PySide6.QtCore import Qt, QSettings, QSize
from PySide6.QtGui import QColor, QIcon, QPixmap, QPainter
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QComboBox,
    QSpinBox, QDoubleSpinBox, QPushButton, QDialogButtonBox, QCheckBox,
    QGroupBox, QColorDialog, QTabWidget, QWidget, QSlider
)


BG_PRESETS = [
    ("浅灰（默认）", "#e8eaed"),
    ("纯白", "#ffffff"),
    ("暖白", "#f5f2ea"),
    ("护眼绿", "#c7edcc"),
    ("深灰", "#3c3f44"),
    ("深蓝", "#1e2a3a"),
    ("纯黑", "#000000"),
]

# 清晰度下拉项 → render_scale 实际取值。
# 索引 1（标准）是默认值：只乘 devicePixelRatio，不额外放大。
CLARITY_SCALES = [0.75, 1.0, 1.5, 2.0]
DEFAULT_CLARITY_INDEX = 1


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(480)
        self.setStyleSheet(parent.styleSheet() if parent else "")
        self.s = QSettings("CuckooPDF", "Reader")
        self._build()
        self._load()

    def _build(self):
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs, 1)

        # ---- 外观 ----
        appearance = QWidget()
        af = QFormLayout(appearance)
        af.setContentsMargins(16, 16, 16, 16)
        af.setSpacing(12)

        self.cmb_ui_font = QSpinBox()
        self.cmb_ui_font.setRange(9, 22)
        self.cmb_ui_font.setSuffix(" px")
        af.addRow("界面字号", self.cmb_ui_font)

        self.cmb_bg = QComboBox()
        for name, _ in BG_PRESETS:
            self.cmb_bg.addItem(name)
        af.addRow("页面区背景", self.cmb_bg)

        self.btn_custom_bg = QPushButton("自定义颜色…")
        self.btn_custom_bg.clicked.connect(self._pick_bg)
        af.addRow("", self.btn_custom_bg)

        self.chk_shadow = QCheckBox("页面显示投影")
        af.addRow("", self.chk_shadow)

        self.chk_anim = QCheckBox("启用界面动画（标签、侧栏、淡入）")
        af.addRow("", self.chk_anim)

        tabs.addTab(appearance, "外观")

        # ---- 布局 ----
        layout_tab = QWidget()
        lf = QFormLayout(layout_tab)
        lf.setContentsMargins(16, 16, 16, 16)
        lf.setSpacing(12)

        self.cmb_toolbar = QComboBox()
        self.cmb_toolbar.addItems(["顶部", "底部"])
        lf.addRow("工具栏位置", self.cmb_toolbar)

        self.cmb_sidebar = QComboBox()
        self.cmb_sidebar.addItems(["左侧", "右侧"])
        lf.addRow("缩略图侧栏", self.cmb_sidebar)

        self.chk_sidebar_default = QCheckBox("打开文件时显示侧栏")
        lf.addRow("", self.chk_sidebar_default)

        self.spin_thumb = QSpinBox()
        self.spin_thumb.setRange(60, 220)
        self.spin_thumb.setSuffix(" px")
        lf.addRow("缩略图宽度", self.spin_thumb)

        tabs.addTab(layout_tab, "布局")

        # ---- 阅读 / 批注 ----
        reading = QWidget()
        rf = QFormLayout(reading)
        rf.setContentsMargins(16, 16, 16, 16)
        rf.setSpacing(12)

        self.cmb_fit = QComboBox()
        self.cmb_fit.addItems(["适应宽度", "适应页面", "保持上次缩放"])
        rf.addRow("打开时缩放", self.cmb_fit)

        self.cmb_clarity = QComboBox()
        self.cmb_clarity.addItems([
            "流畅（最快，省内存）",
            "标准（按屏幕原生像素）",
            "清晰（1.5 倍）",
            "超清（2 倍）",
        ])
        rf.addRow("PDF 显示清晰度", self.cmb_clarity)

        clarity_note = QLabel(
            "「标准」已按屏幕实际像素渲染，高分屏不会发虚。\n"
            "选「清晰 / 超清」可让放大后的小字更锐利，\n"
            "代价是每页内存与渲染耗时增加。")
        clarity_note.setWordWrap(True)
        clarity_note.setStyleSheet("color:#6b7280;")
        rf.addRow("", clarity_note)

        self.chk_scroll_anim = QCheckBox("滚动时平滑过渡")
        rf.addRow("", self.chk_scroll_anim)

        self.spin_pen = QDoubleSpinBox()
        self.spin_pen.setRange(0.5, 20.0)
        self.spin_pen.setSingleStep(0.5)
        self.spin_pen.setSuffix(" pt")
        rf.addRow("默认画笔粗细", self.spin_pen)

        self.spin_opacity = QSpinBox()
        self.spin_opacity.setRange(5, 100)
        self.spin_opacity.setSuffix(" %")
        rf.addRow("默认画笔透明度", self.spin_opacity)

        # ---- OCR ----
        ocr = QWidget()
        of = QFormLayout(ocr)
        of.setContentsMargins(16, 16, 16, 16)
        of.setSpacing(12)

        self.cmb_ocr_output = QComboBox()
        self.cmb_ocr_output.addItems(["仅显示结果", "同时写回文本层（可搜索）"])
        of.addRow("选框 OCR 结果", self.cmb_ocr_output)

        self.spin_ocr_dpi = QSpinBox()
        self.spin_ocr_dpi.setRange(150, 600)
        self.spin_ocr_dpi.setSingleStep(50)
        self.spin_ocr_dpi.setSuffix(" DPI")
        of.addRow("OCR 渲染分辨率", self.spin_ocr_dpi)

        note = QLabel(
            "OCR 使用 RapidOCR 离线识别，支持中英文。\n"
            "「写回文本层」会让当前页面变成可搜索、可复制，\n"
            "视觉上不改变页面外观（类似 Adobe 的处理方式）。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#6b7280;")
        of.addRow("", note)

        tabs.addTab(reading, "阅读与批注")
        tabs.addTab(ocr, "OCR")

        # ---- 按钮 ----
        box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Reset)
        box.button(QDialogButtonBox.Ok).setText("确定")
        box.button(QDialogButtonBox.Cancel).setText("取消")
        box.button(QDialogButtonBox.Reset).setText("恢复默认")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        box.button(QDialogButtonBox.Reset).clicked.connect(self._reset)
        lay.addWidget(box)

    def _pick_bg(self):
        cur = QColor(self.s.value("page_bg", "#e8eaed"))
        c = QColorDialog.getColor(cur, self, "选择页面区背景色")
        if c.isValid():
            self.s.setValue("custom_bg", c.name())
            i = self.cmb_bg.findText("自定义")
            if i < 0:
                self.cmb_bg.addItem("自定义")
                i = self.cmb_bg.count() - 1
            self.cmb_bg.setCurrentIndex(i)

    def _load(self):
        s = self.s
        self.cmb_ui_font.setValue(int(s.value("ui_font", 13)))
        bg = s.value("page_bg", "#e8eaed")
        idx = 0
        for i, (_, v) in enumerate(BG_PRESETS):
            if v.lower() == str(bg).lower():
                idx = i
        if s.value("custom_bg"):
            self.cmb_bg.addItem("自定义")
            idx = self.cmb_bg.count() - 1
        self.cmb_bg.setCurrentIndex(idx)
        self.chk_shadow.setChecked(s.value("page_shadow", True, type=bool))
        self.chk_anim.setChecked(s.value("animations", True, type=bool))

        self.cmb_toolbar.setCurrentText(s.value("toolbar_pos", "顶部"))
        self.cmb_sidebar.setCurrentText(s.value("sidebar_pos", "左侧"))
        self.chk_sidebar_default.setChecked(
            s.value("sidebar_visible", True, type=bool))
        self.spin_thumb.setValue(int(s.value("thumb_width", 108)))

        self.cmb_fit.setCurrentText(s.value("open_fit", "适应宽度"))
        try:
            scale = float(s.value("render_scale", 1.0))
        except (TypeError, ValueError):
            scale = 1.0
        # 取最接近的档位；没改过该项时落回「标准」
        best = DEFAULT_CLARITY_INDEX
        best_d = None
        for i, v in enumerate(CLARITY_SCALES):
            d = abs(v - scale)
            if best_d is None or d < best_d:
                best, best_d = i, d
        self.cmb_clarity.setCurrentIndex(best)
        self.chk_scroll_anim.setChecked(
            s.value("smooth_scroll", False, type=bool))
        self.spin_pen.setValue(float(s.value("pen_width", 2.0)))
        self.spin_opacity.setValue(int(s.value("pen_opacity", 100)))

        self.cmb_ocr_output.setCurrentIndex(
            int(s.value("ocr_output", 0)))
        self.spin_ocr_dpi.setValue(int(s.value("ocr_dpi", 300)))

    def _reset(self):
        """恢复默认设置。

        不能调用 self.s.clear()：那会清空整个 CuckooPDF/Reader 配置区，
        连同「最近打开的文件」一起抹掉。这里只删除本对话框负责的键。
        """
        for k in self.values().keys():
            self.s.remove(k)
        self.s.remove("custom_bg")
        self.s.sync()
        self._load()

    def values(self):
        bg = None
        txt = self.cmb_bg.currentText()
        for name, v in BG_PRESETS:
            if name == txt:
                bg = v
                break
        if bg is None:
            bg = self.s.value("custom_bg", "#e8eaed")
        return {
            "ui_font": self.cmb_ui_font.value(),
            "page_bg": bg,
            "page_shadow": self.chk_shadow.isChecked(),
            "animations": self.chk_anim.isChecked(),
            "toolbar_pos": self.cmb_toolbar.currentText(),
            "sidebar_pos": self.cmb_sidebar.currentText(),
            "sidebar_visible": self.chk_sidebar_default.isChecked(),
            "thumb_width": self.spin_thumb.value(),
            "open_fit": self.cmb_fit.currentText(),
            "render_scale": CLARITY_SCALES[
                max(0, min(self.cmb_clarity.currentIndex(),
                           len(CLARITY_SCALES) - 1))],
            "smooth_scroll": self.chk_scroll_anim.isChecked(),
            "pen_width": self.spin_pen.value(),
            "pen_opacity": self.spin_opacity.value(),
            "ocr_output": self.cmb_ocr_output.currentIndex(),
            "ocr_dpi": self.spin_ocr_dpi.value(),
        }

    def save(self):
        for k, v in self.values().items():
            self.s.setValue(k, v)
