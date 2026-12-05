import os

import pymupdf as fitz
from PySide6.QtCore import Qt, Signal, QSize, QThread, QObject
from PySide6.QtGui import QIcon, QPixmap, QImage, QPainter, QColor, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
    QListWidgetItem, QFileDialog, QMessageBox, QComboBox, QSpinBox,
    QAbstractItemView, QFrame, QSizePolicy, QProgressBar
)


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff",
              ".webp", ".jfif")


class _ConvertWorker(QObject):
    finished = Signal(str)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(self, images, out_path, page_size, margin, fit_mode):
        super().__init__()
        self.images = images
        self.out_path = out_path
        self.page_size = page_size
        self.margin = margin
        self.fit_mode = fit_mode

    def run(self):
        try:
            doc = fitz.open()
            total = len(self.images)
            for i, path in enumerate(self.images):
                self.progress.emit(i + 1, total)
                img = self._load_image(path)
                if img is None:
                    continue
                pw, ph = self._page_dims()
                page = doc.new_page(width=pw, height=ph)
                iw, ih = img["w"], img["h"]
                m = self.margin
                aw, ah = pw - 2 * m, ph - 2 * m
                if self.fit_mode == "contain":
                    scale = min(aw / iw, ah / ih)
                elif self.fit_mode == "cover":
                    scale = max(aw / iw, ah / ih)
                else:
                    scale = 1.0
                dw, dh = iw * scale, ih * scale
                x = m + (aw - dw) / 2.0
                y = m + (ah - dh) / 2.0
                rect = fitz.Rect(x, y, x + dw, y + dh)
                page.insert_image(rect, filename=path)
            doc.save(self.out_path, deflate=True, garbage=3)
            doc.close()
            self.finished.emit(self.out_path)
        except Exception as e:
            self.failed.emit(str(e))

    def _page_dims(self):
        if self.page_size == "A4":
            return 595.0, 842.0
        if self.page_size == "A4L":
            return 842.0, 595.0
        if self.page_size == "Letter":
            return 612.0, 792.0
        return 595.0, 842.0

    def _load_image(self, path):
        try:
            pix = fitz.Pixmap(path)
            if pix.n - pix.alpha >= 4:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            return {"w": float(pix.width), "h": float(pix.height)}
        except Exception:
            return None


