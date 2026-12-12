"""首页：左侧导航 + 右侧内容区。

左侧：标题「PDF 阅读器」→「打开 PDF 文件」→「转 PDF」
      →「最近」（默认选中）/「本地」（桌面、下载、此电脑）

右侧随左侧选中项变化：
- 最近：按文件修改时间分组（今天 / 昨天 / 7 天内 / 一个月内 / 很久以前）
- 本地：列出所选目录下的 PDF 与文件夹，文件夹可逐层进入，PDF 直接打开
- 转 PDF：弹出独立对话框（图片转 PDF / Word 转 PDF）
"""

import os
import time

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QIcon, QPixmap, QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
    QListWidgetItem, QFileDialog, QMessageBox, QFrame, QStackedWidget,
    QAbstractItemView, QSizePolicy, QDialog
)


# ---------- 图标（矢量绘制，避免字体符号在不同环境显示异常）----------
def _icon(kind, size=16, color="#3c3f44"):
    from title_bar import _glyph
    return _glyph(kind, size, color)


def _folder_icon(size=20, color="#f0b429"):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    s = float(size)
    p.drawRoundedRect(int(s * 0.1), int(s * 0.28),
                      int(s * 0.8), int(s * 0.56), 2, 2)
    p.drawRoundedRect(int(s * 0.1), int(s * 0.18),
                      int(s * 0.36), int(s * 0.2), 2, 2)
    p.end()
    return QIcon(pm)


def _pdf_icon(size=20, color="#e5484d"):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    s = float(size)
    p.drawRoundedRect(int(s * 0.2), int(s * 0.12),
                      int(s * 0.6), int(s * 0.76), 2, 2)
    p.setPen(QPen(QColor(255, 255, 255), 1.6))
    p.drawLine(int(s * 0.32), int(s * 0.42), int(s * 0.68), int(s * 0.42))
    p.drawLine(int(s * 0.32), int(s * 0.58), int(s * 0.68), int(s * 0.58))
    p.end()
    return QIcon(pm)


# ---------- 时间分组 ----------
def _group_of(ts, now=None):
    """把时间戳归入五个时间段之一。"""
    if now is None:
        now = time.time()
    today_start = now - (now % 86400)          # 今天 0 点
    if ts >= today_start:
        return "今天"
    if ts >= today_start - 86400:
        return "昨天"
    if ts >= now - 7 * 86400:
        return "7 天内"
    if ts >= now - 30 * 86400:
        return "一个月内"
    return "很久以前"


GROUP_ORDER = ["今天", "昨天", "7 天内", "一个月内", "很久以前"]

# 排序方式
SORT_OPENED = "opened"       # 按最近打开时间
SORT_MODIFIED = "modified"   # 按文件修改时间


