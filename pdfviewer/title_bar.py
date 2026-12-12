import math

from PySide6.QtCore import (Qt, Signal, QSize, QPoint, QPointF, QRectF,
                            QEvent)
from PySide6.QtGui import (QIcon, QColor, QPainter, QPixmap, QPen,
                           QPainterPath)
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QLabel, QTabBar,
                               QToolButton, QSizePolicy, QStyle,
                               QStylePainter, QStyleOptionTab, QApplication)


def _glyph(kind, size=12, color="#3c3f44"):
    """矢量绘制图标，避免字体符号在不同环境显示异常。

    结果按 (kind, size, color) 记忆化：启动时工具栏与标题栏会绘制 20 多个
    同样的图标，每次都重画一遍 QPixmap 白白花掉 1~1.6ms。
    """
    key = (kind, size, color)
    cached = _GLYPH_CACHE.get(key)
    if cached is not None:
        return cached
    pm = _draw_glyph(kind, size, color)
    icon = QIcon(pm)
    _GLYPH_CACHE[key] = icon
    return icon


_GLYPH_CACHE = {}


def _draw_glyph(kind, size=12, color="#3c3f44"):
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(2, 2)
    pen = QPen(QColor(color))
    pen.setWidthF(1.25)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    s = float(size)

    if kind == "min":
        p.drawLine(QPointF(s * 0.22, s * 0.5), QPointF(s * 0.78, s * 0.5))
    elif kind == "max":
        p.drawRect(QRectF(s * 0.24, s * 0.24, s * 0.52, s * 0.52))
    elif kind == "restore":
        p.drawRect(QRectF(s * 0.22, s * 0.34, s * 0.44, s * 0.44))
        path = QPainterPath()
        path.moveTo(s * 0.34, s * 0.24)
        path.lineTo(s * 0.78, s * 0.24)
        path.lineTo(s * 0.78, s * 0.68)
        p.drawPath(path)
    elif kind == "close":
        p.drawLine(QPointF(s * 0.26, s * 0.26), QPointF(s * 0.74, s * 0.74))
        p.drawLine(QPointF(s * 0.74, s * 0.26), QPointF(s * 0.26, s * 0.74))
    elif kind == "menu":
        for i in range(3):
            y = s * (0.3 + i * 0.2)
            p.drawLine(QPointF(s * 0.2, y), QPointF(s * 0.8, y))
    elif kind == "plus":
        p.drawLine(QPointF(s * 0.5, s * 0.24), QPointF(s * 0.5, s * 0.76))
        p.drawLine(QPointF(s * 0.24, s * 0.5), QPointF(s * 0.76, s * 0.5))
    elif kind == "settings":
        cx, cy = s * 0.5, s * 0.5
        p.drawEllipse(QRectF(cx - s * 0.15, cy - s * 0.15, s * 0.3, s * 0.3))
        for i in range(8):
            a = math.pi * 2 * i / 8.0
            p.drawLine(
                QPointF(cx + math.cos(a) * s * 0.26,
                        cy + math.sin(a) * s * 0.26),
                QPointF(cx + math.cos(a) * s * 0.39,
                        cy + math.sin(a) * s * 0.39))
    elif kind == "home":
        path = QPainterPath()
        path.moveTo(s * 0.5, s * 0.18)
        path.lineTo(s * 0.84, s * 0.46)
        path.lineTo(s * 0.84, s * 0.82)
        path.lineTo(s * 0.16, s * 0.82)
        path.lineTo(s * 0.16, s * 0.46)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "folder":
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.3)
        path.lineTo(s * 0.42, s * 0.3)
        path.lineTo(s * 0.5, s * 0.4)
        path.lineTo(s * 0.86, s * 0.4)
        path.lineTo(s * 0.86, s * 0.78)
        path.lineTo(s * 0.14, s * 0.78)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "image":
        p.drawRect(QRectF(s * 0.16, s * 0.24, s * 0.68, s * 0.52))
        p.drawEllipse(QRectF(s * 0.27, s * 0.33, s * 0.11, s * 0.11))
        path = QPainterPath()
        path.moveTo(s * 0.22, s * 0.72)
        path.lineTo(s * 0.43, s * 0.48)
        path.lineTo(s * 0.57, s * 0.6)
        path.lineTo(s * 0.69, s * 0.5)
        path.lineTo(s * 0.8, s * 0.72)
        p.drawPath(path)
    elif kind == "exit":
        p.drawLine(QPointF(s * 0.24, s * 0.5), QPointF(s * 0.64, s * 0.5))
        path = QPainterPath()
        path.moveTo(s * 0.5, s * 0.34)
        path.lineTo(s * 0.68, s * 0.5)
        path.lineTo(s * 0.5, s * 0.66)
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.34, s * 0.22), QPointF(s * 0.34, s * 0.78))
    elif kind == "zoom_in":
        p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.5, s * 0.5))
        p.drawLine(QPointF(s * 0.62, s * 0.62), QPointF(s * 0.84, s * 0.84))
        p.drawLine(QPointF(s * 0.31, s * 0.41), QPointF(s * 0.51, s * 0.41))
        p.drawLine(QPointF(s * 0.41, s * 0.31), QPointF(s * 0.41, s * 0.51))
    elif kind == "zoom_out":
        p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.5, s * 0.5))
        p.drawLine(QPointF(s * 0.62, s * 0.62), QPointF(s * 0.84, s * 0.84))
        p.drawLine(QPointF(s * 0.31, s * 0.41), QPointF(s * 0.51, s * 0.41))
    elif kind == "fit_width":
        p.drawLine(QPointF(s * 0.12, s * 0.5), QPointF(s * 0.88, s * 0.5))
        path = QPainterPath()
        path.moveTo(s * 0.28, s * 0.32)
        path.lineTo(s * 0.12, s * 0.5)
        path.lineTo(s * 0.28, s * 0.68)
        p.drawPath(path)
        path2 = QPainterPath()
        path2.moveTo(s * 0.72, s * 0.32)
        path2.lineTo(s * 0.88, s * 0.5)
        path2.lineTo(s * 0.72, s * 0.68)
        p.drawPath(path2)
    elif kind == "fit_page":
        p.drawRect(QRectF(s * 0.2, s * 0.16, s * 0.6, s * 0.68))
        p.drawLine(QPointF(s * 0.32, s * 0.34), QPointF(s * 0.68, s * 0.34))
        p.drawLine(QPointF(s * 0.32, s * 0.5), QPointF(s * 0.68, s * 0.5))
        p.drawLine(QPointF(s * 0.32, s * 0.66), QPointF(s * 0.56, s * 0.66))
    elif kind == "print":
        p.drawRect(QRectF(s * 0.22, s * 0.12, s * 0.56, s * 0.24))
        p.drawRect(QRectF(s * 0.12, s * 0.36, s * 0.76, s * 0.32))
        p.drawRect(QRectF(s * 0.22, s * 0.6, s * 0.56, s * 0.28))
    elif kind == "undo":
        path = QPainterPath()
        path.moveTo(s * 0.28, s * 0.42)
        path.lineTo(s * 0.56, s * 0.42)
        path.cubicTo(s * 0.8, s * 0.42, s * 0.8, s * 0.74, s * 0.56, s * 0.74)
        path.lineTo(s * 0.34, s * 0.74)
        p.drawPath(path)
        path2 = QPainterPath()
        path2.moveTo(s * 0.4, s * 0.28)
        path2.lineTo(s * 0.24, s * 0.42)
        path2.lineTo(s * 0.4, s * 0.56)
        p.drawPath(path2)
    elif kind == "redo":
        path = QPainterPath()
        path.moveTo(s * 0.72, s * 0.42)
        path.lineTo(s * 0.44, s * 0.42)
        path.cubicTo(s * 0.2, s * 0.42, s * 0.2, s * 0.74, s * 0.44, s * 0.74)
        path.lineTo(s * 0.66, s * 0.74)
        p.drawPath(path)
        path2 = QPainterPath()
        path2.moveTo(s * 0.6, s * 0.28)
        path2.lineTo(s * 0.76, s * 0.42)
        path2.lineTo(s * 0.6, s * 0.56)
        p.drawPath(path2)
    elif kind == "sidebar":
        p.drawRect(QRectF(s * 0.16, s * 0.2, s * 0.68, s * 0.6))
        p.drawLine(QPointF(s * 0.38, s * 0.2), QPointF(s * 0.38, s * 0.8))
    elif kind == "save":
        p.drawRect(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64))
        p.drawRect(QRectF(s * 0.32, s * 0.18, s * 0.36, s * 0.24))
        p.drawRect(QRectF(s * 0.28, s * 0.54, s * 0.44, s * 0.28))
    elif kind == "pen":
        path = QPainterPath()
        path.moveTo(s * 0.72, s * 0.14)
        path.lineTo(s * 0.86, s * 0.28)
        path.lineTo(s * 0.38, s * 0.76)
        path.lineTo(s * 0.18, s * 0.82)
        path.lineTo(s * 0.24, s * 0.62)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "eraser":
        path = QPainterPath()
        path.moveTo(s * 0.16, s * 0.62)
        path.lineTo(s * 0.5, s * 0.22)
        path.lineTo(s * 0.84, s * 0.5)
        path.lineTo(s * 0.56, s * 0.78)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.42, s * 0.36), QPointF(s * 0.7, s * 0.6))
    elif kind == "note":
        p.drawRect(QRectF(s * 0.2, s * 0.16, s * 0.6, s * 0.68))
        p.drawLine(QPointF(s * 0.32, s * 0.36), QPointF(s * 0.68, s * 0.36))
        p.drawLine(QPointF(s * 0.32, s * 0.52), QPointF(s * 0.68, s * 0.52))
        p.drawLine(QPointF(s * 0.32, s * 0.68), QPointF(s * 0.52, s * 0.68))
    elif kind == "ocr":
        p.drawRect(QRectF(s * 0.14, s * 0.22, s * 0.5, s * 0.5))
        p.drawLine(QPointF(s * 0.24, s * 0.36), QPointF(s * 0.54, s * 0.36))
        p.drawLine(QPointF(s * 0.24, s * 0.5), QPointF(s * 0.54, s * 0.5))
        p.drawLine(QPointF(s * 0.24, s * 0.64), QPointF(s * 0.44, s * 0.64))
        p.drawLine(QPointF(s * 0.62, s * 0.62), QPointF(s * 0.84, s * 0.62))
        p.drawLine(QPointF(s * 0.73, s * 0.51), QPointF(s * 0.73, s * 0.73))
    elif kind == "color":
        p.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64))
    elif kind == "copy":
        p.drawRect(QRectF(s * 0.3, s * 0.3, s * 0.5, s * 0.5))
        path = QPainterPath()
        path.moveTo(s * 0.2, s * 0.62)
        path.lineTo(s * 0.2, s * 0.2)
        path.lineTo(s * 0.62, s * 0.2)
        p.drawPath(path)
    elif kind == "export":
        # 图形要撑满 0.14~0.86，与其他图标（folder/save 等）视觉大小一致。
        # 早先只画在 0.18~0.84 且主体偏窄，16px 画布下实测只有 12px 高，
        # 放在工具栏里明显比其他按钮小一圈。
        p.drawRect(QRectF(s * 0.14, s * 0.24, s * 0.44, s * 0.52))
        p.drawLine(QPointF(s * 0.27, s * 0.40), QPointF(s * 0.45, s * 0.40))
        p.drawLine(QPointF(s * 0.27, s * 0.56), QPointF(s * 0.45, s * 0.56))
        path = QPainterPath()
        path.moveTo(s * 0.48, s * 0.66)
        path.lineTo(s * 0.68, s * 0.44)
        path.lineTo(s * 0.88, s * 0.66)
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.68, s * 0.44), QPointF(s * 0.68, s * 0.88))
    elif kind == "trash":
        p.drawLine(QPointF(s * 0.2, s * 0.28), QPointF(s * 0.8, s * 0.28))
        p.drawLine(QPointF(s * 0.4, s * 0.18), QPointF(s * 0.6, s * 0.18))
        path = QPainterPath()
        path.moveTo(s * 0.26, s * 0.28)
        path.lineTo(s * 0.32, s * 0.84)
        path.lineTo(s * 0.68, s * 0.84)
        path.lineTo(s * 0.74, s * 0.28)
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.44, s * 0.4), QPointF(s * 0.44, s * 0.72))
        p.drawLine(QPointF(s * 0.56, s * 0.4), QPointF(s * 0.56, s * 0.72))
    p.end()
    return pm


