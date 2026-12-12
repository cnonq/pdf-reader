"""缩略图面板。

每一项是一个自定义 widget（_ThumbItem），自己负责排版与绘制：
    缩略图（固定尺寸，绝不拉伸）
      页码（居中）
      勾选框（勾选模式下显示，水平居中，位于页码正下方）

为什么不用 QListWidget + QStyledItemDelegate：
1. delegate 的 sizeHint 改高度会让 Qt 把图标一起拉伸，缩略图变形；
2. Qt 的 check indicator 画在项左侧、图标之前，且 super().paint()
   内部会重新 initStyleOption 把它填回来，抹不掉；
3. 勾选框位置只能靠 option.rect 推算，很容易落到项的右下角。

改成自定义 widget 后，布局完全由自己控制，三者互不干扰。
"""

from PySide6.QtCore import Qt, QSize, QTimer, QRect, QPoint, Signal, QEvent
from PySide6.QtGui import QIcon, QPixmap, QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import (QListWidget, QListWidgetItem, QMenu,
                               QAbstractItemView, QWidget, QVBoxLayout,
                               QHBoxLayout, QLabel, QApplication)


# 布局常量（逻辑像素）
CHECK_BOX = 18          # 勾选框边长
CHECK_TOP_GAP = 5       # 勾选框与页码文字的间距
PAGE_GAP = 3            # 页码与缩略图底边的间距
ITEM_PADDING = 4        # 项内四周留白
ITEM_SPACING = 6        # 项与项之间的间距（由 QListWidget 的 spacing 控制）


class _ThumbItem(QWidget):
    """单个缩略图项：缩略图 + 页码 + （可选）勾选框，垂直居中排列。"""

    clicked = Signal()

    def __init__(self, page_no, thumb_w, thumb_h, parent=None):
        super().__init__(parent)
        self._page_no = page_no
        self._thumb_w = thumb_w
        self._thumb_h = thumb_h
        self._checked = False
        self._show_check = False
        self._selected = False
        self._hover = False
        self._pixmap = None

        self.setMouseTracking(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(ITEM_PADDING, ITEM_PADDING,
                               ITEM_PADDING, ITEM_PADDING)
        lay.setSpacing(0)

        # 缩略图：固定尺寸，不参与拉伸
        self.lbl_thumb = QLabel()
        self.lbl_thumb.setFixedSize(thumb_w, thumb_h)
        self.lbl_thumb.setAlignment(Qt.AlignCenter)
        self.lbl_thumb.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_thumb, 0, Qt.AlignHCenter)

        lay.addSpacing(PAGE_GAP)

        self.lbl_page = QLabel(str(page_no))
        self.lbl_page.setAlignment(Qt.AlignCenter)
        self.lbl_page.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.lbl_page.setStyleSheet("color:#6b6f76; font-size:12px;")
        lay.addWidget(self.lbl_page, 0, Qt.AlignHCenter)

        self.lbl_check = QLabel()
        self.lbl_check.setFixedSize(CHECK_BOX, CHECK_BOX)
        self.lbl_check.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addSpacing(CHECK_TOP_GAP)
        lay.addWidget(self.lbl_check, 0, Qt.AlignHCenter)
        self.lbl_check.hide()

        self._redraw_check()

    # ---------- 状态 ----------
    def page_no(self):
        return self._page_no

    def set_check_visible(self, on):
        on = bool(on)
        if self._show_check == on:
            return
        self._show_check = on
        if not on:
            self._checked = False
        self.lbl_check.setVisible(on)
        self._redraw_check()
        self.updateGeometry()

    def is_checked(self):
        return self._show_check and self._checked

    def set_checked(self, on):
        on = bool(on)
        if not self._show_check:
            on = False
        if self._checked == on:
            return
        self._checked = on
        self._redraw_check()

    def set_selected(self, on):
        on = bool(on)
        if self._selected == on:
            return
        self._selected = on
        self.update()

    def check_rect(self):
        """勾选框在自身坐标系中的矩形（未显示时返回空矩形）。"""
        if not self._show_check:
            return QRect()
        return QRect(self.lbl_check.mapTo(self, QPoint(0, 0)),
                     self.lbl_check.size())

    def set_pixmap(self, pm):
        self._pixmap = pm
        if pm is None or pm.isNull():
            self.lbl_thumb.clear()
            return
        self.lbl_thumb.setPixmap(pm)

    # ---------- 绘制 ----------
    def _redraw_check(self):
        """勾选框：未勾选白底灰边，勾选后整格填充主题蓝 + 白色对勾。"""
        pm = QPixmap(CHECK_BOX, CHECK_BOX)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        box = QRect(0, 0, CHECK_BOX, CHECK_BOX).adjusted(0, 0, -1, -1)
        if self._checked:
            p.setPen(QPen(QColor(74, 108, 247), 1.0))
            p.setBrush(QColor(74, 108, 247))
            p.drawRoundedRect(box, 3.0, 3.0)
            pen = QPen(QColor(255, 255, 255), 2.0)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            s = CHECK_BOX
            p.drawLine(QPoint(int(s * 0.28), int(s * 0.52)),
                       QPoint(int(s * 0.44), int(s * 0.68)))
            p.drawLine(QPoint(int(s * 0.44), int(s * 0.68)),
                       QPoint(int(s * 0.74), int(s * 0.34)))
        else:
            p.setPen(QPen(QColor(176, 180, 188), 1.2))
            p.setBrush(QColor(255, 255, 255))
            p.drawRoundedRect(box, 3.0, 3.0)
        p.end()
        self.lbl_check.setPixmap(pm)

    def paintEvent(self, event):
        """只画选中/悬停底色，其余交给子控件。"""
        if not (self._selected or self._hover):
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        if self._selected:
            p.setBrush(QColor(228, 233, 255))
        else:
            p.setBrush(QColor(238, 240, 243))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8.0, 8.0)
        p.end()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        """点在勾选框上：切换勾选；否则忽略事件让 QListWidget 处理翻页。"""
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        if self._show_check:
            hit = self.check_rect().adjusted(-3, -3, 3, 3)
            if hit.contains(event.position().toPoint()):
                self.set_checked(not self._checked)
                event.accept()
                return
        # 必须 ignore：setItemWidget 的子控件默认不接收鼠标事件，
        # QListWidget 才是真正的事件接收者，这里放行才能触发翻页
        event.ignore()