class HomePage(QWidget):
    """首页：新建/打开入口 + 图片转 PDF。"""

    open_pdf_requested = Signal()
    images_to_pdf_requested = Signal(list)
    recent_requested = Signal(str)
    clear_recent_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("HomePage")
        self._images = []
        self._thread = None
        self._worker = None
        self._build_ui()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        body = QHBoxLayout()
        body.setContentsMargins(48, 40, 48, 40)
        body.setSpacing(40)
        outer.addLayout(body, 1)

        # ---- 左：入口按钮 + 最近文件 ----
        left = QVBoxLayout()
        left.setSpacing(14)

        title = QLabel("PDF 阅读器")
        title.setObjectName("HomeTitle")
        left.addWidget(title)

        sub = QLabel("阅读 · 批注 · 转换")
        sub.setObjectName("HomeSub")
        left.addWidget(sub)
        left.addSpacing(18)

        self.btn_open = QPushButton("打开 PDF 文件")
        self.btn_open.setObjectName("HomePrimary")
        self.btn_open.setCursor(Qt.PointingHandCursor)
        self.btn_open.clicked.connect(self.open_pdf_requested)
        left.addWidget(self.btn_open)

        self.btn_img = QPushButton("图片转 PDF")
        self.btn_img.setObjectName("HomeSecondary")
        self.btn_img.setCursor(Qt.PointingHandCursor)
        self.btn_img.clicked.connect(self._pick_images)
        left.addWidget(self.btn_img)

        left.addSpacing(16)
        row_rc = QHBoxLayout()
        row_rc.setContentsMargins(0, 0, 0, 0)
        rc = QLabel("最近打开")
        rc.setObjectName("HomeSection")
        row_rc.addWidget(rc)
        row_rc.addStretch(1)
        self.btn_clear_recent = QPushButton("清空历史")
        self.btn_clear_recent.setObjectName("LinkBtn")
        self.btn_clear_recent.setCursor(Qt.PointingHandCursor)
        self.btn_clear_recent.setToolTip("清空最近打开记录")
        self.btn_clear_recent.clicked.connect(self.clear_recent_requested)
        row_rc.addWidget(self.btn_clear_recent)
        left.addLayout(row_rc)

        self.recent = QListWidget()
        self.recent.setObjectName("RecentList")
        self.recent.itemDoubleClicked.connect(
            lambda it: self.recent_requested.emit(it.data(Qt.UserRole)))
        left.addWidget(self.recent, 1)

        body.addLayout(left, 3)

        # ---- 右：图片转 PDF 工作区 ----
        right = QFrame()
        right.setObjectName("ConvertCard")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(22, 20, 22, 20)
        rl.setSpacing(12)

        h = QLabel("图片转 PDF")
        h.setObjectName("CardTitle")
        rl.addWidget(h)

        hint = QLabel("选择图片后将按顺序合并为一个 PDF，可拖拽调整顺序")
        hint.setObjectName("CardHint")
        hint.setWordWrap(True)
        rl.addWidget(hint)

        self.img_list = QListWidget()
        self.img_list.setObjectName("ImageList")
        self.img_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.img_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.img_list.setIconSize(QSize(52, 52))
        rl.addWidget(self.img_list, 1)

        row = QHBoxLayout()
        self.btn_add = QPushButton("添加图片")
        self.btn_add.clicked.connect(self._pick_images)
        self.btn_del = QPushButton("移除")
        self.btn_del.clicked.connect(self._remove_selected)
        self.btn_up = QPushButton("上移")
        self.btn_up.clicked.connect(lambda: self._move(-1))
        self.btn_down = QPushButton("下移")
        self.btn_down.clicked.connect(lambda: self._move(1))
        self.btn_clear = QPushButton("清空")
        self.btn_clear.clicked.connect(self._clear_images)
        for b in (self.btn_add, self.btn_del, self.btn_up,
                  self.btn_down, self.btn_clear):
            row.addWidget(b)
        row.addStretch(1)
        rl.addLayout(row)

        opt = QHBoxLayout()
        opt.setSpacing(8)
        opt.addWidget(QLabel("纸张"))
        self.cmb_size = QComboBox()
        self.cmb_size.addItems(["A4", "A4 横向", "Letter"])
        opt.addWidget(self.cmb_size)
        opt.addWidget(QLabel("边距"))
        self.spin_margin = QSpinBox()
        self.spin_margin.setRange(0, 120)
        self.spin_margin.setValue(24)
        self.spin_margin.setSuffix(" pt")
        opt.addWidget(self.spin_margin)
        opt.addWidget(QLabel("适应"))
        self.cmb_fit = QComboBox()
        self.cmb_fit.addItems(["完整显示", "填满页面", "原始尺寸"])
        opt.addWidget(self.cmb_fit)
        opt.addStretch(1)
        rl.addLayout(opt)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setTextVisible(True)
        rl.addWidget(self.progress)

        self.btn_convert = QPushButton("生成 PDF")
        self.btn_convert.setObjectName("HomePrimary")
        self.btn_convert.setCursor(Qt.PointingHandCursor)
        self.btn_convert.clicked.connect(self._convert)
        rl.addWidget(self.btn_convert)

        body.addWidget(right, 4)

    # ---------- 图片列表 ----------
    def _pick_images(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择图片", "",
            "图片 (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp *.jfif);;"
            "所有文件 (*.*)")
        if files:
            self.add_images(files)

    def add_images(self, files):
        for f in files:
            if os.path.splitext(f)[1].lower() not in IMAGE_EXTS:
                continue
            self._images.append(f)
            item = QListWidgetItem(os.path.basename(f))
            item.setData(Qt.UserRole, f)
            item.setIcon(self._thumb(f))
            item.setToolTip(f)
            self.img_list.addItem(item)
        self._update_buttons()

    def _thumb(self, path):
        pm = QPixmap(path)
        if pm.isNull():
            ph = QPixmap(52, 52)
            ph.fill(QColor(230, 232, 236))
            return QIcon(ph)
        return QIcon(pm.scaled(52, 52, Qt.KeepAspectRatio,
                               Qt.SmoothTransformation))

    def _remove_selected(self):
        for it in self.img_list.selectedItems():
            r = self.img_list.row(it)
            self.img_list.takeItem(r)
            if 0 <= r < len(self._images):
                del self._images[r]
        self._update_buttons()

    def _move(self, delta):
        r = self.img_list.currentRow()
        nr = r + delta
        if r < 0 or nr < 0 or nr >= self.img_list.count():
            return
        it = self.img_list.takeItem(r)
        self.img_list.insertItem(nr, it)
        self.img_list.setCurrentRow(nr)
        self._images[r], self._images[nr] = self._images[nr], self._images[r]

    def _clear_images(self):
        self.img_list.clear()
        self._images = []
        self._update_buttons()

    def _update_buttons(self):
        n = len(self._images)
        self.btn_convert.setEnabled(n > 0)
        self.btn_convert.setText(
            "生成 PDF" if n == 0 else "生成 PDF（%d 张图片）" % n)

    # ---------- 转换 ----------
    def _convert(self):
        if not self._images:
            return
        out, _ = QFileDialog.getSaveFileName(
            self, "保存 PDF", "新建文档.pdf", "PDF 文件 (*.pdf)")
        if not out:
            return
        if not out.lower().endswith(".pdf"):
            out += ".pdf"

        size = ["A4", "A4L", "Letter"][self.cmb_size.currentIndex()]
        fit = ["contain", "cover", "none"][self.cmb_fit.currentIndex()]

        self.progress.setVisible(True)
        self.progress.setRange(0, len(self._images))
        self.progress.setValue(0)
        self.btn_convert.setEnabled(False)

        self._worker = _ConvertWorker(
            list(self._images), out, size, self.spin_margin.value(), fit)
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_done)
        self._worker.failed.connect(self._on_fail)
        self._thread.start()

    def _on_progress(self, cur, total):
        self.progress.setValue(cur)

    def _on_done(self, path):
        self._stop_thread()
        self.progress.setVisible(False)
        self.btn_convert.setEnabled(True)
        r = QMessageBox.question(
            self, "完成", "PDF 已生成：\n%s\n\n是否立即打开？" % path,
            QMessageBox.Yes | QMessageBox.No)
        if r == QMessageBox.Yes:
            self.recent_requested.emit(path)

    def _on_fail(self, msg):
        self._stop_thread()
        self.progress.setVisible(False)
        self.btn_convert.setEnabled(True)
        QMessageBox.critical(self, "生成失败", msg)

    def _stop_thread(self):
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)
            self._thread = None

    # ---------- 最近文件 ----------
    def set_recent(self, paths):
        self.recent.clear()
        for p in paths:
            it = QListWidgetItem(os.path.basename(p))
            it.setData(Qt.UserRole, p)
            it.setToolTip(p)
            self.recent.addItem(it)
        self.btn_clear_recent.setVisible(bool(paths))