class _TabBar(QTabBar):
    """标签栏：文字左对齐，长文件名不会遮住左侧信息。

    额外提供两个首页状态下的能力（QTabBar 自身没有）：

    1. ``tab_clicked``：点击标签时**总是**发出。
       QTabBar 只在 currentIndex 真正变化时才发 currentChanged。回到首页时
       我们无法把 currentIndex 置为 -1（QTabBar 的最小索引是 0，传入 -1 会被
       直接忽略），于是"刚才打开的那个标签"仍是 currentIndex，用户再点它
       不会产生任何信号——这正是"点 + 回首页后 PDF 点不开"的根因。
       靠这个信号把丢失的那一次切换补回来。

    2. ``set_home_mode()``：首页状态下让所有标签都不显示为选中。
       否则首页明明没有文档在显示，标签栏却高亮着某个标签，
       用户会以为还停在那个文档里。
    """

    tab_clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._home_mode = False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            idx = self.tabAt(event.position().toPoint())
            if idx >= 0:
                # 必须在 super() 之前发出：super() 内部才会真正切换
                # currentIndex，晚了就分不清"点击"与"索引变化"了。
                self.tab_clicked.emit(idx)
        super().mousePressEvent(event)

    def set_home_mode(self, on):
        """首页状态：所有标签都不显示为选中。"""
        on = bool(on)
        if self._home_mode == on:
            return
        self._home_mode = on
        self.update()

    def paintEvent(self, event):
        painter = QStylePainter(self)
        opt = QStyleOptionTab()
        for i in range(self.count()):
            self.initStyleOption(opt, i)
            # 文字左对齐
            opt.textAlignment = Qt.AlignLeft | Qt.AlignVCenter
            if self._home_mode:
                opt.state &= ~QStyle.State_Selected
            painter.drawControl(QStyle.CE_TabBarTabShape, opt)
            painter.drawControl(QStyle.CE_TabBarTabLabel, opt)