class ThumbnailPanel(QListWidget):
    """左侧缩略图面板。

    多选方式（不依赖组合键）：
    右键菜单勾选「显示页码复选框」后，每项页码正下方出现勾选框，
    直接点勾选框加选/取消；勾完再右键选择导出。
    """

    THUMB_W = 108
    THUMB_H = 148

    export_pdf_requested = Signal(list)
    export_image_requested = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc = None
        self._rendered = set()
        self._pending = set()
        self._check_mode = False
        self._widgets = {}          # row -> _ThumbItem
        self.setIconSize(QSize(self.THUMB_W, self.THUMB_H))
        self.setUniformItemSizes(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setResizeMode(QListWidget.Adjust)
        self.setSpacing(ITEM_SPACING)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.itemClicked.connect(self._on_item_clicked)
        # setItemWidget 的子控件收不到鼠标事件（QListWidget 才是接收者），
        # 所以勾选框的点击必须在 viewport 层面统一拦截。
        self.viewport().installEventFilter(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._schedule)

    # ---------- 项管理 ----------
    def _item_size(self):
        """单项尺寸：缩略图 + 页码（+ 勾选框），宽度取面板可用宽度。"""
        h = (ITEM_PADDING * 2 + self.THUMB_H + PAGE_GAP
             + 20)                    # 20 = 页码文字行高
        if self._check_mode:
            h += CHECK_TOP_GAP + CHECK_BOX
        w = max(self.viewport().width(), self.THUMB_W + ITEM_PADDING * 2)
        return QSize(w, h)

    def _rebuild_sizes(self):
        """勾选模式切换后，所有项的高度要重算。"""
        size = self._item_size()
        for i in range(self.count()):
            item = self.item(i)
            if item is not None:
                item.setSizeHint(size)

    def check_mode(self):
        return self._check_mode

    def set_check_mode(self, on):
        on = bool(on)
        if self._check_mode == on:
            return
        self._check_mode = on
        for w in self._widgets.values():
            w.set_check_visible(on)
        self._rebuild_sizes()
        self.viewport().update()

    def _widget_for(self, row):
        return self._widgets.get(row)

    def _row_of(self, widget):
        for row, w in self._widgets.items():
            if w is widget:
                return row
        return -1

    # ---------- 选区 ----------
    def eventFilter(self, obj, event):
        """在 viewport 上拦截勾选框点击。

        setItemWidget 放进去的子控件不接收鼠标事件，QListWidget 的
        viewport 才是真正的事件接收者，所以勾选框命中判断必须在这里做。
        """
        if obj is self.viewport() and event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton and self._check_mode:
                pos = event.position().toPoint()
                item = self.itemAt(pos)
                if item is not None:
                    row = item.data(Qt.UserRole)
                    wid = self._widgets.get(row)
                    if wid is not None and wid.check_rect():
                        # 换算到 widget 自身坐标系
                        local = wid.mapFrom(self.viewport(), pos)
                        if wid.check_rect().adjusted(
                                -3, -3, 3, 3).contains(local):
                            wid.set_checked(not wid.is_checked())
                            return True
        return super().eventFilter(obj, event)

    def checked_pages(self):
        pages = []
        for row in sorted(self._widgets):
            if self._widgets[row].is_checked():
                pages.append(row + 1)
        return pages

    def checked_count(self):
        return len(self.checked_pages())

    def selected_pages(self):
        if self._check_mode:
            return self.checked_pages()
        item = self.currentItem()
        if item is None:
            return []
        idx = item.data(Qt.UserRole)
        return [] if idx is None else [int(idx) + 1]

    def clear_selection(self):
        for w in self._widgets.values():
            w.set_checked(False)

    def _page_at(self, pos):
        item = self.itemAt(pos)
        if item is None:
            return None
        idx = item.data(Qt.UserRole)
        return None if idx is None else int(idx) + 1

    def _on_item_clicked(self, item):
        """点缩略图本体：翻页（勾选状态不动）。"""
        for row, w in self._widgets.items():
            w.set_selected(self.item(row) is item)

    # ---------- 右键菜单 ----------
    def _on_context_menu(self, pos):
        if self.doc is None or self.count() == 0:
            return
        clicked = self._page_at(pos)
        if clicked is None:
            return

        if self._check_mode:
            pages = self.checked_pages()
            if not pages:
                pages = [clicked]
        else:
            pages = [clicked]

        menu = QMenu(self)
        if len(pages) > 1:
            a_pdf = menu.addAction("导出所选 %d 页为 PDF…" % len(pages))
            a_img = menu.addAction("导出所选 %d 页为图片…" % len(pages))
        else:
            a_pdf = menu.addAction("导出第 %d 页为 PDF…" % pages[0])
            a_img = menu.addAction("导出第 %d 页为图片…" % pages[0])

        menu.addSeparator()
        a_check = menu.addAction("显示页码复选框（可勾选多页）")
        a_check.setCheckable(True)
        a_check.setChecked(self._check_mode)

        chosen = menu.exec(self.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == a_pdf:
            self.export_pdf_requested.emit(list(pages))
        elif chosen == a_img:
            self.export_image_requested.emit(list(pages))
        elif chosen == a_check:
            self.set_check_mode(a_check.isChecked())

    # ---------- 文档 ----------
    def load(self, doc):
        # 同一文档重复加载时直接复用，不要清空列表。
        if doc is not None and getattr(self, "_bound_doc", None) is doc:
            self.doc = doc
            self._schedule()
            return

        self.doc = doc
        self.clear()
        self._rendered.clear()
        self._pending.clear()
        self._widgets.clear()
        if doc is None:
            self._bound_doc = None
            return
        old = getattr(self, "_bound_doc", None)
        if old is not None:
            try:
                old.thumb_ready.disconnect(self._on_thumb)
            except (RuntimeError, TypeError):
                pass
        try:
            doc.thumb_ready.connect(self._on_thumb)
        except (RuntimeError, TypeError):
            pass
        self._bound_doc = doc

        placeholder = self._placeholder_pixmap()
        size = self._item_size()
        for i in range(doc.page_count()):
            item = QListWidgetItem()
            item.setData(Qt.UserRole, i)
            item.setSizeHint(size)
            self.addItem(item)
            w = _ThumbItem(i + 1, self.THUMB_W, self.THUMB_H, self)
            w.set_pixmap(placeholder)
            w.set_check_visible(self._check_mode)
            self.setItemWidget(item, w)
            self._widgets[i] = w
        self._schedule()

    def _placeholder_pixmap(self):
        pm = QPixmap(self.THUMB_W, self.THUMB_H)
        pm.fill(QColor(228, 230, 234))
        return pm

    def _schedule(self):
        self._timer.start()

    def _render_visible(self):
        if self.doc is None or self.count() == 0:
            return
        vp = self.viewport().rect()
        for i in range(self.count()):
            item = self.item(i)
            r = self.visualItemRect(item)
            if r.bottom() < vp.top() - 300:
                continue
            if r.top() > vp.bottom() + 300:
                break
            if i in self._rendered or i in self._pending:
                continue
            self._pending.add(i)
            self.doc.render_thumbnail(i, self.THUMB_W * 2)

    def _on_thumb(self, index, img):
        self._pending.discard(index)
        if img is None or img.isNull():
            return
        w = self._widgets.get(index)
        if w is None:
            return
        pm = QPixmap.fromImage(img).scaled(
            self.THUMB_W, self.THUMB_H,
            Qt.KeepAspectRatio, Qt.SmoothTransformation)
        w.set_pixmap(pm)
        self._rendered.add(index)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 面板宽度变了，项宽要跟着变
        if self.count():
            self._rebuild_sizes()

    def index_of(self, item):
        return item.data(Qt.UserRole) if item is not None else -1

    def highlight_page(self, index):
        if 0 <= index < self.count():
            self.setCurrentRow(index)
            for row, w in self._widgets.items():
                w.set_selected(row == index)
