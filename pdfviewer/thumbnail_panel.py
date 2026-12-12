from PySide6.QtCore import Qt, QSize, QTimer, QPoint, QRect, Signal
from PySide6.QtGui import QIcon, QPixmap, QColor, QPainter, QPen
from PySide6.QtWidgets import (QListWidget, QListWidgetItem, QMenu,
                               QAbstractItemView, QStyledItemDelegate,
                               QStyleOptionViewItem, QStyle)


# 复选框尺寸与留白（逻辑像素）
CHECK_BOX = 16          # 勾选框边长
CHECK_GAP = 4           # 勾选框与右侧边缘的间距
CHECK_TOP_GAP = 4       # 勾选框与页码文字的间距


class _ThumbDelegate(QStyledItemDelegate):
    """缩略图项的绘制：把复选框画在「右侧、页码下方」。

    Qt 默认把复选框画在项的左侧、图标之前，与「页码在下方居中」的布局
    冲突。这里自己画：文字照常居中显示在缩略图下方，勾选框单独落在
    文字下方的右侧。
    """

    def __init__(self, panel):
        super().__init__(panel)
        self._panel = panel

    def sizeHint(self, option, index):
        # 勾选模式下要给勾选框额外留出一行高度
        size = super().sizeHint(option, index)
        if self._panel.check_mode():
            size.setHeight(size.height() + CHECK_BOX + CHECK_TOP_GAP + 2)
        return size

    def _check_rect(self, option):
        """勾选框在项矩形内的位置：贴右侧、位于文字下方。"""
        r = option.rect
        x = r.right() - CHECK_BOX - CHECK_GAP
        y = r.bottom() - CHECK_BOX - 2
        return QRect(x, y, CHECK_BOX, CHECK_BOX)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        # 顺序很关键：initStyleOption 会依据 index 重新填回 features 与
        # checkState，把"关掉勾选框"的修改覆盖掉。必须先 init 再抹掉。
        self.initStyleOption(opt, index)
        # 关掉 Qt 自带的勾选框绘制（它画在项左侧、图标之前）
        opt.features &= ~QStyleOptionViewItem.HasCheckIndicator
        opt.checkState = Qt.Unchecked
        super().paint(painter, opt, index)

        if not self._panel.check_mode():
            return
        item = self._panel.item(index.row())
        if item is None:
            return
        box = self._check_rect(option)
        checked = item.checkState() == Qt.Checked
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if checked:
            # 勾选后整格填充主题蓝，与工具栏选中态一致
            painter.setPen(QPen(QColor(74, 108, 247), 1.0))
            painter.setBrush(QColor(74, 108, 247))
            painter.drawRoundedRect(box, 3.0, 3.0)
            # 白色对勾
            pen = QPen(QColor(255, 255, 255), 2.0)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            x0, y0 = box.left(), box.top()
            w = box.width()
            painter.drawLine(
                QPoint(int(x0 + w * 0.26), int(y0 + w * 0.52)),
                QPoint(int(x0 + w * 0.44), int(y0 + w * 0.70)))
            painter.drawLine(
                QPoint(int(x0 + w * 0.44), int(y0 + w * 0.70)),
                QPoint(int(x0 + w * 0.76), int(y0 + w * 0.32)))
        else:
            painter.setPen(QPen(QColor(180, 184, 191), 1.2))
            painter.setBrush(QColor(255, 255, 255))
            painter.drawRoundedRect(box, 3.0, 3.0)
        painter.restore()


