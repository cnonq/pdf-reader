"""导出为图片对话框。

逐页渲染为位图并保存到指定文件夹，支持 PNG / JPEG / WebP。
"""

import os

import pymupdf as fitz
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QComboBox,
    QSpinBox, QRadioButton, QButtonGroup, QPushButton, QGroupBox,
    QMessageBox, QLineEdit, QDialogButtonBox, QFileDialog, QProgressDialog,
    QApplication
)

from print_dialog import parse_ranges


FORMATS = [
    ("PNG（无损，支持透明）", "png", "PNG 图片 (*.png)"),
    ("JPEG（有损，体积小）", "jpg", "JPEG 图片 (*.jpg)"),
    ("WebP（体积更小）", "webp", "WebP 图片 (*.webp)"),
]


class ExportDialog(QDialog):
    """导出为图片：选择格式、分辨率与页码范围。"""

    def __init__(self, doc, current_page, parent=None, preselected=None):
        super().__init__(parent)
        self.doc = doc
        self.total = doc.page_count()
        self.current_page = current_page + 1 if current_page >= 0 else 1
        # 缩略图多选传来的页号（1-based）；非空时预先填进「自定义」范围
        self.preselected = sorted(set(int(p) for p in (preselected or [])
                                      if 1 <= int(p) <= self.total))

        self.setWindowTitle("导出为图片")
        self.setMinimumWidth(460)
        if parent is not None:
            self.setStyleSheet(parent.styleSheet())

        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self.cmb_format = QComboBox()
        for name, _ext, _filter in FORMATS:
            self.cmb_format.addItem(name)
        form.addRow("图片格式", self.cmb_format)

        self.spin_dpi = QSpinBox()
        self.spin_dpi.setRange(72, 1200)
        self.spin_dpi.setSingleStep(50)
        self.spin_dpi.setValue(300)
        self.spin_dpi.setSuffix(" DPI")
        form.addRow("分辨率", self.spin_dpi)

        self.spin_quality = QSpinBox()
        self.spin_quality.setRange(10, 100)
        self.spin_quality.setValue(90)
        self.spin_quality.setSuffix(" %")
        self.spin_quality.setToolTip("仅 JPEG / WebP 有效")
        form.addRow("压缩质量", self.spin_quality)

        self.cmb_bg = QComboBox()
        self.cmb_bg.addItems(["白色", "透明（仅 PNG/WebP）"])
        form.addRow("背景", self.cmb_bg)

        lay.addLayout(form)

        # 页码范围
        grp = QGroupBox("导出范围")
        gl = QVBoxLayout(grp)
        gl.setSpacing(6)

        self.rb_all = QRadioButton("全部页面（%d 页）" % self.total)
        self.rb_all.setChecked(True)
        self.rb_current = QRadioButton("当前页（第 %d 页）" % self.current_page)
        self.rb_custom = QRadioButton("自定义")
        self.group = QButtonGroup(self)
        for i, rb in enumerate((self.rb_all, self.rb_current, self.rb_custom)):
            self.group.addButton(rb, i)
            gl.addWidget(rb)

        row = QHBoxLayout()
        row.addSpacing(24)
        row.addWidget(QLabel("页码"))
        self.edit_range = QLineEdit()
        self.edit_range.setPlaceholderText("如 1-3,5,8-10")
        self.edit_range.setEnabled(False)
        row.addWidget(self.edit_range, 1)
        gl.addLayout(row)

        self.group.idToggled.connect(self._on_range_mode)
        lay.addWidget(grp)

        # 来自缩略图多选：直接勾「自定义」并填好页码，用户可再改
        if self.preselected:
            self.rb_custom.setChecked(True)
            self.edit_range.setText(
                ",".join(str(p) for p in self.preselected))
            self.edit_range.setEnabled(True)

        # 输出目录
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("输出到"))
        self.edit_out = QLineEdit()
        self.edit_out.setPlaceholderText("选择一个文件夹")
        out_row.addWidget(self.edit_out, 1)
        btn_browse = QPushButton("浏览…")
        btn_browse.clicked.connect(self._pick_dir)
        out_row.addWidget(btn_browse)
        lay.addLayout(out_row)

        self.lbl_hint = QLabel("")
        self.lbl_hint.setWordWrap(True)
        self.lbl_hint.setStyleSheet("color:#6b7280;")
        lay.addWidget(self.lbl_hint)

        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("开始导出")
        box.button(QDialogButtonBox.Cancel).setText("取消")
        box.accepted.connect(self._do_export)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._update_hint()

    # ---------- 交互 ----------
    def _on_range_mode(self, _id, checked):
        self.edit_range.setEnabled(self.rb_custom.isChecked() and checked)

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出文件夹")
        if d:
            self.edit_out.setText(d)

    def _selected_format(self):
        return FORMATS[self.cmb_format.currentIndex()]

    def _update_hint(self):
        pass

    def _selected_pages(self):
        """返回 1-based 页号列表。"""
        if self.rb_all.isChecked():
            return list(range(1, self.total + 1))
        if self.rb_current.isChecked():
            return [max(1, min(self.current_page, self.total))]
        pages = parse_ranges(self.edit_range.text(), self.total)
        return pages

    # ---------- 导出 ----------
    def _do_export(self):
        pages = self._selected_pages()
        if not pages:
            QMessageBox.warning(self, "提示", "请选择有效的页码范围。")
            return
        out_dir = self.edit_out.text().strip()
        if not out_dir:
            QMessageBox.warning(self, "提示", "请选择输出文件夹。")
            return
        if not os.path.isdir(out_dir):
            try:
                os.makedirs(out_dir, exist_ok=True)
            except Exception as ex:
                QMessageBox.critical(self, "无法创建文件夹", str(ex))
                return

        _name, ext, _filter = self._selected_format()
        dpi = self.spin_dpi.value()
        quality = self.spin_quality.value()
        transparent = (self.cmb_bg.currentIndex() == 1 and ext != "jpg")

        # 与源文件同名的前缀，避免覆盖同目录下的其他图片
        base = os.path.splitext(os.path.basename(self.doc.path))[0]
        digits = max(3, len(str(self.total)))

        dlg = QProgressDialog("正在导出…", "取消", 0, len(pages), self)
        dlg.setWindowTitle("导出为图片")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.show()

        saved = 0
        failed = 0
        try:
            own = fitz.open(self.doc.path)
        except Exception as ex:
            dlg.close()
            QMessageBox.critical(self, "导出失败", "无法打开文档：%s" % ex)
            return

        try:
            zoom = dpi / 72.0
            for i, pno in enumerate(pages):
                if dlg.wasCanceled():
                    break
                dlg.setValue(i)
                QApplication.processEvents()
                try:
                    page = own.load_page(pno - 1)
                    pix = page.get_pixmap(
                        matrix=fitz.Matrix(zoom, zoom), alpha=transparent,
                        colorspace=fitz.csRGB)
                    if transparent:
                        img = QImage(pix.samples, pix.width, pix.height,
                                     pix.stride, QImage.Format_RGBA8888)
                    else:
                        img = QImage(pix.samples, pix.width, pix.height,
                                     pix.stride, QImage.Format_RGB888)
                    img = img.copy()
                    out_path = os.path.join(
                        out_dir, "%s_%0*d.%s" % (base, digits, pno, ext))
                    if not self._save_image(img, out_path, ext, quality):
                        failed += 1
                    else:
                        saved += 1
                except Exception:
                    failed += 1
        finally:
            try:
                own.close()
            except Exception:
                pass
            dlg.setValue(len(pages))
            dlg.close()

        if saved == 0:
            QMessageBox.warning(self, "导出失败", "没有成功导出任何页面。")
            return
        msg = "已导出 %d 张图片到：\n%s" % (saved, out_dir)
        if failed:
            msg += "\n\n（%d 页导出失败）" % failed
        QMessageBox.information(self, "导出完成", msg)
        self.accept()

    @staticmethod
    def _save_image(img, path, ext, quality):
        """按扩展名保存，返回是否成功。"""
        try:
            if ext == "png":
                return img.save(path, "PNG")
            if ext == "jpg":
                return img.save(path, "JPG", quality)
            if ext == "webp":
                return img.save(path, "WEBP", quality)
            return img.save(path)
        except Exception:
            return False
