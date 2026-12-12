"""转 PDF 对话框：图片转 PDF / Word 转 PDF。

两个功能都做成独立弹窗（按用户要求），从首页「转 PDF」入口进入。
"""

import os

import pymupdf as fitz
from PySide6.QtCore import Qt, QThread, QObject, Signal
from PySide6.QtGui import QIcon, QPixmap, QColor
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QFileDialog, QMessageBox, QComboBox,
    QSpinBox, QAbstractItemView, QProgressBar, QDialogButtonBox
)

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff",
              ".webp", ".jfif")


class _ImageWorker(QObject):
    """后台线程：把图片按顺序合成 PDF。"""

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
                page.insert_image(fitz.Rect(x, y, x + dw, y + dh),
                                  filename=path)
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


class ImageToPdfDialog(QDialog):
    """图片转 PDF：选图、调顺序、设纸张，生成一个 PDF。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._images = []
        self._thread = None
        self._worker = None
        self.setWindowTitle("图片转 PDF")
        self.setMinimumSize(560, 460)
        if parent is not None:
            self.setStyleSheet(parent.styleSheet())
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)

        hint = QLabel("选择图片后将按顺序合并为一个 PDF，可拖拽调整顺序。")
        hint.setStyleSheet("color:#6b7280;")
        lay.addWidget(hint)

        self.img_list = QListWidget()
        self.img_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.img_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.img_list.setIconSize(QPixmap(52, 52).size())
        lay.addWidget(self.img_list, 1)

        row = QHBoxLayout()
        for text, slot in (("添加图片", self._pick_images),
                           ("移除", self._remove_selected),
                           ("上移", lambda: self._move(-1)),
                           ("下移", lambda: self._move(1)),
                           ("清空", self._clear_images)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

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
        lay.addLayout(opt)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lay.addWidget(self.progress)

        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("生成 PDF")
        box.button(QDialogButtonBox.Cancel).setText("取消")
        box.accepted.connect(self._convert)
        box.rejected.connect(self.reject)
        self.btn_ok = box.button(QDialogButtonBox.Ok)
        lay.addWidget(box)
        self._update_buttons()

    # ---------- 图片列表 ----------
    def _pick_images(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择图片", "",
            "图片 (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp "
            "*.jfif);;所有文件 (*.*)")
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
        self.btn_ok.setEnabled(n > 0)
        self.btn_ok.setText(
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
        self.btn_ok.setEnabled(False)

        self._worker = _ImageWorker(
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
        self.btn_ok.setEnabled(True)
        QMessageBox.information(self, "完成", "PDF 已生成：\n%s" % path)
        self.accept()
        self.generated_path = path

    def _on_fail(self, msg):
        self._stop_thread()
        self.progress.setVisible(False)
        self.btn_ok.setEnabled(True)
        QMessageBox.critical(self, "生成失败", msg)

    def _stop_thread(self):
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)
            self._thread = None


class _WordWorker(QObject):
    """后台线程：Word 转 PDF（LibreOffice 优先，其次 Word）。"""

    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, files, out_dir, engine):
        super().__init__()
        self.files = files
        self.out_dir = out_dir
        self.engine = engine

    def run(self):
        import word_to_pdf
        done = []
        errors = []
        for src in self.files:
            name = os.path.splitext(os.path.basename(src))[0] + ".pdf"
            out = os.path.join(self.out_dir, name)
            ok, res = word_to_pdf.convert(src, out, engine=self.engine)
            if ok:
                done.append(out)
            else:
                errors.append("%s：%s" % (os.path.basename(src), res))
        if done:
            self.finished.emit("\n".join(done))
        else:
            self.failed.emit("\n".join(errors) or "没有成功转换任何文件")


class WordToPdfDialog(QDialog):
    """Word 转 PDF：可多选文件，批量转换到指定文件夹。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._files = []
        self._thread = None
        self._worker = None
        self.setWindowTitle("Word 转 PDF")
        self.setMinimumSize(560, 420)
        if parent is not None:
            self.setStyleSheet(parent.styleSheet())
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)

        import word_to_pdf
        engines = word_to_pdf.available_engines()
        if not engines:
            warn = QLabel(
                "未检测到可用的转换引擎。\n\n"
                "请安装以下任意一个后重试：\n"
                "· LibreOffice（推荐，排版还原度高）\n"
                "· Microsoft Word")
            warn.setStyleSheet("color:#c0392b;")
            warn.setWordWrap(True)
            lay.addWidget(warn)
        else:
            hint = QLabel(
                "支持 .doc / .docx / .rtf / .odt / .wps，可多选批量转换。\n"
                "转换引擎：%s" % " → ".join(engines))
            hint.setStyleSheet("color:#6b7280;")
            hint.setWordWrap(True)
            lay.addWidget(hint)

        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        lay.addWidget(self.file_list, 1)

        row = QHBoxLayout()
        for text, slot in (("添加文件", self._pick_files),
                           ("移除", self._remove_selected),
                           ("清空", self._clear_files)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        opt = QHBoxLayout()
        opt.addWidget(QLabel("转换引擎"))
        self.cmb_engine = QComboBox()
        self.cmb_engine.addItem("自动（优先 LibreOffice）", "auto")
        self.cmb_engine.addItem("LibreOffice", "libreoffice")
        self.cmb_engine.addItem("Microsoft Word", "word")
        opt.addWidget(self.cmb_engine)
        opt.addStretch(1)
        lay.addLayout(opt)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setRange(0, 0)      # 忙碌指示（不确定进度）
        lay.addWidget(self.progress)

        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("开始转换")
        box.button(QDialogButtonBox.Cancel).setText("关闭")
        box.accepted.connect(self._convert)
        box.rejected.connect(self.reject)
        self.btn_ok = box.button(QDialogButtonBox.Ok)
        lay.addWidget(box)
        self._update_buttons()

    # ---------- 文件列表 ----------
    def _pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择 Word 文档", "",
            "Word 文档 (*.doc *.docx *.rtf *.odt *.wps);;所有文件 (*.*)")
        if files:
            self.add_files(files)

    def add_files(self, files):
        for f in files:
            if os.path.splitext(f)[1].lower() not in (
                    ".doc", ".docx", ".rtf", ".odt", ".wps"):
                continue
            self._files.append(f)
            item = QListWidgetItem(os.path.basename(f))
            item.setData(Qt.UserRole, f)
            item.setToolTip(f)
            self.file_list.addItem(item)
        self._update_buttons()

    def _remove_selected(self):
        for it in self.file_list.selectedItems():
            r = self.file_list.row(it)
            self.file_list.takeItem(r)
            if 0 <= r < len(self._files):
                del self._files[r]
        self._update_buttons()

    def _clear_files(self):
        self.file_list.clear()
        self._files = []
        self._update_buttons()

    def _update_buttons(self):
        n = len(self._files)
        self.btn_ok.setEnabled(n > 0)
        self.btn_ok.setText(
            "开始转换" if n == 0 else "开始转换（%d 个文件）" % n)

    # ---------- 转换 ----------
    def _convert(self):
        if not self._files:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "选择输出文件夹")
        if not out_dir:
            return
        self.progress.setVisible(True)
        self.btn_ok.setEnabled(False)

        self._worker = _WordWorker(
            list(self._files), out_dir, self.cmb_engine.currentData())
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_done)
        self._worker.failed.connect(self._on_fail)
        self._thread.start()

    def _on_done(self, paths):
        self._stop_thread()
        self.progress.setVisible(False)
        self.btn_ok.setEnabled(True)
        QMessageBox.information(
            self, "转换完成",
            "已生成 %d 个 PDF：\n%s" % (paths.count("\n") + 1, paths))
        self.accept()
        self.generated_paths = paths.split("\n")

    def _on_fail(self, msg):
        self._stop_thread()
        self.progress.setVisible(False)
        self.btn_ok.setEnabled(True)
        QMessageBox.critical(self, "转换失败", msg)

    def _stop_thread(self):
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(5000)
            self._thread = None
