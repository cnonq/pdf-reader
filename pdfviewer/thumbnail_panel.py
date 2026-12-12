"""缩略图面板。

布局保持与原版一致：缩略图占满整项，页码在项的右上角。
勾选模式开启时，在页码正下方多画一个勾选框（水平方向与页码左对齐）。

实现方式：QListWidgetItem 的图标铺满整项，页码与勾选框由
_ThumbDelegate 画在图标之上。这样缩略图尺寸与位置完全不变，
不会出现"改一处坏一处"的连锁反应。
"""

from PySide6.QtCore import Qt, QSize, QTimer, QRect, QPoint, Signal, QEvent
from PySide6.QtGui import QIcon, QPixmap, QColor, QPainter, QPen
from PySide6.QtWidgets import (QListWidget, QListWidgetItem, QMenu,
                               QAbstractItemView, QStyledItemDelegate,
                               QStyleOptionViewItem)


# 勾选框尺寸与留白（逻辑像素）
CHECK_BOX = 18          # 勾选框边长
PAGE_RIGHT_GAP = 4      # 页码/勾选框与项右边缘的间距
PAGE_TOP_GAP = 4        # 页码与项上边缘的间距
CHECK_TOP_GAP = 6       # 勾选框与页码的间距


class _ThumbDelegate(QStyledItemDelegate):
    """在缩略图上叠加页码（右上角）与勾选框（页码正下方）。

    页码位置与原版一致：项的右上角。勾选框放在页码下方、
    与页码右对齐，这样两者构成一列，不破坏原有排版。
    """

    def __init__(self, panel):
        super().__init__(panel)
        self._panel = panel

    # ---------- 几何 ----------
    def _page_rect(self, item_rect, fm):
        """页码文字的矩形：与原版一致，位于项的右上角。"""
        text = self._panel.page_text()
        w = fm.horizontalAdvance(text) + 2
        h = fm.height()
        x = item_rect.right() - w - PAGE_RIGHT_GAP
        y = item_rect.top() + PAGE_TOP_GAP
        return QRect(x, y, w, h)

    def _check_rect(self, item_rect, fm):
        """勾选框的矩形：页码正下方，与页码右对齐。"""
        page = self._page_rect(item_rect, fm)
        x = item_rect.right() - CHECK_BOX - PAGE_RIGHT_GAP
        y = page.bottom() + CHECK_TOP_GAP
        return QRect(x, y, CHECK_BOX, CHECK_BOX)

    # ---------- 绘制 ----------
    def paint(self, painter, option, index):
        # 页码由 item 的文字负责（与原版完全一致），这里只叠加勾选框
        super().paint(painter, option, index)

        if not self._panel.check_mode():
            return
        row = index.row()
        fm = option.fontMetrics
        # 页码文字与 item 的文字一致，宽度按它估算
        page_no = index.data(Qt.UserRole)
        self._panel._current_page_text = (
            str(int(page_no) + 1) if page_no is not None else "")
        box = self._check_rect(option.rect, fm)
        checked = self._panel.is_row_checked(row)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if checked:
            # 勾选后整格填充主题蓝 + 白色对勾
            painter.setPen(QPen(QColor(74, 108, 247), 1.0))
            painter.setBrush(QColor(74, 108, 247))
            painter.drawRoundedRect(box, 3.0, 3.0)
            pen = QPen(QColor(255, 255, 255), 2.0)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            s = CHECK_BOX
            painter.drawLine(QPoint(int(box.x() + s * 0.28),
                                    int(box.y() + s * 0.52)),
                             QPoint(int(box.x() + s * 0.44),
                                    int(box.y() + s * 0.68)))
            painter.drawLine(QPoint(int(box.x() + s * 0.44),
                                    int(box.y() + s * 0.68)),
                             QPoint(int(box.x() + s * 0.74),
                                    int(box.y() + s * 0.34)))
        else:
            painter.setPen(QPen(QColor(176, 180, 188), 1.2))
            painter.setBrush(QColor(255, 255, 255))
            painter.drawRoundedRect(box, 3.0, 3.0)
        painter.restore()


