from PySide6.QtCore import Qt, QSize, QTimer, QPropertyAnimation, QEasingCurve, \
    QPoint, Signal
from PySide6.QtGui import QIcon, QPixmap, QColor
from PySide6.QtWidgets import (QListWidget, QListWidgetItem, QMenu,
                               QAbstractItemView, QGraphicsOpacityEffect)


class ThumbnailPanel(QListWidget):
    """左侧缩略图面板。

    支持 Ctrl / Shift 多选（为「导出所选页」提供选区），
    并在缩略图上提供右键菜单：导出所选页为 PDF、导出当前页为图片等。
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
        self.setIconSize(QSize(self.THUMB_W, self.THUMB_H))
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 多选：Ctrl 逐个加选，Shift 区间连选。
        # 设为 ExtendedSelection 后，单击空白处会清空选区，
        # 而翻页高亮仍走 setCurrentRow()，两者互不干扰。
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setResizeMode(QListWidget.Adjust)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._schedule)

    # ---------- 选区 ----------
    def selected_pages(self):
        """返回当前选中的 1-based 页号列表（升序、去重）。"""
        pages = []
        for item in self.selectedItems():
            idx = item.data(Qt.UserRole)
            if idx is not None:
                pages.append(int(idx) + 1)
        return sorted(set(pages))

    def clear_selection(self):
        """清空多选选区（不影响 currentRow 之外的高亮逻辑）。"""
        self.clearSelection()

    def _page_at(self, pos):
        """返回 pos 处缩略图对应的 1-based 页号，没有则为 None。"""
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
        selected = self.selected_pages()
        # 在未选中的缩略图上右键：把选区改成这一页，符合直觉
        if clicked not in selected:
            self.clearSelection()
            item = self.itemAt(pos)
            if item is not None:
                item.setSelected(True)
            selected = [clicked]

        menu = QMenu(self)
        if len(selected) > 1:
            a_pdf = menu.addAction("导出所选 %d 页为 PDF…" % len(selected))
            a_img = menu.addAction("导出所选 %d 页为图片…" % len(selected))
        else:
            a_pdf = menu.addAction("导出第 %d 页为 PDF…" % selected[0])
            a_img = menu.addAction("导出第 %d 页为图片…" % selected[0])
        menu.addSeparator()
        a_copy = menu.addAction("复制页码")

        chosen = menu.exec(self.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == a_pdf:
            self.export_pdf_requested.emit(selected)
        elif chosen == a_img:
            self.export_image_requested.emit(selected)
        elif chosen == a_copy:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(
                ",".join(str(p) for p in selected))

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
