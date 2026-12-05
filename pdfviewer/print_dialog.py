from PySide6.QtCore import Qt, QSizeF, QRectF, QTimer
from PySide6.QtGui import (QPainter, QImage, QPageSize, QPageLayout,
                           QPixmap)
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QComboBox,
    QSpinBox, QRadioButton, QButtonGroup, QPushButton, QGroupBox,
    QMessageBox, QLineEdit, QWidget, QCheckBox, QScrollArea, QFrame,
    QApplication
)
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

import pymupdf as fitz


def parse_ranges(text, total):
    """解析页码范围字符串，如 "1-3,5,8-10"，返回 1-based 页号列表。"""
    pages = []
    if not text.strip():
        return list(range(1, total + 1))
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, _, b = part.partition("-")
            try:
                lo = int(a.strip()) if a.strip() else 1
                hi = int(b.strip()) if b.strip() else total
            except ValueError:
                continue
            lo = max(1, min(lo, total))
            hi = max(1, min(hi, total))
            if lo <= hi:
                pages.extend(range(lo, hi + 1))
            else:
                pages.extend(range(hi, lo + 1))
        else:
            try:
                n = int(part)
                if 1 <= n <= total:
                    pages.append(n)
            except ValueError:
                continue
    seen = set()
    out = []
    for p in pages:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


