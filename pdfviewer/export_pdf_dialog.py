"""导出 PDF 对话框：把当前页或指定页码范围另存为新的 PDF。

与「导出为图片」不同，这里输出的是 PDF，保留文字层、矢量图形与批注。
"""

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QRadioButton,
    QButtonGroup, QPushButton, QGroupBox, QMessageBox, QLineEdit,
    QDialogButtonBox, QFileDialog
)

from print_dialog import parse_ranges


class ExportPdfDialog(QDialog):
    """选择要导出的页码范围并另存为 PDF。

    preselected: 预先选中的 1-based 页号列表（来自缩略图多选）。
                 非空时默认走「所选页面」这一项。
    """

    def __init__(self, doc, current_page, parent=None, preselected=None):
        super().__init__(parent)
        self.doc = doc
        self.total = doc.page_count()
        self.current_page = current_page + 1 if current_page >= 0 else 1
        self.preselected = sorted(set(int(p) for p in (preselected or [])
                                      if 1 <= int(p) <= self.total))

        self.setWindowTitle("导出为 PDF")
        self.setMinimumWidth(460)
        if parent is not None:
            self.setStyleSheet(parent.styleSheet())

        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)

        grp = QGroupBox("导出范围")
        gl = QVBoxLayout(grp)
        gl.setSpacing(6)

        self.rb_current = QRadioButton("当前页（第 %d 页）" % self.current_page)
        self.rb_all = QRadioButton("全部页面（%d 页）" % self.total)
        self.rb_custom = QRadioButton("自定义页码")
        self.rb_selected = QRadioButton("缩略图中已选中的 %d 页"
                                        % len(self.preselected))
        self.rb_selected.setEnabled(bool(self.preselected))

        self.group = QButtonGroup(self)
        for i, rb in enumerate((self.rb_current, self.rb_all,
                                self.rb_custom, self.rb_selected)):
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

        # 默认选中项：有缩略图多选就用多选，否则用当前页
        if self.preselected:
            self.rb_selected.setChecked(True)
        else:
            self.rb_current.setChecked(True)

        hint = QLabel("导出的 PDF 保留文字层、矢量图形与已保存的批注。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#6b7280;")
        lay.addWidget(hint)

        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("选择保存位置…")
        box.button(QDialogButtonBox.Cancel).setText("取消")
        box.accepted.connect(self._do_export)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    # ---------- 交互 ----------
    def _on_range_mode(self, _id, checked):
        self.edit_range.setEnabled(self.rb_custom.isChecked() and checked)

    def selected_pages(self):
        """返回 1-based 页号列表。"""
        if self.rb_selected.isChecked() and self.preselected:
            return list(self.preselected)
        if self.rb_all.isChecked():
            return list(range(1, self.total + 1))
        if self.rb_custom.isChecked():
            return parse_ranges(self.edit_range.text(), self.total)
        return [max(1, min(self.current_page, self.total))]

    def _default_name(self):
        base = os.path.splitext(os.path.basename(self.doc.path or "文档"))[0]
        pages = self.selected_pages()
        if len(pages) == 1:
            return "%s_第%d页.pdf" % (base, pages[0])
        if len(pages) == self.total:
            return "%s_全部.pdf" % base
        return "%s_选%d页.pdf" % (base, len(pages))

    # ---------- 导出 ----------
    def _do_export(self):
        pages = self.selected_pages()
        if not pages:
            QMessageBox.warning(self, "提示", "请选择有效的页码范围。")
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self, "保存导出的 PDF", self._default_name(),
            "PDF 文件 (*.pdf)")
        if not out_path:
            return
        if not out_path.lower().endswith(".pdf"):
            out_path += ".pdf"
        if os.path.abspath(out_path) == os.path.abspath(self.doc.path or ""):
            QMessageBox.warning(self, "提示", "不能覆盖正在打开的原文件。")
            return
        ok, err = self.doc.export_pages_pdf(pages, out_path)
        if not ok:
            QMessageBox.critical(self, "导出失败", err or "未知错误")
            return
        QMessageBox.information(
            self, "导出完成",
            "已导出 %d 页到：\n%s" % (len(pages), out_path))
        self.accept()