class TitleBar(QWidget):
    """WPS 风格标题栏：应用图标 + 菜单 + 标签页 + 窗口按钮。"""

    tab_changed = Signal(int)
    tab_clicked = Signal(int)
    tab_close_requested = Signal(int)
    tab_moved = Signal(int, int)
    new_tab_requested = Signal()
    menu_requested = Signal(QPoint)
    settings_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(42)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 0, 0)
        lay.setSpacing(4)

        self.icon = QLabel()
        self.icon.setFixedSize(22, 22)
        self.icon.setScaledContents(True)
        lay.addWidget(self.icon)

        self.menu_btn = QToolButton()
        self.menu_btn.setIcon(_glyph("menu", 16))
        self.menu_btn.setIconSize(QSize(16, 16))
        self.menu_btn.setObjectName("MenuBtn")
        self.menu_btn.setToolTip("菜单")
        self.menu_btn.setCursor(Qt.PointingHandCursor)
        self.menu_btn.setFixedSize(34, 34)
        self.menu_btn.clicked.connect(self._show_menu)
        lay.addWidget(self.menu_btn)

        self.tabs = _TabBar()
        self.tabs.setObjectName("MainTabs")
        self.tabs.setExpanding(False)
        self.tabs.setMovable(True)
        self.tabs.setDrawBase(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.ElideRight)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.tabs.tab_clicked.connect(self.tab_clicked)
        self.tabs.tabMoved.connect(self.tab_moved)
        self.tabs.tabBarDoubleClicked.connect(self._on_double_click)
        # 无标签时宽度收缩为 0，使 + 紧贴左侧，而不是被 stretch 推到中间
        self.tabs.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        lay.addWidget(self.tabs, 0)

        # 标签栏与 + 之间留出间距，避免最右侧标签的关闭按钮被遮挡
        lay.addSpacing(6)

        self.new_btn = QToolButton()
        self.new_btn.setIcon(_glyph("plus", 16))
        self.new_btn.setIconSize(QSize(16, 16))
        self.new_btn.setObjectName("NewTabBtn")
        self.new_btn.setToolTip("新建标签页（首页）")
        self.new_btn.setCursor(Qt.PointingHandCursor)
        self.new_btn.setFixedSize(30, 30)
        self.new_btn.clicked.connect(self.new_tab_requested)
        lay.addWidget(self.new_btn)

        lay.addStretch(1)

        self.btn_min = self._win_button("min", "最小化", self._minimize)
        self.btn_max = self._win_button("max", "最大化", self._toggle_max)
        self.btn_close = self._win_button("close", "关闭", self._close, close=True)
        lay.addWidget(self.btn_min)
        lay.addWidget(self.btn_max)
        lay.addWidget(self.btn_close)

        self._update_tabs_visibility()

        # hover 校正：拖动标签时 Qt 内部处理所有鼠标事件，装在标签栏或
        # 按钮上的过滤器一律收不到（实测 0 个 MouseMove）。
        # 只有装在 QApplication 上的全局过滤器能拿到，
        # 因此这里注册全局过滤器，收到 MouseMove 就按真实坐标校正。
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    # ---------- 标签管理 ----------
    def set_home_mode(self, on):
        """首页状态：标签栏不显示选中态（配合 tab_clicked 一起使用）。"""
        self.tabs.set_home_mode(on)

    def add_tab(self, title):
        idx = self.tabs.addTab(title)
        self._install_close_button(idx)
        self._update_tabs_visibility()
        return idx

    def remove_tab(self, index):
        self.tabs.removeTab(index)
        self._update_tabs_visibility()

    def _update_tabs_visibility(self):
        # 无标签时隐藏标签栏，使 + 紧贴左侧而非被推到中间
        self.tabs.setVisible(self.tabs.count() > 0)

    def _install_close_button(self, idx):
        # 用容器给按钮留出右边距，避免贴边、被相邻控件遮挡
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 4, 0)
        wl.setSpacing(0)

        btn = QToolButton()
        btn.setIcon(_glyph("close", 10, "#6b6f76"))
        btn.setIconSize(QSize(10, 10))
        btn.setFixedSize(16, 16)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip("关闭")
        btn.setStyleSheet(
            "QToolButton{background:transparent;border:none;border-radius:4px;}"
            "QToolButton:hover{background:#d8dbe0;}")
        btn.clicked.connect(lambda: self._emit_close(btn))

        wl.addWidget(btn)
        self.tabs.setTabButton(idx, QTabBar.RightSide, wrap)

    def _emit_close(self, btn):
        # 通过容器反查当前索引，标签拖动后依然正确
        target = btn.parent()
        for i in range(self.tabs.count()):
            if self.tabs.tabButton(i, QTabBar.RightSide) is target:
                self.tab_close_requested.emit(i)
                return

    # ---------- 窗口按钮 ----------
    def _win_button(self, kind, tip, slot, close=False):
        b = QToolButton()
        b.setIcon(_glyph(kind, 16))
        b.setIconSize(QSize(16, 16))
        b.setObjectName("CloseBtn" if close else "WinBtn")
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedSize(46, 42)
        b.clicked.connect(slot)
        return b

    def set_app_icon(self, icon: QIcon):
        self.icon.setPixmap(icon.pixmap(22, 22))

    def _win(self):
        return self.window()

    def _minimize(self):
        self._win().showMinimized()

    def _toggle_max(self):
        w = self._win()
        if w.isMaximized():
            w.showNormal()
            self.btn_max.setIcon(_glyph("max", 16))
            self.btn_max.setToolTip("最大化")
        else:
            w.showMaximized()
            self.btn_max.setIcon(_glyph("restore", 16))
            self.btn_max.setToolTip("还原")

    def _close(self):
        self._win().close()

    def _show_menu(self):
        self.menu_requested.emit(
            self.menu_btn.mapToGlobal(QPoint(0, self.menu_btn.height())))
        # 菜单是模态 exec()，期间鼠标被菜单抓住，关闭后按钮收不到
        # Leave 事件，hover 底色会一直残留（实测关闭后底色仍为 #e8eaee）。
        # 关闭后主动清掉 hoverOn；鼠标若真的还停在按钮上，
        # 下一次 MouseMove 事件会立刻把它设回来。
        self.menu_btn.setProperty("hoverOn", "0")
        self.menu_btn.style().unpolish(self.menu_btn)
        self.menu_btn.style().polish(self.menu_btn)
        self.menu_btn.update()

    def _refresh_hover(self, btn, global_pos):
        """按鼠标位置刷新按钮的 hover 状态。

        Qt 在弹出菜单、拖动标签等场景下会吞掉 Enter/Leave 事件，
        导致按钮的 hover 样式与真实鼠标位置不符（"菜单关了小方格还在"
        或"滑到加号上却没反应"）。

        不用 WA_UnderMouse：那是 Qt 内部属性，手动改它不会让样式表重算。
        改用动态属性 hoverOn，由样式表 QToolButton[hoverOn="1"] 接管。
        """
        pos = btn.mapFromGlobal(global_pos)
        inside = btn.rect().contains(pos)
        want = "1" if inside else "0"
        if btn.property("hoverOn") == want:
            return          # 状态已正确，不必重算样式
        btn.setProperty("hoverOn", want)
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        btn.update()

    def eventFilter(self, obj, event):
        """用全局鼠标移动事件驱动 hover 状态。

        拖动标签时 Qt 在 QTabBar 内部消化所有鼠标事件，装在标签栏或
        按钮上的过滤器一律收不到（实测 0 个 MouseMove），只有装在
        QApplication 上的过滤器能拿到。

        这里刻意不用定时器读 QCursor.pos() 兜底：鼠标不动时它读到的是
        上一次的位置，会把事件刚设好的正确状态改回去（实测拖到加号上
        0.2 秒后底色被定时器清掉）。
        """
        if event.type() == QEvent.MouseMove:
            try:
                gp = event.globalPosition().toPoint()
            except AttributeError:
                return super().eventFilter(obj, event)
            for btn in (self.menu_btn, self.new_btn):
                if btn is not None and btn.isVisible():
                    self._refresh_hover(btn, gp)
        return super().eventFilter(obj, event)

    def _on_double_click(self, index):
        if index < 0:
            self._toggle_max()

    # ---------- 拖动窗口 ----------
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._hit_empty(event.position()):
            h = self.window().windowHandle()
            if h is not None:
                h.startSystemMove()
                event.accept()
                # 拖动窗口期间鼠标被系统抓住，松手后同样收不到 Leave。
                # 这里不需要额外处理：拖动结束后鼠标一动就会有
                # MouseMove 事件，全局过滤器会把状态校正回来。
                return
        super().mousePressEvent(event)

    def _hit_empty(self, pos):
        w = self.childAt(pos.toPoint())
        return w is None or w is self