class PrintDialog(QDialog):
    """自定义打印对话框：左侧预览（自渲染），右侧丰富选项，直接打印。"""

    PREVIEW_W = 520   # 预览图目标宽度

    def __init__(self, doc, current_page, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.total = doc.page_count()
        self.current_page = current_page + 1 if current_page >= 0 else 1
        self._preview_index = 0
        self._preview_cache = {}

        self.setWindowTitle("打印")
        self.resize(1180, 780)
        self.setMinimumSize(940, 640)
        if parent is not None:
            self.setStyleSheet(parent.styleSheet())

        self._build_ui()
        self._load_printers()
        QTimer.singleShot(0, self._update_preview)

    # ---------------- UI ----------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(14)
        root.addLayout(body, 1)

        # ---- 左：预览 ----
        left = QVBoxLayout()
        left.setSpacing(8)
        pl = QLabel("打印预览")
        pl.setObjectName("CardTitle")
        left.addWidget(pl)

        self.preview_area = QScrollArea()
        self.preview_area.setWidgetResizable(True)
        self.preview_area.setStyleSheet(
            "QScrollArea{background:#e8eaed;border:1px solid #d8dbe0;"
            "border-radius:8px;}")
        self.preview_label = QLabel()
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setStyleSheet("background:#e8eaed;")
        self.preview_area.setWidget(self.preview_label)
        left.addWidget(self.preview_area, 1)

        # 预览翻页条
        pv = QHBoxLayout()
        self.btn_pprev = QPushButton("上一页")
        self.btn_pprev.setCursor(Qt.PointingHandCursor)
        self.btn_pprev.clicked.connect(lambda: self._step_preview(-1))
        self.btn_pnext = QPushButton("下一页")
        self.btn_pnext.setCursor(Qt.PointingHandCursor)
        self.btn_pnext.clicked.connect(lambda: self._step_preview(1))
        self.lbl_preview = QLabel("")
        self.lbl_preview.setStyleSheet("color:#8a8e95;")
        pv.addWidget(self.btn_pprev)
        pv.addWidget(self.btn_pnext)
        pv.addStretch(1)
        pv.addWidget(self.lbl_preview)
        left.addLayout(pv)
        body.addLayout(left, 3)

        # ---- 右：选项 ----
        right = QVBoxLayout()
        right.setSpacing(12)
        body.addLayout(right, 2)

        gb_printer = QGroupBox("打印机")
        pf = QFormLayout(gb_printer)

        self.cmb_printer = QComboBox()
        pf.addRow("设备", self.cmb_printer)

        self.cmb_paper = QComboBox()
        self.cmb_paper.addItems(["A4", "A4 横向", "Letter", "A3", "A5",
                                 "Legal", "B5"])
        pf.addRow("纸张", self.cmb_paper)

        self.cmb_orient = QComboBox()
        self.cmb_orient.addItems(["纵向", "横向"])
        pf.addRow("方向", self.cmb_orient)

        self.cmb_duplex = QComboBox()
        self.cmb_duplex.addItems(["单面", "双面（长边翻转）", "双面（短边翻转）"])
        pf.addRow("双面", self.cmb_duplex)
        right.addWidget(gb_printer)

        gb_range = QGroupBox("打印范围")
        rv = QVBoxLayout(gb_range)
        self.rb_all = QRadioButton("全部页面")
        self.rb_current = QRadioButton("当前页")
        self.rb_custom = QRadioButton("自定义页码")
        self.rb_all.setChecked(True)
        self.grp_range = QButtonGroup(self)
        for rb in (self.rb_all, self.rb_current, self.rb_custom):
            self.grp_range.addButton(rb)
            rv.addWidget(rb)

        row_custom = QHBoxLayout()
        row_custom.addSpacing(22)
        self.edit_range = QLineEdit()
        self.edit_range.setPlaceholderText("例：1-3,5,8-10")
        self.edit_range.setEnabled(False)
        row_custom.addWidget(self.edit_range, 1)
        rv.addLayout(row_custom)
        hint = QLabel("支持区间与逗号，如 1-3,5")
        hint.setStyleSheet("color:#8a8e95;font-size:11px;")
        rv.addWidget(hint)
        self.rb_custom.toggled.connect(self.edit_range.setEnabled)
        right.addWidget(gb_range)

        gb_more = QGroupBox("其他")
        mf = QFormLayout(gb_more)
        self.spin_copies = QSpinBox()
        self.spin_copies.setRange(1, 99)
        self.spin_copies.setValue(1)
        mf.addRow("份数", self.spin_copies)

        self.chk_collate = QCheckBox("逐份打印")
        self.chk_collate.setChecked(True)
        mf.addRow("", self.chk_collate)

        self.chk_grayscale = QCheckBox("灰度打印")
        mf.addRow("", self.chk_grayscale)
        right.addWidget(gb_more)

        # 选项变化 → 刷新预览
        for w in (self.cmb_printer, self.cmb_paper, self.cmb_orient,
                  self.cmb_duplex):
            w.currentIndexChanged.connect(self._on_option_changed)
        for rb in (self.rb_all, self.rb_current, self.rb_custom):
            rb.toggled.connect(self._on_option_changed)
        self.edit_range.textChanged.connect(self._on_option_changed)
        self.chk_grayscale.toggled.connect(self._on_option_changed)

        right.addStretch(1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_print = QPushButton("打印")
        self.btn_print.setObjectName("HomePrimary")
        self.btn_print.setCursor(Qt.PointingHandCursor)
        self.btn_print.setMinimumWidth(120)
        self.btn_print.clicked.connect(self._do_print)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_print)
        root.addLayout(btns)

    # ---------------- 打印机 ----------------
    def _load_printers(self):
        self.printers = QPrinterInfo.availablePrinters()
        self.cmb_printer.blockSignals(True)
        self.cmb_printer.clear()
        default_idx = 0
        default_name = QPrinterInfo.defaultPrinter().printerName()
        for i, info in enumerate(self.printers):
            self.cmb_printer.addItem(info.printerName())
            if info.printerName() == default_name:
                default_idx = i
        if not self.printers:
            self.cmb_printer.addItem("（未检测到打印机）")
            self.btn_print.setEnabled(False)
        else:
            self.cmb_printer.setCurrentIndex(default_idx)
        self.cmb_printer.blockSignals(False)

    def _selected_printer_info(self):
        idx = self.cmb_printer.currentIndex()
        if 0 <= idx < len(self.printers):
            return self.printers[idx]
        return None

    def _make_printer(self):
        info = self._selected_printer_info()
        if info is not None:
            printer = QPrinter(info, QPrinter.HighResolution)
        else:
            printer = QPrinter(QPrinter.HighResolution)

        paper = {
            "A4": QPageSize.A4, "A4 横向": QPageSize.A4,
            "Letter": QPageSize.Letter, "A3": QPageSize.A3,
            "A5": QPageSize.A5, "Legal": QPageSize.Legal, "B5": QPageSize.B5,
        }.get(self.cmb_paper.currentText(), QPageSize.A4)
        printer.setPageSize(QPageSize(paper))

        orient = (QPageLayout.Landscape
                  if self.cmb_orient.currentText() == "横向"
                  else QPageLayout.Portrait)
        printer.setPageOrientation(orient)

        duplex = {
            0: QPrinter.DuplexNone,
            1: QPrinter.DuplexLongSide,
            2: QPrinter.DuplexShortSide,
        }.get(self.cmb_duplex.currentIndex(), QPrinter.DuplexNone)
        printer.setDuplex(duplex)

        printer.setCopyCount(self.spin_copies.value())
        printer.setCollateCopies(self.chk_collate.isChecked())

        pages = self._selected_pages()
        if pages:
            printer.setFromTo(pages[0], pages[-1])
        return printer

    def _selected_pages(self):
        if self.rb_all.isChecked():
            return list(range(1, self.total + 1))
        if self.rb_current.isChecked():
            return [self.current_page]
        return parse_ranges(self.edit_range.text(), self.total)

    # ---------------- 预览 ----------------
    def _on_option_changed(self):
        self._preview_cache.clear()
        self._preview_index = 0
        self._update_preview()

    def _step_preview(self, delta):
        pages = self._selected_pages()
        if not pages:
            return
        self._preview_index = max(
            0, min(self._preview_index + delta, len(pages) - 1))
        self._update_preview()

    def _update_preview(self):
        pages = self._selected_pages()
        if not pages:
            self.preview_label.setText("无有效页码")
            self.preview_label.resize(0, 0)
            self.lbl_preview.setText("")
            return
        if self._preview_index >= len(pages):
            self._preview_index = 0
        pno = pages[self._preview_index]

        img = self._render_preview_image(pno)
        if img is None:
            self.preview_label.setText("第 %d 页渲染失败" % pno)
            return
        self.preview_label.setPixmap(QPixmap.fromImage(img))
        self.preview_label.resize(img.size())
        self.lbl_preview.setText(
            "第 %d 页 / 共 %d 页，将打印 %d 页"
            % (self._preview_index + 1, len(pages), len(pages)))
        self.btn_pprev.setEnabled(self._preview_index > 0)
        self.btn_pnext.setEnabled(self._preview_index < len(pages) - 1)

    def _render_preview_image(self, pno):
        key = (pno, self.chk_grayscale.isChecked())
        if key in self._preview_cache:
            return self._preview_cache[key]
        try:
            page = self.doc.doc.load_page(pno - 1)
            pw = page.rect.width or 595.0
            z = self.PREVIEW_W / pw
            gray = self.chk_grayscale.isChecked()
            pix = page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False,
                                  colorspace=fitz.csGRAY if gray
                                  else fitz.csRGB)
            fmt = QImage.Format_Grayscale8 if gray else QImage.Format_RGB888
            img = QImage(pix.samples, pix.width, pix.height,
                         pix.stride, fmt).copy()
            if gray:
                img = img.convertToFormat(QImage.Format_RGB888)
        except Exception:
            return None
        self._preview_cache[key] = img
        return img

    # ---------------- 渲染到打印机 ----------------
    def _paint_to_printer(self, printer):
        painter = QPainter(printer)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        pages = self._selected_pages()
        if not pages:
            painter.end()
            return

        dpi = printer.resolution()
        zoom = dpi / 72.0
        grayscale = self.chk_grayscale.isChecked()
        target = QRectF(printer.pageRect(QPrinter.DevicePixel))
        if target.width() <= 0 or target.height() <= 0:
            target = QRectF(0, 0, printer.width(), printer.height())

        try:
            own = fitz.open(self.doc.path)
        except Exception:
            painter.end()
            return

        try:
            first = True
            for pno in pages:
                if not first:
                    printer.newPage()
                first = False
                try:
                    page = own.load_page(pno - 1)
                    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom),
                                          alpha=False,
                                          colorspace=fitz.csGRAY if grayscale
                                          else fitz.csRGB)
                    fmt = (QImage.Format_Grayscale8 if grayscale
                           else QImage.Format_RGB888)
                    img = QImage(pix.samples, pix.width, pix.height,
                                 pix.stride, fmt).copy()
                    if grayscale:
                        img = img.convertToFormat(QImage.Format_RGB888)
                except Exception:
                    continue
                scaled = QSizeF(img.width(), img.height())
                scaled.scale(target.size(), Qt.KeepAspectRatio)
                x = target.x() + (target.width() - scaled.width()) / 2.0
                y = target.y() + (target.height() - scaled.height()) / 2.0
                painter.drawImage(
                    QRectF(x, y, scaled.width(), scaled.height()), img)
        finally:
            try:
                own.close()
            except Exception:
                pass
            painter.end()

    # ---------------- 直接打印 ----------------
    def _iter_page_images(self, pages, dpi):
        """逐页生成 QImage（生成器）。

        不返回列表：A4@300dpi 单页 RGB 约 25 MB，
        100 页一次性渲染会占用 2.4 GB 内存，甚至导致进程被杀。
        生成器让每页绘制完即释放。
        """
        zoom = dpi / 72.0
        gray = self.chk_grayscale.isChecked()
        try:
            own = fitz.open(self.doc.path)
        except Exception:
            return
        try:
            for pno in pages:
                try:
                    page = own.load_page(pno - 1)
                    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom),
                                          alpha=False,
                                          colorspace=fitz.csGRAY if gray
                                          else fitz.csRGB)
                    fmt = (QImage.Format_Grayscale8 if gray
                           else QImage.Format_RGB888)
                    img = QImage(pix.samples, pix.width, pix.height,
                                 pix.stride, fmt).copy()
                    yield img
                except Exception:
                    yield None
        finally:
            try:
                own.close()
            except Exception:
                pass

    def _render_pages_to_images(self, pages, dpi):
        """兼容旧调用：返回全部页面图像列表（预览用，页数很少）。"""
        return list(self._iter_page_images(pages, dpi))

    @staticmethod
    def _enum_int(x):
        """把 PySide6 枚举或 int 统一转成 int。"""
        v = getattr(x, "value", x)
        try:
            return int(v)
        except Exception:
            return None

    def _do_print(self):
        pages = self._selected_pages()
        if not pages:
            QMessageBox.warning(self, "提示", "请选择有效的打印页码范围。")
            return

        info = self._selected_printer_info()
        if info is None:
            QMessageBox.warning(self, "提示", "未选择打印机。")
            return
        name = info.printerName()

        # 判断该打印机是否支持所选的双面模式。
        # 注意：PySide6 的 DuplexMode 是枚举，不能直接 int()，
        # 且此处任何异常都绝不能中断打印流程。
        duplex = self.cmb_duplex.currentIndex()
        if duplex != 0:
            try:
                modes = [self._enum_int(m)
                         for m in info.supportedDuplexModes()]
                modes = [m for m in modes if m is not None]
                want = {1: self._enum_int(QPrinter.DuplexLongSide),
                        2: self._enum_int(QPrinter.DuplexShortSide)}.get(duplex)
                if modes and want is not None and want not in modes:
                    r = QMessageBox.question(
                        self, "打印机不支持双面",
                        "「%s」似乎不支持所选的双面模式，将按单面打印。\n"
                        "是否继续？" % name,
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
                    if r != QMessageBox.Yes:
                        return
                    duplex = 0
            except Exception:
                # 能力检测失败不影响打印，按用户选择继续
                pass

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            from print_win32 import print_pages
            # 传生成器而非列表：打印过程中逐页渲染、逐页释放内存
            printed = print_pages(
                name, self._iter_page_images(pages, 300),
                duplex=duplex,
                paper=self.cmb_paper.currentText(),
                orientation=self.cmb_orient.currentText(),
                copies=self.spin_copies.value(),
                grayscale=False,   # 已在渲染时处理
                doc_name="PDF 阅读器",
            )
        except Exception as ex:
            QMessageBox.critical(self, "打印失败", str(ex))
            return
        finally:
            QApplication.restoreOverrideCursor()

        if printed <= 0:
            QMessageBox.warning(self, "提示", "页面渲染失败，无法打印。")
            return

        QMessageBox.information(
            self, "已发送",
            "已向「%s」发送 %d 页打印任务。%s"
            % (name, printed,
               "（双面）" if duplex else ""))
        self.accept()