class HomePage(QWidget):
    """首页：左侧导航 + 右侧内容区。"""

    open_pdf_requested = Signal()
    recent_requested = Signal(str)
    clear_recent_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("HomePage")
        self._recent = []
        self._opened = {}            # 路径 -> 最近打开时间戳
        self._sort_mode = SORT_OPENED
        self._cur_dir = None
        self._build_ui()

    # ================= UI =================
    def _build_ui(self):
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- 左侧导航 ----
        nav = QFrame()
        nav.setObjectName("HomeNav")
        nav.setFixedWidth(220)
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(20, 28, 16, 20)
        nl.setSpacing(6)

        title = QLabel("PDF 阅读器")
        title.setObjectName("HomeTitle")
        # QLabel 默认用父控件背景色（这里是 HomePage 的 #f4f5f7），
        # 与导航栏的 #fafbfc 不一致，必须显式指定。
        title.setAttribute(Qt.WA_StyledBackground, True)
        nl.addWidget(title)
        nl.addSpacing(18)

        self.btn_open = QPushButton("打开 PDF 文件")
        self.btn_open.setObjectName("HomePrimary")
        self.btn_open.setCursor(Qt.PointingHandCursor)
        self.btn_open.clicked.connect(self.open_pdf_requested)
        nl.addWidget(self.btn_open)

        self.btn_convert = QPushButton("转 PDF")
        self.btn_convert.setObjectName("HomeSecondary")
        self.btn_convert.setCursor(Qt.PointingHandCursor)
        self.btn_convert.clicked.connect(self._show_convert)
        nl.addWidget(self.btn_convert)

        nl.addSpacing(18)

        self.btn_recent = QPushButton("最近")
        self.btn_recent.setObjectName("HomeNavItem")
        self.btn_recent.setCursor(Qt.PointingHandCursor)
        self.btn_recent.setCheckable(True)
        self.btn_recent.clicked.connect(lambda: self._select("recent"))
        nl.addWidget(self.btn_recent)

        # 「本地」下面三项始终展开显示（不随选中状态折叠）
        self.btn_local = QPushButton("本地")
        self.btn_local.setObjectName("HomeNavLabel")
        self.btn_local.setCursor(Qt.PointingHandCursor)
        self.btn_local.clicked.connect(lambda: self._select("local"))
        nl.addWidget(self.btn_local)

        # 容器要显式给背景色：裸 QWidget 默认透明，会透出底下的
        # HomePage 背景（#f4f5f7），与导航栏（#fafbfc）不一致，
        # 表现为子按钮周围有一圈略深的颜色。
        self.local_box = QWidget()
        self.local_box.setObjectName("HomeNavSubBox")
        self.local_box.setAttribute(Qt.WA_StyledBackground, True)
        lb = QVBoxLayout(self.local_box)
        lb.setContentsMargins(14, 2, 0, 2)
        lb.setSpacing(2)
        self.btn_desktop = self._sub_item("桌面", self._open_desktop)
        self.btn_downloads = self._sub_item("下载", self._open_downloads)
        self.btn_computer = self._sub_item("此电脑", self._open_computer)
        for b in (self.btn_desktop, self.btn_downloads, self.btn_computer):
            lb.addWidget(b)
        nl.addWidget(self.local_box)

        nl.addStretch(1)
        outer.addWidget(nav)

        # ---- 右侧内容区 ----
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)

        self._build_recent_page()
        self._build_local_page()
        self._build_convert_page()

        self._select("recent")

    def _sub_item(self, text, slot):
        b = QPushButton(text)
        b.setObjectName("HomeNavSub")
        b.setCursor(Qt.PointingHandCursor)
        b.setCheckable(True)
        b.clicked.connect(slot)
        return b

    # ---------- 最近 ----------
    def _build_recent_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 28, 28, 24)
        lay.setSpacing(10)

        head = QHBoxLayout()
        lbl = QLabel("最近")
        lbl.setObjectName("HomeSection")
        head.addWidget(lbl)
        head.addStretch(1)

        # 排序方式切换：最近打开 / 最近修改
        self.btn_sort_opened = QPushButton("最近打开")
        self.btn_sort_opened.setObjectName("SortTab")
        self.btn_sort_opened.setCursor(Qt.PointingHandCursor)
        self.btn_sort_opened.setCheckable(True)
        self.btn_sort_opened.setChecked(True)
        self.btn_sort_opened.clicked.connect(
            lambda: self.set_sort_mode(SORT_OPENED))
        head.addWidget(self.btn_sort_opened)

        self.btn_sort_modified = QPushButton("最近修改")
        self.btn_sort_modified.setObjectName("SortTab")
        self.btn_sort_modified.setCursor(Qt.PointingHandCursor)
        self.btn_sort_modified.setCheckable(True)
        self.btn_sort_modified.clicked.connect(
            lambda: self.set_sort_mode(SORT_MODIFIED))
        head.addWidget(self.btn_sort_modified)

        head.addSpacing(8)
        self.btn_clear_recent = QPushButton("清空历史")
        self.btn_clear_recent.setObjectName("LinkBtn")
        self.btn_clear_recent.setCursor(Qt.PointingHandCursor)
        self.btn_clear_recent.clicked.connect(self.clear_recent_requested)
        head.addWidget(self.btn_clear_recent)
        lay.addLayout(head)

        self.recent = QListWidget()
        self.recent.setObjectName("RecentList")
        self.recent.setSelectionMode(QAbstractItemView.NoSelection)
        self.recent.itemDoubleClicked.connect(self._on_recent_activated)
        lay.addWidget(self.recent, 1)

        self.lbl_recent_empty = QLabel("还没有打开过任何 PDF")
        self.lbl_recent_empty.setAlignment(Qt.AlignCenter)
        self.lbl_recent_empty.setStyleSheet("color:#a0a4ab;")
        self.lbl_recent_empty.setVisible(False)
        lay.addWidget(self.lbl_recent_empty)

        self.stack.addWidget(page)

    # ---------- 本地 ----------
    def _build_local_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 28, 28, 24)
        lay.setSpacing(10)

        head = QHBoxLayout()
        self.btn_up = QPushButton("↑ 上级")
        self.btn_up.setObjectName("LinkBtn")
        self.btn_up.setCursor(Qt.PointingHandCursor)
        self.btn_up.clicked.connect(self._go_up)
        head.addWidget(self.btn_up)
        self.lbl_path = QLabel("")
        self.lbl_path.setObjectName("HomeSection")
        self.lbl_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        head.addWidget(self.lbl_path, 1)
        lay.addLayout(head)

        self.local_list = QListWidget()
        self.local_list.setObjectName("RecentList")
        self.local_list.setSelectionMode(QAbstractItemView.NoSelection)
        self.local_list.itemDoubleClicked.connect(self._on_local_activated)
        lay.addWidget(self.local_list, 1)

        self.lbl_local_empty = QLabel("这个文件夹里没有 PDF")
        self.lbl_local_empty.setAlignment(Qt.AlignCenter)
        self.lbl_local_empty.setStyleSheet("color:#a0a4ab;")
        self.lbl_local_empty.setVisible(False)
        lay.addWidget(self.lbl_local_empty)

        self.stack.addWidget(page)

    # ---------- 转 PDF ----------
    def _build_convert_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 28, 28, 24)
        lay.setSpacing(14)

        lbl = QLabel("转 PDF")
        lbl.setObjectName("HomeSection")
        lay.addWidget(lbl)

        for text, sub, slot in (
                ("图片转 PDF",
                 "把多张图片按顺序合并成一个 PDF",
                 self._convert_images),
                ("Word 转 PDF",
                 "支持 .doc / .docx / .rtf / .odt / .wps，可批量转换",
                 self._convert_word)):
            card = QFrame()
            card.setObjectName("ConvertCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(18, 14, 18, 14)
            cl.setSpacing(6)
            t = QLabel(text)
            t.setObjectName("CardTitle")
            cl.addWidget(t)
            s = QLabel(sub)
            s.setObjectName("CardHint")
            s.setWordWrap(True)
            cl.addWidget(s)
            b = QPushButton("开始")
            b.setObjectName("HomeSecondary")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            cl.addWidget(b, 0, Qt.AlignLeft)
            lay.addWidget(card)

        lay.addStretch(1)
        self.stack.addWidget(page)

    # ================= 导航 =================
    def _select(self, which):
        """切换右侧内容区。

        「本地」是分组标题而不是可选项：下面三项始终展开显示，
        选中哪一个由子按钮自己的勾选态表示（见 _select_sub）。
        """
        self.btn_recent.setChecked(which == "recent")
        if which == "recent":
            self.stack.setCurrentIndex(0)
        elif which == "local":
            self.stack.setCurrentIndex(1)
            if self._cur_dir is None:
                self._open_desktop()
        else:
            self.stack.setCurrentIndex(2)
        # 离开「本地」时收起子项的勾选态
        if which != "local":
            for b in (self.btn_desktop, self.btn_downloads,
                      self.btn_computer):
                b.setChecked(False)

    def _show_convert(self):
        self._select("convert")

    # ================= 最近 =================
    def set_sort_mode(self, mode):
        """切换排序方式：最近打开 / 最近修改。"""
        mode = mode if mode in (SORT_OPENED, SORT_MODIFIED) else SORT_OPENED
        if self._sort_mode == mode:
            self.btn_sort_opened.setChecked(mode == SORT_OPENED)
            self.btn_sort_modified.setChecked(mode == SORT_MODIFIED)
            return
        self._sort_mode = mode
        self.btn_sort_opened.setChecked(mode == SORT_OPENED)
        self.btn_sort_modified.setChecked(mode == SORT_MODIFIED)
        self._render_recent()

    def set_recent(self, paths, opened_times=None):
        """设置最近文件列表。

        paths: 文件路径列表（已按最近打开顺序排好）
        opened_times: {路径: 打开时间戳}，缺失的按 0 处理（归入「很久以前」）
        """
        self._recent = list(paths or [])
        self._opened = dict(opened_times or {})
        self._render_recent()

    def _time_of(self, path):
        """取某个文件用于分组与排序的时间戳。"""
        if self._sort_mode == SORT_OPENED:
            return float(self._opened.get(path, 0.0) or 0.0)
        try:
            return os.path.getmtime(path)
        except Exception:
            return 0.0

    def _render_recent(self):
        self.recent.clear()
        now = time.time()
        groups = {}
        for p in self._recent:
            ts = self._time_of(p)
            g = _group_of(ts, now) if ts else "很久以前"
            groups.setdefault(g, []).append((ts, p))

        for g in GROUP_ORDER:
            items = groups.get(g)
            if not items:
                continue
            items.sort(key=lambda t: -t[0])
            header = QListWidgetItem(g)
            header.setFlags(Qt.ItemIsEnabled)      # 不可选中、不可双击
            header.setData(Qt.UserRole, None)
            font = header.font()
            font.setPointSizeF(max(7.0, font.pointSizeF() - 1.0))
            font.setBold(True)
            header.setFont(font)
            header.setForeground(QColor("#8a8e95"))
            self.recent.addItem(header)
            for ts, p in items:
                it = QListWidgetItem(os.path.basename(p))
                it.setData(Qt.UserRole, p)
                it.setIcon(_pdf_icon(18))
                it.setToolTip(p)
                self.recent.addItem(it)

        empty = not any(groups.values())
        self.lbl_recent_empty.setVisible(empty)
        self.recent.setVisible(not empty)
        self.btn_clear_recent.setVisible(bool(self._recent))

    def _on_recent_activated(self, item):
        p = item.data(Qt.UserRole)
        if p:
            self.recent_requested.emit(p)

    # ================= 本地 =================
    def _open_desktop(self):
        self._show_local()
        self._enter_dir(self._known_dir("Desktop") or
                        os.path.join(os.path.expanduser("~"), "Desktop"),
                        self.btn_desktop)

    def _open_downloads(self):
        self._show_local()
        self._enter_dir(self._known_dir("Downloads") or
                        os.path.join(os.path.expanduser("~"), "Downloads"),
                        self.btn_downloads)

    def _open_computer(self):
        # 「此电脑」列出各磁盘根目录
        self._show_local()
        self._cur_dir = ""
        self._render_computer()
        self._select_sub(self.btn_computer)
        self.lbl_path.setText("此电脑")
        self.btn_up.setEnabled(False)

    def _show_local(self):
        """切到「本地」页。

        点子项（桌面/下载/此电脑）时也要走这里，否则右侧还停在上一个
        页面（最近 / 转 PDF），子项的勾选态却已经变了。
        """
        self.btn_recent.setChecked(False)
        self.stack.setCurrentIndex(1)

    def _known_dir(self, name):
        """取「桌面」「下载」等已知目录的真实路径（用户可能改过位置）。"""
        try:
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer"
                    r"\User Shell Folders") as k:
                val, _ = winreg.QueryValueEx(k, name)
                return os.path.expandvars(val)
        except Exception:
            return None

    def _select_sub(self, btn):
        for b in (self.btn_desktop, self.btn_downloads, self.btn_computer):
            b.setChecked(b is btn)

    def _enter_dir(self, path, btn=None):
        if not path or not os.path.isdir(path):
            QMessageBox.information(self, "提示", "文件夹不存在：\n%s" % path)
            return
        self._cur_dir = path
        if btn is not None:
            self._select_sub(btn)
        self._render_dir(path)
        self.lbl_path.setText(path)
        self.btn_up.setEnabled(True)

    def _render_computer(self):
        self.local_list.clear()
        import string
        for letter in string.ascii_uppercase:
            root = "%s:\\" % letter
            if os.path.isdir(root):
                it = QListWidgetItem("本地磁盘 (%s:)" % letter)
                it.setData(Qt.UserRole, root)
                it.setData(Qt.UserRole + 1, "dir")
                it.setIcon(_folder_icon(20, "#8a9099"))
                self.local_list.addItem(it)
        self.lbl_local_empty.setVisible(self.local_list.count() == 0)
        self.local_list.setVisible(self.local_list.count() > 0)

    def _render_dir(self, path):
        self.local_list.clear()
        dirs = []
        pdfs = []
        try:
            with os.scandir(path) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not e.name.startswith("."):
                                dirs.append(e.name)
                        elif e.is_file(follow_symlinks=False):
                            if e.name.lower().endswith(".pdf"):
                                pdfs.append(e.name)
                    except Exception:
                        continue
        except Exception as ex:
            QMessageBox.information(self, "无法读取", str(ex))
            return
        dirs.sort(key=str.lower)
        pdfs.sort(key=str.lower)
        # 文件夹在前，PDF 在后
        for name in dirs:
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, os.path.join(path, name))
            it.setData(Qt.UserRole + 1, "dir")
            it.setIcon(_folder_icon(20))
            self.local_list.addItem(it)
        for name in pdfs:
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, os.path.join(path, name))
            it.setData(Qt.UserRole + 1, "pdf")
            it.setIcon(_pdf_icon(18))
            self.local_list.addItem(it)
        empty = self.local_list.count() == 0
        self.lbl_local_empty.setVisible(empty)
        self.local_list.setVisible(not empty)

    def _on_local_activated(self, item):
        path = item.data(Qt.UserRole)
        kind = item.data(Qt.UserRole + 1)
        if not path:
            return
        if kind == "dir":
            self._enter_dir(path)
        else:
            self.recent_requested.emit(path)

    def _go_up(self):
        if not self._cur_dir:
            return
        parent = os.path.dirname(os.path.normpath(self._cur_dir))
        if not parent or parent == self._cur_dir:
            self._open_computer()
            return
        if len(parent) <= 3 and parent.endswith(":\\"):
            self._open_computer()
            return
        self._enter_dir(parent)

    # ================= 转 PDF =================
    def _convert_images(self):
        from convert_dialogs import ImageToPdfDialog
        dlg = ImageToPdfDialog(self.window())
        if dlg.exec() == QDialog.Accepted and getattr(
                dlg, "generated_path", None):
            self.recent_requested.emit(dlg.generated_path)

    def _convert_word(self):
        from convert_dialogs import WordToPdfDialog
        dlg = WordToPdfDialog(self.window())
        if dlg.exec() == QDialog.Accepted and getattr(
                dlg, "generated_paths", None):
            self.recent_requested.emit(dlg.generated_paths[0])