class ThumbnailPanel(QListWidget):
    """左侧缩略图面板。

    多选方式（不依赖组合键）：
    右键菜单勾选「显示页码复选框」后，每个缩略图的页码下方会出现一个
    勾选框，直接点勾选框即可加选/取消；勾完再右键选择导出。
    """

    THUMB_W = 108
    THUMB_H = 148

    # 右键菜单动作请求。pages 为 1-based 页号列表。
    export_pdf_requested = Signal(list)
    export_image_requested = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc = None
        self._rendered = set()
        self._pending = set()
        self._anims = {}
        # 勾选模式：开启后每个 item 带复选框
        self._check_mode = False
        self.setIconSize(QSize(self.THUMB_W, self.THUMB_H))
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setResizeMode(QListWidget.Adjust)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        # 自己绘制复选框（右侧、页码下方），不用 Qt 默认的左侧位置
        self._delegate = _ThumbDelegate(self)
        self.setItemDelegate(self._delegate)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._schedule)

    # ---------- 勾选模式 ----------
    def check_mode(self):
        return self._check_mode

    def check_rect_for_row(self, row):
        """返回某行复选框在 viewport 中的矩形；非勾选模式返回 None。"""
        if not self._check_mode:
            return None
        item = self.item(row)
        if item is None:
            return None
        r = self.visualItemRect(item)
        if r.isEmpty():
            return None
        x = r.right() - CHECK_BOX - CHECK_GAP
        y = r.bottom() - CHECK_BOX - 2
        return QRect(x, y, CHECK_BOX, CHECK_BOX)

    def set_check_mode(self, on):
        """开启/关闭「页码复选框」。

        Qt 默认把 indicator 画在项左侧（图标之前），与"页码在下方"的
        布局冲突，所以复选框由 _ThumbDelegate 自己画在右侧页码下方，
        item 上必须摘掉 ItemIsUserCheckable，否则会出现两个勾选框。
        摘掉标志位后 checkState() 仍可正常读写，勾选状态不受影响。
        """
        on = bool(on)
        if self._check_mode == on:
            return
        self._check_mode = on
        for i in range(self.count()):
            item = self.item(i)
            if item is None:
                continue
            flags = item.flags()
            if on:
                # 摘掉标志位：Qt 不再画左侧那个 indicator，
                # 勾选状态仍由 setCheckState/checkState 正常维护
                item.setFlags(flags & ~Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked)
            else:
                item.setFlags(flags & ~Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked)
        # 项高度要跟着变（勾选模式多一行），强制重新布局
        self.setUniformItemSizes(False)
        self.setUniformItemSizes(True)
        self.viewport().update()

    def mousePressEvent(self, event):
        """点在复选框上：直接切换勾选，不触发翻页。"""
        if self._check_mode and event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            item = self.itemAt(pos)
            if item is not None:
                box = self.check_rect_for_row(self.indexFromItem(item).row())
                # 命中范围略放大一点，方便点中小方框
                if box is not None and box.adjusted(-3, -3, 3, 3).contains(pos):
                    new = (Qt.Unchecked if item.checkState() == Qt.Checked
                           else Qt.Checked)
                    item.setCheckState(new)
                    self.viewport().update()
                    event.accept()
                    return
        super().mousePressEvent(event)

    def _item_page(self, item):
        """item 对应的 1-based 页号，无效则为 None。"""
        if item is None:
            return None
        idx = item.data(Qt.UserRole)
        return None if idx is None else int(idx) + 1

    def _page_at(self, pos):
        return self._item_page(self.itemAt(pos))

    def checked_pages(self):
        """返回当前已勾选的 1-based 页号列表（升序、去重）。

        注意：必须用 item.checkState() 判断。item.data(Qt.CheckStateRole)
        返回的是 int，而 Qt.Checked 是枚举对象，两者直接 == 恒为 False。
        """
        pages = []
        for i in range(self.count()):
            item = self.item(i)
            if item is None:
                continue
            # 关闭模式下 CheckStateRole 为 None，checkState() 返回 Unchecked，
            # 这里再叠一层模式判断，避免残留状态被误读为已勾选。
            if not self._check_mode:
                continue
            if item.checkState() == Qt.Checked:
                p = self._item_page(item)
                if p is not None:
                    pages.append(p)
        return sorted(set(pages))

    def checked_count(self):
        return len(self.checked_pages())

    def selected_pages(self):
        """当前要导出的页号列表。

        勾选模式下以勾选为准（这是用户明确表达的选择）；
        非勾选模式下退回普通的多选/当前项。
        """
        if self._check_mode:
            pages = self.checked_pages()
            if pages:
                return pages
            # 没勾任何页：退回到右键点中的那一页（由调用方处理）
            return []
        pages = []
        for item in self.selectedItems():
            p = self._item_page(item)
            if p is not None:
                pages.append(p)
        return sorted(set(pages))

    def clear_selection(self):
        """清空选区与勾选。"""
        self.clearSelection()
        if self._check_mode:
            for i in range(self.count()):
                item = self.item(i)
                if item is not None:
                    item.setCheckState(Qt.Unchecked)
            self.viewport().update()

    # ---------- 右键菜单 ----------
    def _on_context_menu(self, pos):
        if self.doc is None or self.count() == 0:
            return
        clicked_item = self.itemAt(pos)
        clicked = self._item_page(clicked_item)
        if clicked is None:
            return

        if self._check_mode:
            # 勾选模式：以勾选为准；一个都没勾时，视同只导出右键这一页
            pages = self.checked_pages()
            if not pages:
                pages = [clicked]
        else:
            # 普通模式：右键未选中的缩略图时，把选区改成这一页
            pages = self.selected_pages()
            if clicked not in pages:
                self.clearSelection()
                if clicked_item is not None:
                    clicked_item.setSelected(True)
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

    def load(self, doc):
        # 同一文档重复加载时直接复用，不要清空列表。
        # 早先版本先 clear() 再判断是否同一文档，提前 return 后
        # 列表已被清空却没重建，表现为缩略图面板突然变空白。
        # 触发场景：打开 A、B 两个标签，停在 A，关闭 B 时会
        # 对 A 再调一次 load。
        if doc is not None and getattr(self, "_bound_doc", None) is doc:
            self.doc = doc
            self._schedule()
            return

        self.doc = doc
        self.clear()
        self._rendered.clear()
        self._pending.clear()
        self._anims.clear()
        if doc is None:
            # 断开绑定，避免下次打开同一文档时被误判为"同一文档"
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
            item = QListWidgetItem(placeholder, "%d" % (i + 1))
            item.setData(Qt.UserRole, i)
            item.setTextAlignment(Qt.AlignHCenter)
            # 始终摘掉 ItemIsUserCheckable：Qt 默认会把 indicator 画在
            # 左侧，与"页码在下方"的布局冲突。复选框由 delegate 自己画。
            item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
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
        n = self.count()
        for i in range(n):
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
