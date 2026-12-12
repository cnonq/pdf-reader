from PySide6.QtCore import Qt, QSize, QTimer, QPoint, Signal
from PySide6.QtGui import QIcon, QPixmap, QColor
from PySide6.QtWidgets import (QListWidget, QListWidgetItem, QMenu,
                               QAbstractItemView)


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
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._schedule)

    # ---------- 勾选模式 ----------
    def check_mode(self):
        return self._check_mode

    def set_check_mode(self, on):
        """开启/关闭「页码复选框」。

        注意：QListWidgetItem 默认就带 ItemIsUserCheckable，不能靠摘标志位
        来"关闭"复选框。这里改为显式控制：
        关闭时把 CheckStateRole 置为 None（Qt 收到 None 就不画勾选框），
        开启时恢复为 Unchecked。
        """
        on = bool(on)
        if self._check_mode == on:
            return
        self._check_mode = on
        for i in range(self.count()):
            item = self.item(i)
            if item is None:
                continue
            if on:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked)
            else:
                item.setData(Qt.CheckStateRole, None)
        self.viewport().update()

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
            # 默认不带勾选框（QListWidgetItem 天然带 ItemIsUserCheckable，
            # 把 CheckStateRole 置 None 才不会画出勾选框）
            if not self._check_mode:
                item.setData(Qt.CheckStateRole, None)
            else:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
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
