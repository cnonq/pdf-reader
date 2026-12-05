"""OCR 结果展示对话框。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPlainTextEdit, QPushButton,
    QLabel, QDialogButtonBox
)


class OcrResultDialog(QDialog):
    """展示 OCR 识别出的文字，可全选复制。"""

    def __init__(self, text, title="OCR 识别结果", info="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(560, 420)
        self.setStyleSheet(parent.styleSheet() if parent else "")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        if info:
            lbl = QLabel(info)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color:#4b5563;")
            lay.addWidget(lbl)

        self.edit = QPlainTextEdit()
        self.edit.setPlainText(text)
        f = QFont("Microsoft YaHei", 10)
        self.edit.setFont(f)
        self.edit.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        lay.addWidget(self.edit, 1)

        row = QHBoxLayout()
        self.lbl_count = QLabel("%d 个字符" % len(text))
        self.lbl_count.setStyleSheet("color:#6b7280;")
        row.addWidget(self.lbl_count)
        row.addStretch(1)

        btn_copy = QPushButton("全部复制")
        btn_copy.clicked.connect(self._copy)
        row.addWidget(btn_copy)
        lay.addLayout(row)

        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.button(QDialogButtonBox.Close).setText("关闭")
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def _copy(self):
        text = self.edit.toPlainText()
        QGuiApplication.clipboard().setText(text)
        self.lbl_count.setText("已复制 %d 个字符" % len(text))