class ThumbnailPanel(QListWidget):
    """左侧缩略图面板。

    多选方式（不依赖组合键）：
    右键菜单勾选「显示页码复选框」后，页码正下方出现勾选框，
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
        self._checked = set()        # 已勾选的行号（0-based）
        self.setIconSize(QSize(self.THUMB_W, self.THUMB_H))
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setResizeMode(QListWidget.Adjust)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.setItemDelegate(_ThumbDelegate(self))
        # 勾选框点击必须在 viewport 上拦截（item 本身不接收鼠标事件）
        self.viewport().installEventFilter(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._schedule)

    # ---------- 供 delegate 查询 ----------
    def page_text(self):
        """delegate 绘制时要对齐的页码文字。

        item 的文字本身已由 Qt 画在右上角，这里只用于估算其宽度，
        以便把勾选框放在它正下方。
        """
        return self._current_page_text

    def check_mode(self):
        return self._check_mode

    def is_row_checked(self, row):
        return row in self._checked

    # ---------- 勾选模式 ----------
    def set_check_mode(self, on):
        on = bool(on)
        if self._check_mode == on:
            return
        self._check_mode = on
        if not on:
            self._checked.clear()
        self.viewport().update()

    def _check_rect_for_row(self, row):
        """某行勾选框在 viewport 坐标系中的矩形。"""
        item = self.item(row)
        if item is None:
            return None
        r = self.visualItemRect(item)
        if r.isEmpty():
            return None
        fm = self.fontMetrics()
        text = str(row + 1)
        page = QRect(
            r.right() - fm.horizontalAdvance(text) - 2 - PAGE_RIGHT_GAP,
            r.top() + PAGE_TOP_GAP,
            fm.horizontalAdvance(text) + 2,
            fm.height())
        x = r.right() - CHECK_BOX - PAGE_RIGHT_GAP
        y = page.bottom() + CHECK_TOP_GAP
        return QRect(x, y, CHECK_BOX, CHECK_BOX)
    def eventFilter(self, obj, event):
        """拦截勾选框点击：切换勾选，不触发翻页。"""
        if obj is self.viewport() and event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton and self._check_mode:
                pos = event.position().toPoint()
                item = self.itemAt(pos)
                if item is not None:
                    row = int(item.data(Qt.UserRole))
                    box = self._check_rect_for_row(row)
                    if box is not None and box.adjusted(
                            -3, -3, 3, 3).contains(pos):
                        if row in self._checked:
                            self._checked.discard(row)
                        else:
                            self._checked.add(row)
                        self.viewport().update()
                        return True
        return super().eventFilter(obj, event)

    # ---------- 选区 ----------
    def checked_pages(self):
        return sorted(r + 1 for r in self._checked)

    def checked_count(self):
        return len(self._checked)

    def selected_pages(self):
        if self._check_mode:
            return self.checked_pages()
        item = self.currentItem()
        if item is None:
            return []
        idx = item.data(Qt.UserRole)
        return [] if idx is None else [int(idx) + 1]

    def clear_selection(self):
        self._checked.clear()
        self.viewport().update()

    def _page_at(self, pos):
        item = self.itemAt(pos)
        if item is None:
            return None
        idx = item.data(Qt.UserRole)
        return None if idx is None else int(idx) + 1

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
        self._checked.clear()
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
        placeholder = self._placeholder_icon()
        for i in range(doc.page_count()):
            # 页码保持原版的 item 文字，位置与样式完全不变
            item = QListWidgetItem(placeholder, "%d" % (i + 1))
            item.setData(Qt.UserRole, i)
            item.setTextAlignment(Qt.AlignHCenter)
            self.addItem(item)
        self._schedule()

    def _placeholder_icon(self):
        pm = QPixmap(self.THUMB_W, self.THUMB_H)
        pm.fill(QColor(228, 230, 234))
        return QIcon(pm)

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
        if index < 0 or index >= self.count():
            return
        pm = QPixmap.fromImage(img)
        scaled = pm.scaled(self.THUMB_W, self.THUMB_H,
                           Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.item(index).setIcon(QIcon(scaled))
        self._rendered.add(index)

    def index_of(self, item):
        return item.data(Qt.UserRole) if item is not None else -1

    def highlight_page(self, index):
        if 0 <= index < self.count():
            self.setCurrentRow(index)

    # delegate 绘制时用来估算页码宽度（每行绘制前由 paint 更新）
    _current_page_text = "1"
