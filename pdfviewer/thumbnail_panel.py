from PySide6.QtCore import Qt, QSize, QTimer, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QIcon, QPixmap, QColor
from PySide6.QtWidgets import (QListWidget, QListWidgetItem,
                               QAbstractItemView, QGraphicsOpacityEffect)


class ThumbnailPanel(QListWidget):
    THUMB_W = 108
    THUMB_H = 148

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc = None
        self._rendered = set()
        self._pending = set()
        self._anims = {}
        self.setIconSize(QSize(self.THUMB_W, self.THUMB_H))
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setResizeMode(QListWidget.Adjust)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._schedule)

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
