import os
import time
import ctypes
from ctypes import wintypes


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class _NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [
        ("rgrc", wintypes.RECT * 3),
        ("lppos", ctypes.c_void_p),
    ]

from PySide6.QtCore import (Qt, QSize, QRectF, QSizeF, QTimer, QPoint,
                            QPropertyAnimation, QEasingCurve, QSettings,
                            Property)
from PySide6.QtGui import (QAction, QColor, QPainter, QImage, QPageSize,
                           QIcon, QPixmap, QKeySequence)
from PySide6.QtWidgets import (
    QMainWindow, QScrollArea, QToolBar, QLabel, QFileDialog, QMessageBox,
    QInputDialog,
    QColorDialog, QDoubleSpinBox, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QListWidgetItem, QPushButton,
    QSpinBox, QApplication, QToolButton, QStackedWidget, QMenu
)
from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog

import pymupdf as fitz

from pdf_document import PdfDocument
from page_view import PageView
from settings_dialog import SettingsDialog
from print_dialog import PrintDialog
from ocr_dialog import OcrResultDialog
from export_dialog import ExportDialog
from thumbnail_panel import ThumbnailPanel
from title_bar import TitleBar
from home_page import HomePage


STYLE = """
QMainWindow, QWidget { background: #f4f5f7; color: #2b2d31; }

#TitleBar { background: #f7f8fa; border-bottom: 1px solid #e3e5e9; }
#TitleBar QToolButton {
    background: transparent; color: #3c3f44; border: none;
    border-radius: 5px;
}
#TitleBar QToolButton:hover { background: #e8eaee; }
/* 标题栏按钮的 hover 底色统一由动态属性 hoverOn 驱动（见
   TitleBar._refresh_hover）。Qt 在弹出菜单、拖动标签等场景下会吞掉
   Enter/Leave 事件，导致 :hover 选择器的状态与真实鼠标位置不符，
   所以这里不用 :hover，改用属性选择器，状态由代码按鼠标位置校正。 */
#TitleBar QToolButton[hoverOn="1"] { background: #e8eaee; }
QToolButton#MenuBtn { border-radius: 6px; }
QToolButton#NewTabBtn { font-size: 18px; border-radius: 6px; }
QToolButton#WinBtn { border-radius: 0; }
QToolButton#WinBtn:hover { background: #e8eaee; }
QToolButton#CloseBtn { border-radius: 0; }
QToolButton#CloseBtn:hover { background: #e81123; }

QTabBar#MainTabs { background: transparent; }
QTabBar#MainTabs::tab {
    background: transparent; color: #5a5e66;
    padding: 5px 10px; margin: 7px 2px 5px 2px;
    border-radius: 7px; min-width: 84px; max-width: 200px;
    font-size: 13px;
}
QTabBar#MainTabs::tab:selected {
    background: #ffffff; color: #2b2d31; border: 1px solid #e3e5e9;
}
QTabBar#MainTabs::tab:hover:!selected { background: #eef0f3; }
QTabBar#MainTabs::close-button {
    background: transparent; border: none; margin: 1px;
}
QTabBar#MainTabs::close-button:hover {
    background: #d8dbe0; border-radius: 4px;
}

QToolBar {
    background: #ffffff; border: none; border-bottom: 1px solid #e3e5e9;
    padding: 6px 8px; spacing: 4px;
}
QToolBar QToolButton {
    background: transparent; color: #3c3f44; border: none;
    padding: 6px 11px; border-radius: 7px; font-size: 13px;
}
QToolBar QToolButton:hover { background: #eef0f3; }
QToolBar QToolButton:pressed { background: #e2e5ea; }
QToolBar QToolButton:checked { background: #4a6cf7; color: #ffffff; }
QToolBar QToolButton:disabled { color: #b6bac1; }
QToolBar::separator { background: #e3e5e9; width: 1px; margin: 5px 7px; }

QStatusBar { background: #ffffff; color: #6b6f76; border-top: 1px solid #e3e5e9; }
QStatusBar::item { border: none; }

QSplitter::handle { background: #e3e5e9; width: 1px; }

#Sidebar { background: #fafbfc; border-right: 1px solid #e3e5e9; }
#SidebarTitle {
    color: #8a8e95; font-size: 12px; font-weight: 600;
    padding: 10px 12px 6px 12px; letter-spacing: 1px;
}

QListWidget { background: transparent; border: none; outline: none; padding: 6px; }
QListWidget::item { color: #6b6f76; padding: 5px; border-radius: 8px; margin: 4px 3px; }
QListWidget::item:selected {
    background: #e4e9ff; color: #2b47b8; border: 1px solid #b9c6f7;
}
QListWidget::item:hover { background: #eef0f3; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #ffffff; color: #2b2d31; border: 1px solid #d8dbe0;
    border-radius: 7px; padding: 5px 9px;
    selection-background-color: #4a6cf7; selection-color: #ffffff;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #4a6cf7;
}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 0; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background: #ffffff; border: 1px solid #d8dbe0;
    selection-background-color: #e4e9ff; selection-color: #2b47b8;
    outline: none;
}

QPushButton {
    background: #eef0f3; color: #3c3f44; border: none;
    padding: 6px 13px; border-radius: 7px;
}
QPushButton:hover { background: #e4e7ec; }
QPushButton:pressed { background: #dadee4; }
QPushButton:disabled { color: #b6bac1; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: #c9ccd2; border-radius: 5px; min-height: 34px; }
QScrollBar::handle:vertical:hover { background: #b0b4bb; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { background: #c9ccd2; border-radius: 5px; min-width: 34px; }
QScrollBar::handle:horizontal:hover { background: #b0b4bb; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

QToolTip {
    background: #ffffff; color: #2b2d31;
    border: 1px solid #d8dbe0; padding: 4px 7px; border-radius: 4px;
}

QMenu {
    background: #ffffff; color: #2b2d31;
    border: 1px solid #e3e5e9; border-radius: 10px;
    padding: 6px;
}
QMenu::item {
    padding: 8px 30px 8px 12px; border-radius: 7px; margin: 1px 2px;
    font-size: 13px;
}
QMenu::item:selected { background: #eef2ff; color: #2b47b8; }
QMenu::item:disabled { color: #b6bac1; }
QMenu::separator {
    height: 1px; background: #eef0f3; margin: 5px 8px;
}
QMenu::icon { padding-left: 6px; }

/* ---- 首页 ---- */
#HomePage { background: #f4f5f7; }
#HomeNav { background: #fafbfc; border-right: 1px solid #e3e5e9; }
/* 标题与子项容器都要显式给背景色：QLabel / 裸 QWidget 默认用父控件
   的背景（HomePage 的 #f4f5f7），与导航栏的 #fafbfc 不一致，
   表现为标题和子按钮周围有一圈略深的颜色。 */
#HomeTitle {
    font-size: 24px; font-weight: 700; color: #2b2d31;
    background: #fafbfc;
}
#HomeNavSubBox { background: #fafbfc; }
#HomeSub { font-size: 14px; color: #8a8e95; }
#HomeSection { font-size: 13px; font-weight: 600; color: #8a8e95; letter-spacing: 1px; }
#HomePrimary {
    background: #4a6cf7; color: #ffffff; font-size: 14px;
    padding: 11px 16px; border-radius: 9px; text-align: left;
}
#HomePrimary:hover { background: #3d5ee6; }
#HomeSecondary {
    background: #ffffff; color: #3c3f44; font-size: 14px;
    padding: 11px 16px; border-radius: 9px; text-align: left;
    border: 1px solid #e3e5e9;
}
#HomeSecondary:hover { background: #f7f8fa; }
/* 左侧导航项：选中态用主题蓝底色，和右侧内容区区分开 */
#HomeNavItem {
    background: transparent; color: #3c3f44; border: none;
    padding: 9px 14px; border-radius: 8px; text-align: left;
    font-size: 14px;
}
#HomeNavItem:hover { background: #eef0f3; }
#HomeNavItem:checked { background: #e4e9ff; color: #2b47b8; font-weight: 600; }
/* 「本地」是分组标题，不是可选项：底色与导航栏背景完全一致，
   不可选中、不带悬停底色，视觉上只是一个标签 */
#HomeNavLabel {
    background: #fafbfc; color: #3c3f44; border: none;
    padding: 9px 14px; border-radius: 8px; text-align: left;
    font-size: 14px;
}
#HomeNavLabel:hover { background: #fafbfc; }
#HomeNavLabel:pressed { background: #fafbfc; }
/* 「本地」下的三项：默认底色与导航栏背景一致，不带自己的底色块 */
#HomeNavSub {
    background: #fafbfc; color: #5a5e66; border: none;
    padding: 7px 12px; border-radius: 7px; text-align: left;
    font-size: 13px;
}
#HomeNavSub:hover { background: #eef0f3; }
#HomeNavSub:checked { background: #fafbfc; color: #2b47b8; font-weight: 600; }
#RecentList {
    background: #ffffff; border: 1px solid #e3e5e9; border-radius: 9px;
    outline: none;
}
#RecentList::item {
    padding: 7px 10px; border-radius: 7px; margin: 2px 4px;
    color: #2b2d31;
}
#RecentList::item:hover { background: #f2f4f7; }
#LinkBtn {
    background: transparent; color: #4a6cf7; border: none;
    padding: 2px 6px; font-size: 12px; border-radius: 5px;
}
#LinkBtn:hover { background: #eef2ff; }
#LinkBtn:pressed { background: #e0e7ff; }
#LinkBtn:disabled { color: #c0c4ca; }
/* 「最近打开 / 最近修改」切换：分段按钮样式，选中态用主题蓝 */
#SortTab {
    background: transparent; color: #6b6f76; border: none;
    padding: 5px 12px; border-radius: 7px; font-size: 13px;
}
#SortTab:hover { background: #eef0f3; }
#SortTab:checked { background: #e4e9ff; color: #2b47b8; font-weight: 600; }
#ConvertCard {
    background: #ffffff; border: 1px solid #e3e5e9; border-radius: 12px;
}
#CardTitle { font-size: 16px; font-weight: 700; color: #2b2d31; }
#CardHint { font-size: 12px; color: #8a8e95; }
#ImageList {
    background: #fafbfc; border: 1px solid #e8eaee; border-radius: 8px;
}
QProgressBar {
    background: #eef0f3; border: none; border-radius: 5px;
    height: 8px; text-align: center; color: #3c3f44; font-size: 11px;
}
QProgressBar::chunk { background: #4a6cf7; border-radius: 5px; }
"""


class DocEntry:
    """一个已打开文档的完整状态：文档、视图、滚动区。"""

    def __init__(self, path):
        self.path = path
        self.doc = PdfDocument()
        self.page_count = self.doc.open(path)
        # PageView 自身即滚动区（QAbstractScrollArea 子类），
        # 不再套 QScrollArea：后者会为超长内容分配整块后备位图，
        # 超大文档滚动时在 CPU 上搬运几百 MB，造成卡顿。
        self.view = PageView(self.doc)
        self.view.setStyleSheet("PageView{background:#e8eaed;border:none;}")
        self.scroll = self.view

    @property
    def title(self):
        return os.path.basename(self.path)

    def close(self):
        try:
            self.doc.close()
        except Exception:
            pass


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        # 保留系统窗口样式（使 Aero Snap / 贴靠 / 拖到顶部最大化可用），
        # 在 WM_NCCALCSIZE 中把非客户区裁为 0 来实现无边框外观。
        self.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint |
                            Qt.WindowCloseButtonHint)
        self.setWindowTitle("PDF 阅读器")
        self.resize(1360, 880)
        self.setMinimumSize(760, 520)
        self.setStyleSheet(STYLE)

        self.documents = []
        self.current = -1

        self._hl_timer = QTimer(self)
        self._hl_timer.setSingleShot(True)
        self._hl_timer.setInterval(120)
        self._hl_timer.timeout.connect(self._do_highlight)
        self._pending_hl = -1
        self._jumping = False

        # 侧栏折叠状态
        self._sidebar_last = 200
        self._sidebar_anim = None
        self._sidebar_open = True
        self._sidebar_w = 200.0

        # 新建文本的默认字号。注意与「字号控件当前显示值」分开：
        # 选中一条 8pt 的旧注释时控件显示 8，但新建默认值仍是用户设的 12，
        # 否则点一下旧注释就会把下次新建的字号悄悄改掉。
        self._note_font_size = 12

        self._set = {}
        self.load_settings()
        self._build_ui()
        self.apply_settings()
        self._load_recent()
        # apply_settings() 会按「打开文件时显示侧栏」把侧栏设为可见，
        # 而启动时还没有任何文档（停在首页），侧栏必须隐藏。
        # _build_ui() 里调过的 _show_home() 早于 apply_settings()，
        # 所以这里要再刷新一次首页状态，否则首次启动首页左侧会露出
        # 空白的「页面」面板（打开过文档再回首页则不会，因为
        # _show_home() 在那之后才执行）。
        self._show_home()

    # ================= 便捷属性 =================
    @property
    def entry(self):
        if 0 <= self.current < len(self.documents):
            return self.documents[self.current]
        return None

    @property
    def view(self):
        e = self.entry
        return e.view if e else None

    @property
    def doc(self):
        e = self.entry
        return e.doc if e else None

    # ================= UI =================
    def _build_ui(self):
        # ---- 自定义标题栏 ----
        self.title_bar = TitleBar(self)
        self.title_bar.set_app_icon(QIcon(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")))
        self.title_bar.tab_changed.connect(self._on_tab_changed)
        self.title_bar.tab_clicked.connect(self._on_tab_clicked)
        self.title_bar.tab_close_requested.connect(self._close_tab)
        self.title_bar.tab_moved.connect(self._on_tab_moved)
        self.title_bar.new_tab_requested.connect(self._show_home)
        self.title_bar.menu_requested.connect(self._show_app_menu)
        self.title_bar.settings_requested.connect(self.open_settings)
        self.setMenuWidget(self.title_bar)

        # ---- 工具栏 ----
        tb = QToolBar("主工具栏")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        self.addToolBar(tb)
        self.toolbar = tb

        from title_bar import _glyph

        def act(text, slot, checkable=False, shortcut=None, tip=None,
                icon=None):
            a = QAction(text, self)
            if icon:
                a.setIcon(_glyph(icon, 15))
            a.setCheckable(checkable)
            if checkable:
                a.toggled.connect(slot)
            else:
                a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if tip:
                a.setToolTip(tip)
            tb.addAction(a)
            return a

        # 工具栏按钮统一压成图标尺寸，避免文字把工具栏撑宽
        tb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        tb.setIconSize(QSize(16, 16))

        self.act_sidebar = act("目录", self.toggle_sidebar,
                               shortcut="F9", tip="显示/隐藏目录 (F9)",
                               icon="sidebar")
        self.act_open = act("打开", self.open_file, shortcut="Ctrl+O",
                            tip="打开 PDF (Ctrl+O)", icon="folder")
        self.act_save = act("保存批注", self.save_annotations, shortcut="Ctrl+S",
                            tip="增量保存批注到文件 (Ctrl+S)", icon="save")
        tb.addSeparator()

        self.act_undo = act("撤销", self.undo, shortcut="Ctrl+Z",
                            tip="撤销 (Ctrl+Z)", icon="undo")
        self.act_redo = act("重做", self.redo, shortcut="Ctrl+Y",
                            tip="重做 (Ctrl+Y)", icon="redo")
        tb.addSeparator()

        self.act_pen = act("画笔", self._set_pen, checkable=True,
                           shortcut="P", tip="手绘批注 (P)", icon="pen")
        self.act_eraser = act("橡皮擦", self._set_eraser, checkable=True,
                              shortcut="E", tip="橡皮擦 (E)", icon="eraser")
        self.act_note = act("添加文本", self._set_note, checkable=True,
                            shortcut="N", tip="在页面上添加文本 (N)",
                            icon="note")

        # 文本字号：只影响"新添加的文本"，以及选中注释时的即时改字号。
        # 固定宽度压窄，避免把工具栏撑到溢出（工具栏可用宽度有限）。
        self.note_font_spin = QSpinBox()
        self.note_font_spin.setObjectName("note_font_spin")
        self.note_font_spin.setRange(6, 96)
        self.note_font_spin.setSingleStep(1)
        self.note_font_spin.setValue(int(self._note_font_size))
        self.note_font_spin.setSuffix(" pt")
        self.note_font_spin.setFixedWidth(62)
        self.note_font_spin.setToolTip("添加文本字号")
        self.note_font_spin.valueChanged.connect(self._change_note_fontsize)
        tb.addWidget(self.note_font_spin)
        # 界面字号是可调的（设置里最大 22px → 约 16.5pt），字号调大后
        # "96 pt" 会超出 62px 被截断，QSpinBox 不会自动省略文本，
        # 所以这里按当前字体度量再校正一次宽度
        self._fit_note_font_spin_width()

        # 删除选中的文本注释。
        # 这里刻意不设 Delete 快捷键：PageView 自己处理 Delete/Backspace，
        # 若 QAction 上再挂一个 Delete，窗口级快捷键和视图 keyPressEvent
        # 会各触发一次，一次按键删两条。
        self.act_del_note = act("删除文本", self.delete_selected_note,
                                tip="删除选中的文本 (Delete)",
                                icon="trash")
        self.act_del_note.setEnabled(False)

        # OCR 合并为二级菜单
        ocr_btn = QToolButton()
        # OCR 只保留选框识别：整页/整文档 OCR 在真实文档上准确率和
        # 排版还原都不理想，且耗时极长，已移除。
        self.act_ocr_region = act("选框 OCR", self._set_ocr, checkable=True,
                                  tip="拖框识别区域文字 (R)", icon="ocr",
                                  shortcut="R")
        self.ocr_button = None

        # 画笔参数控件（紧凑）
        # 颜色按钮自身填充当前颜色，省掉单独的色块标签，节省工具栏宽度
        self.color_btn = QToolButton()
        self.color_btn.setToolTip("选择画笔颜色")
        self.color_btn.setAutoRaise(True)
        self.color_btn.setFixedSize(22, 22)
        self.color_btn.clicked.connect(self.pick_color)
        tb.addWidget(self.color_btn)
        self.color_chip = self.color_btn

        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 20.0)
        self.width_spin.setSingleStep(0.5)
        self.width_spin.setValue(2.0)
        self.width_spin.setFixedWidth(52)
        self.width_spin.setToolTip("画笔粗细")
        self.width_spin.valueChanged.connect(self._change_width)
        tb.addWidget(self.width_spin)

        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(5, 100)
        self.opacity_spin.setSingleStep(5)
        self.opacity_spin.setValue(100)
        self.opacity_spin.setSuffix("%")
        self.opacity_spin.setFixedWidth(56)
        self.opacity_spin.setToolTip("画笔透明度")
        self.opacity_spin.valueChanged.connect(self._change_opacity)
        tb.addWidget(self.opacity_spin)

        self.act_copy = act("复制", self.copy_selection, shortcut="Ctrl+C",
                            tip="复制选中的文字 (Ctrl+C)", icon="copy")
        self.act_clear = act("清除本页", self.clear_current_page,
                             tip="清除当前页所有未保存批注", icon="trash")
        tb.addSeparator()

        self.act_zoom_out = act("缩小", lambda: self.zoom_by(0.8),
                                shortcut="Ctrl+-", tip="缩小", icon="zoom_out")
        self.act_zoom_in = act("放大", lambda: self.zoom_by(1.25),
                               shortcut="Ctrl+=", tip="放大", icon="zoom_in")
        self.act_fit = act("适应宽度", self.fit_width,
                           shortcut="Ctrl+0", tip="适应宽度 (Ctrl+0)",
                           icon="fit_width")
        self.act_fit_page = act("整页显示", self.fit_page,
                                shortcut="Ctrl+9", tip="整页显示 (Ctrl+9)",
                                icon="fit_page")
        tb.addSeparator()
        self.act_print = act("打印", self.do_print, shortcut="Ctrl+P",
                             tip="打印 (Ctrl+P)", icon="print")

        # ---- 导出下拉按钮 ----
        # 工具栏已有 20 个控件，再加三个独立按钮必然溢出，
        # 所以这里只占一个位置：整颗按钮点击即展开下拉菜单。
        # 刻意不用 MenuButtonPopup——它会在图标右边多画一个箭头，
        # 工具栏宽度紧张时箭头与图标会叠在一起（实测两者在 x=19 处重叠）。
        # InstantPopup = 整颗按钮只负责弹菜单，不画箭头，也就没有重叠问题。
        self.export_btn = QToolButton()
        # 图标尺寸必须与工具栏其他按钮一致（16×16）。
        # 早先用 15×15，视觉上明显小一圈。
        self.export_btn.setIcon(_glyph("export", 16))
        self.export_btn.setIconSize(QSize(16, 16))
        self.export_btn.setToolTip("导出…（当前页 / 所选页为 PDF、导出为图片）")
        self.export_btn.setPopupMode(QToolButton.InstantPopup)
        # 去掉 menu-indicator（箭头）子控件，并让图标在按钮内居中
        self.export_btn.setStyleSheet(
            "QToolButton{padding:6px 8px;}"
            "QToolButton::menu-indicator{width:0px;height:0px;}")
        emenu = QMenu(self.export_btn)
        emenu.addAction(_glyph("export", 15),
                        "导出当前页为 PDF…",
                        lambda: self.export_pdf_current())
        emenu.addAction(_glyph("export", 15),
                        "导出所选页为 PDF…（输入页码范围）",
                        lambda: self.export_pdf_dialog())
        emenu.addSeparator()
        emenu.addAction(_glyph("image", 15),
                        "导出为图片…",
                        lambda: self.export_images())
        self.export_btn.setMenu(emenu)
        tb.addWidget(self.export_btn)
        self.act_export = self.export_btn  # 统一参与启停管理

        # ---- 侧栏 ----
        self.sidebar = QWidget()
        self.sidebar.setObjectName("Sidebar")
        side_lay = QVBoxLayout(self.sidebar)
        side_lay.setContentsMargins(0, 0, 0, 0)
        side_lay.setSpacing(0)
        title = QLabel("页面")
        title.setObjectName("SidebarTitle")
        side_lay.addWidget(title)
        self.thumbs = ThumbnailPanel()
        self.thumbs.itemClicked.connect(self._on_thumb_clicked)
        self.thumbs.export_pdf_requested.connect(self.export_pdf_pages)
        self.thumbs.export_image_requested.connect(self.export_images_pages)
        side_lay.addWidget(self.thumbs, 1)

        # ---- 中央：stack（首页 + 文档） ----
        self.stack = QStackedWidget()
        self.home = HomePage()
        self.home.open_pdf_requested.connect(self.open_file)
        self.home.recent_requested.connect(self.open_path)
        self.home.clear_recent_requested.connect(self._clear_recent)
        self.stack.addWidget(self.home)

        self.sidebar.setMinimumWidth(0)
        self.thumbs.setMinimumWidth(0)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.stack)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        # 恢复上次拖动的侧栏宽度（用户手动拖过才用记忆值，否则用默认 200）
        saved_w = int(self._set.get("sidebar_width", 0) or 0)
        if 60 <= saved_w <= 2000:
            self.splitter.setSizes([saved_w, max(200, 1360 - saved_w)])
            self._sidebar_last = saved_w
        else:
            self.splitter.setSizes([200, 1160])
        self.splitter.setChildrenCollapsible(True)
        self.splitter.setHandleWidth(1)
        self.setCentralWidget(self.splitter)

        # 侧栏宽度变化时记住，关闭程序时写回设置
        self.splitter.splitterMoved.connect(self._on_splitter_moved)

        # ---- 状态栏 ----
        sb = self.statusBar()
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setFixedWidth(72)
        self.page_spin.editingFinished.connect(self._goto_page_from_spin)
        self.page_total = QLabel("/ 0")
        sb.addWidget(QLabel(" 页码 "))
        sb.addWidget(self.page_spin)
        sb.addWidget(self.page_total)

        sb.addPermanentWidget(QLabel("缩放 "))
        self.zoom_combo = QDoubleSpinBox()
        self.zoom_combo.setRange(5, 1000)
        self.zoom_combo.setSuffix(" %")
        self.zoom_combo.setDecimals(0)
        self.zoom_combo.setValue(100)
        self.zoom_combo.setFixedWidth(88)
        self.zoom_combo.valueChanged.connect(self._zoom_combo_changed)
        sb.addPermanentWidget(self.zoom_combo)

        self._show_home()

    # ================= 应用菜单 =================
    def _show_app_menu(self, pos):
        from title_bar import _glyph
        m = QMenu(self)

        a = m.addAction(_glyph("home", 15), "首页 / 新建标签")
        a.triggered.connect(self._show_home)

        a = m.addAction(_glyph("folder", 15), "打开 PDF…")
        a.setShortcut(QKeySequence("Ctrl+O"))
        a.triggered.connect(self.open_file)

        a = m.addAction(_glyph("image", 15), "转 PDF…")
        a.triggered.connect(self._goto_convert)

        # 导出：与工具栏下拉按钮保持一致的三个入口
        export_menu = m.addMenu(_glyph("export", 15), "导出")
        a = export_menu.addAction("导出当前页为 PDF…")
        a.setEnabled(self.current >= 0)
        a.triggered.connect(self.export_pdf_current)
        a = export_menu.addAction("导出所选页为 PDF…（输入页码范围）")
        a.setEnabled(self.current >= 0)
        a.triggered.connect(self.export_pdf_dialog)
        export_menu.addSeparator()
        a = export_menu.addAction("导出为图片…")
        a.setShortcut(QKeySequence("Ctrl+Shift+E"))
        a.setEnabled(self.current >= 0)
        a.triggered.connect(self.export_images)

        m.addSeparator()

        a = m.addAction(_glyph("settings", 15), "设置…")
        a.triggered.connect(self.open_settings)

        m.addSeparator()

        a = m.addAction("关闭当前标签")
        a.setShortcut(QKeySequence("Ctrl+W"))
        a.setEnabled(self.current >= 0)
        a.triggered.connect(lambda: self._close_tab(self.current))

        a = m.addAction(_glyph("exit", 15), "退出")
        a.setShortcut(QKeySequence("Alt+F4"))
        a.triggered.connect(self.close)

        m.exec(pos)

    # ================= 导出 =================
    def export_images(self, preselected=None):
        """导出为图片。preselected 为缩略图多选的 1-based 页号。"""
        e = self.entry
        if e is None:
            QMessageBox.information(self, "提示", "请先打开一个 PDF 文件。")
            return
        dlg = ExportDialog(e.doc, e.view.current_center_page(), self,
                           preselected=preselected)
        dlg.exec()

    def export_images_pages(self, pages):
        """缩略图右键菜单：导出指定页为图片。"""
        self.export_images(preselected=pages)

    def _save_before_export(self, e):
        """导出前把未保存的批注写回原文件，让导出结果包含批注。

        返回 True 表示可以继续导出；用户取消保存则返回 False。
        """
        if not e.doc.has_unsaved():
            return True
        r = QMessageBox.question(
            self, "未保存的批注",
            "「%s」有未保存的批注。\n导出前先保存吗？（不保存则导出内容不含这些批注）"
            % e.title,
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Cancel:
            return False
        if r == QMessageBox.Save:
            try:
                e.doc.save_annotations()
            except Exception as ex:
                QMessageBox.critical(self, "保存失败", str(ex))
                return False
            e.view.invalidate()
            e.view.viewport().update()
        return True

    def export_pdf_current(self):
        """工具栏主按钮：直接把当前页另存为 PDF。"""
        e = self.entry
        if e is None:
            QMessageBox.information(self, "提示", "请先打开一个 PDF 文件。")
            return
        page = e.view.current_center_page() + 1
        self.export_pdf_pages([page])

    def export_pdf_pages(self, pages):
        """导出指定页（1-based）为新的 PDF。"""
        e = self.entry
        if e is None:
            QMessageBox.information(self, "提示", "请先打开一个 PDF 文件。")
            return
        if not pages:
            QMessageBox.information(self, "提示", "没有选中任何页面。")
            return
        if not self._save_before_export(e):
            return
        base = os.path.splitext(os.path.basename(e.path))[0]
        if len(pages) == 1:
            default = "%s_第%d页.pdf" % (base, pages[0])
        elif len(pages) == e.page_count:
            default = "%s_全部.pdf" % base
        else:
            default = "%s_选%d页.pdf" % (base, len(pages))
        out_path, _ = QFileDialog.getSaveFileName(
            self, "保存导出的 PDF", default, "PDF 文件 (*.pdf)")
        if not out_path:
            return
        if not out_path.lower().endswith(".pdf"):
            out_path += ".pdf"
        ok, err = e.doc.export_pages_pdf(pages, out_path)
        if not ok:
            QMessageBox.critical(self, "导出失败", err or "未知错误")
            return
        self.statusBar().showMessage(
            "已导出 %d 页到 %s" % (len(pages), os.path.basename(out_path)),
            4000)

    def export_pdf_dialog(self):
        """打开对话框，让用户输入页码范围后导出。"""
        e = self.entry
        if e is None:
            QMessageBox.information(self, "提示", "请先打开一个 PDF 文件。")
            return
        if not self._save_before_export(e):
            return
        from export_pdf_dialog import ExportPdfDialog
        dlg = ExportPdfDialog(
            e.doc, e.view.current_center_page(), self,
            preselected=self.thumbs.selected_pages())
        dlg.exec()

    # ================= 设置 =================
    def open_settings(self):
        dlg = SettingsDialog(self)
        if dlg.exec() == SettingsDialog.Accepted:
            dlg.save()
            self.apply_settings()

    def load_settings(self):
        s = QSettings("CuckooPDF", "Reader")
        self._set = {
            "ui_font": int(s.value("ui_font", 13)),
            "page_bg": str(s.value("page_bg", "#e8eaed")),
            "page_shadow": s.value("page_shadow", True, type=bool),
            "animations": s.value("animations", True, type=bool),
            "toolbar_pos": str(s.value("toolbar_pos", "顶部")),
            "sidebar_pos": str(s.value("sidebar_pos", "左侧")),
            "sidebar_visible": s.value("sidebar_visible", True, type=bool),
            "thumb_width": int(s.value("thumb_width", 108)),
            "open_fit": str(s.value("open_fit", "适应宽度")),
            "smooth_scroll": s.value("smooth_scroll", False, type=bool),
            "pen_width": float(s.value("pen_width", 2.0)),
            "pen_opacity": int(s.value("pen_opacity", 100)),
            "note_font_size": int(s.value("note_font_size", 12)),
            "ocr_output": int(s.value("ocr_output", 0)),
            "ocr_dpi": int(s.value("ocr_dpi", 300)),
            "render_scale": float(s.value("render_scale", 1.0)),
            # 侧栏（缩略图面板）宽度：拖动分隔条后记住，下次打开沿用
            "sidebar_width": int(s.value("sidebar_width", 0) or 0),
        }

    def apply_settings(self):
        self.load_settings()
        cfg = self._set

        # 字号
        f = self.font()
        f.setPointSizeF(max(7.0, cfg["ui_font"] * 0.75))
        self.setFont(f)
        # 界面字号变了，字号控件的宽度要重新按新字体度量校正
        self._fit_note_font_spin_width()

        # 工具栏位置
        want_bottom = cfg["toolbar_pos"] == "底部"
        cur_area = self.toolBarArea(self.toolbar)
        at_bottom = cur_area == Qt.BottomToolBarArea
        if want_bottom != at_bottom:
            self.removeToolBar(self.toolbar)
            self.addToolBar(
                Qt.BottomToolBarArea if want_bottom else Qt.TopToolBarArea,
                self.toolbar)

        # 侧栏位置
        want_right = cfg["sidebar_pos"] == "右侧"
        sizes = self.splitter.sizes()
        cur_idx = self.splitter.indexOf(self.sidebar)
        want_idx = 1 if want_right else 0
        if cur_idx != want_idx:
            self.splitter.insertWidget(want_idx, self.sidebar)
            self.splitter.setSizes(sizes[::-1])

        # 侧栏显示
        self.sidebar.setVisible(cfg["sidebar_visible"])

        # 缩略图宽度
        self.thumbs.THUMB_W = cfg["thumb_width"]
        self.thumbs.THUMB_H = int(cfg["thumb_width"] * 1.37)
        self.thumbs.setIconSize(QSize(self.thumbs.THUMB_W, self.thumbs.THUMB_H))

        # 页面背景 / 投影
        bg = QColor(cfg["page_bg"])
        for e in self.documents:
            e.scroll.setStyleSheet(
                "PageView{background:%s;border:none;}" % bg.name())
            e.view.set_page_bg(bg)
            e.view.page_shadow = cfg["page_shadow"]
            e.view.animations = cfg["animations"]
            e.view.update()

        # 默认画笔
        self.width_spin.blockSignals(True)
        self.width_spin.setValue(cfg["pen_width"])
        self.width_spin.blockSignals(False)
        self.opacity_spin.blockSignals(True)
        self.opacity_spin.setValue(cfg["pen_opacity"])
        self.opacity_spin.blockSignals(False)
        for e in self.documents:
            e.view.pen_width = cfg["pen_width"]
            e.view.pen_opacity = cfg["pen_opacity"] / 100.0

        # 文本字号：只改默认值，控件显示值由 _refresh_note_state 决定
        fs = int(cfg.get("note_font_size", 12))
        fs = max(self.note_font_spin.minimum(),
                 min(self.note_font_spin.maximum(), fs))
        self._note_font_size = fs
        for e in self.documents:
            e.view.note_font_size = fs
        self._refresh_note_state()

        # 渲染清晰度倍率：设置里改了就立刻生效（会清空缓存并重渲染）
        scale = self._clean_render_scale(cfg.get("render_scale", 1.0))
        for e in self.documents:
            e.view.set_render_scale(scale)

    @staticmethod
    def _clean_render_scale(v):
        """把清晰度倍率夹到合法范围（0.5~2.0），非法值回落 1.0。"""
        try:
            v = float(v)
        except (TypeError, ValueError):
            return 1.0
        if v != v or v in (float("inf"), float("-inf")):
            return 1.0
        return max(0.5, min(2.0, v))

    def set_render_scale(self, scale):
        """切换渲染清晰度：持久化 + 让所有已打开文档立即重渲染。

        PageView.set_render_scale 会清空缓存并作废在途结果，
        因此这里不需要再手动 invalidate。
        """
        v = self._clean_render_scale(scale)
        self._set["render_scale"] = v
        QSettings("CuckooPDF", "Reader").setValue("render_scale", v)
        for e in self.documents:
            e.view.set_render_scale(v)
        self.statusBar().showMessage(
            "PDF 显示清晰度已切换为 %.2g 倍。" % v, 3000)

    def _goto_convert(self):
        """菜单「转 PDF」：回到首页并切到转 PDF 那一页。"""
        self._show_home()
        self.home._show_convert()

    # ================= 首页 / 标签 =================
    def _show_home(self):
        self.current = -1
        self.stack.setCurrentWidget(self.home)
        self.sidebar.setVisible(False)
        # 注意：QTabBar.setCurrentIndex(-1) 是无效调用（最小索引为 0），
        # 标签栏的 currentIndex 会原封不动地停留在原来那个标签上。
        # 因此不能指望它清空选中态，必须显式让标签栏进入"首页模式"，
        # 否则首页明明没有文档在显示，标签栏却高亮着某个标签。
        self.title_bar.tabs.blockSignals(True)
        self.title_bar.set_home_mode(True)
        self.title_bar.tabs.blockSignals(False)
        self._refresh_action_state()

    def _on_tab_changed(self, index):
        if index < 0:
            self._show_home()
            return
        self._switch_to(index)

    def _on_tab_clicked(self, index):
        """标签被点击。

        QTabBar 只在 currentIndex 真正变化时才发 currentChanged。
        从首页点回"刚才打开的那个标签"时索引没有变化，currentChanged
        不会发出，文档就永远切不回来（这正是"点 + 之后 PDF 点不开"）。
        这里补上这次丢失的切换。

        注意：tab_clicked 在 QTabBar 自身处理鼠标事件之前发出，
        此刻 currentIndex 可能还是旧值，因此不能拿它做判断依据，
        一律按"用户想看这个标签"处理。
        """
        if index < 0 or index >= len(self.documents):
            return
        if self.stack.currentWidget() is self.documents[index].scroll:
            # 已经在这个文档上，无需重复切换（避免多余的缩略图重建）
            return
        self._switch_to(index)

    def _on_tab_moved(self, from_idx, to_idx):
        """标签被拖动后，同步底层 documents 列表顺序，使内容跟随标签。"""
        if from_idx == to_idx:
            return
        if not (0 <= from_idx < len(self.documents)):
            return
        e = self.documents.pop(from_idx)
        self.documents.insert(to_idx, e)
        # 首页状态下（current == -1）只同步 documents 顺序，绝不能动 stack：
        # 此刻 tabs.currentIndex() 是过期值（_show_home 无法把索引清成 -1），
        # 拿它去 setCurrentWidget 会让某个文档凭空"复活"显示出来。
        if self.current < 0:
            return
        # 当前文档索引随顺序变化更新
        self.current = self.title_bar.tabs.currentIndex()
        if 0 <= self.current < len(self.documents):
            self.stack.setCurrentWidget(self.documents[self.current].scroll)

    def _switch_to(self, index):
        if index < 0 or index >= len(self.documents):
            self._show_home()
            return
        self.current = index
        e = self.documents[index]
        self.stack.setCurrentWidget(e.scroll)
        self.sidebar.setVisible(True)

        self.title_bar.tabs.blockSignals(True)
        self.title_bar.set_home_mode(False)
        self.title_bar.tabs.setCurrentIndex(index)
        self.title_bar.tabs.blockSignals(False)

        self.thumbs.load(e.doc)
        self.thumbs.highlight_page(e.view.current_center_page())

        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, max(1, e.page_count))
        self.page_spin.setValue(e.view.current_center_page() + 1)
        self.page_spin.blockSignals(False)
        self.page_total.setText("/ %d" % e.page_count)

        self.zoom_combo.blockSignals(True)
        self.zoom_combo.setValue(int(round(e.view.zoom * 100)))
        self.zoom_combo.blockSignals(False)

        self._refresh_color_chip()
        self._refresh_action_state()

    def _add_tab(self, title):
        self.title_bar.tabs.blockSignals(True)
        idx = self.title_bar.add_tab(title)
        self.title_bar.tabs.setTabToolTip(idx, title)
        self.title_bar.tabs.blockSignals(False)

    def _close_tab(self, index):
        if index < 0 or index >= len(self.documents):
            return
        e = self.documents[index]
        if e.doc.has_unsaved():
            r = QMessageBox.question(
                self, "未保存的批注",
                "「%s」有未保存的批注。是否保存？" % e.title,
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                return
            if r == QMessageBox.Save:
                try:
                    e.doc.save_annotations()
                except Exception as ex:
                    QMessageBox.critical(self, "保存失败", str(ex))
                e.view.invalidate()

        self.stack.removeWidget(e.scroll)
        e.scroll.setParent(None)
        e.scroll.deleteLater()
        e.close()

        self.title_bar.tabs.blockSignals(True)
        self.title_bar.remove_tab(index)
        self.title_bar.tabs.blockSignals(False)

        del self.documents[index]
        self.thumbs.load(None)

        if not self.documents:
            self._show_home()
        else:
            self._switch_to(min(index, len(self.documents) - 1))

    # ================= 打开 =================
    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 PDF", "", "PDF 文件 (*.pdf);;所有文件 (*.*)")
        if path:
            self.open_path(path)

    def open_path(self, path):
        if not path:
            return
        ap = os.path.normcase(os.path.abspath(path))
        for i, d in enumerate(self.documents):
            if os.path.normcase(os.path.abspath(d.path)) == ap:
                self._switch_to(i)
                return
        try:
            e = DocEntry(path)
        except Exception as ex:
            QMessageBox.critical(self, "打开失败", str(ex))
            return

        cfg = getattr(self, "_set", {})
        bg = QColor(cfg.get("page_bg", "#e8eaed"))
        e.scroll.setStyleSheet(
            "PageView{background:%s;border:none;}" % bg.name())
        e.view.set_page_bg(bg)
        e.view.page_shadow = cfg.get("page_shadow", True)
        e.view.animations = cfg.get("animations", True)
        e.view.pen_width = cfg.get("pen_width", 2.0)
        e.view.pen_opacity = cfg.get("pen_opacity", 100) / 100.0
        e.view.note_font_size = self._note_font_size
        # 新开文档直接按用户设置的清晰度渲染，避免先用低清图再重渲染
        e.view.render_scale = self._clean_render_scale(
            cfg.get("render_scale", 1.0))

        e.view.annotations_changed.connect(self._refresh_action_state)
        e.view.text_unavailable.connect(self._on_text_unavailable)
        e.view.note_create_requested.connect(self._on_note_create)
        e.view.note_edit_requested.connect(self._on_note_edit)
        # view-ui 新增的信号：选中/取消选中文本注释时发出，
        # 用来刷新删除按钮和字号控件显示值
        if hasattr(e.view, "note_selection_changed"):
            e.view.note_selection_changed.connect(self._refresh_note_state)
        e.view.ocr_region_requested.connect(self._on_ocr_region)
        e.view.setCursor(Qt.IBeamCursor)
        e.scroll.verticalScrollBar().valueChanged.connect(self._on_scroll)

        self.documents.append(e)
        self.stack.addWidget(e.scroll)
        self._add_tab(e.title)
        self._switch_to(len(self.documents) - 1)
        self._add_recent(path)
        self.fit_width()

    # ================= 缩放 =================
    def _update_zoom_label(self):
        v = self.view
        if v:
            self.zoom_combo.blockSignals(True)
            self.zoom_combo.setValue(int(round(v.zoom * 100)))
            self.zoom_combo.blockSignals(False)

    def zoom_by(self, factor):
        v = self.view
        if v is None:
            return
        v.set_zoom(v.zoom * factor)
        self._update_zoom_label()

    def _zoom_combo_changed(self, val):
        v = self.view
        if v is None:
            return
        v.set_zoom(val / 100.0)

    def fit_width(self):
        """适应宽度：宽度贴合视口，垂直位置保持不变。"""
        v, d = self.view, self.doc
        if v is None or d is None or d.page_count() == 0:
            return
        vw = v.viewport().width() - 28
        maxw = v.max_page_width
        if maxw <= 0 or vw <= 0:
            return
        # 保持当前页与页内位置：用户常在阅读到某处时切换适应宽度
        anchor = None
        vbar = v.verticalScrollBar()
        hbar = v.horizontalScrollBar()
        anchor = (hbar.value() + v.viewport().width() / 2.0,
                  vbar.value() + v.viewport().height() / 2.0)
        v.set_zoom(vw / maxw, anchor=anchor)
        self._update_zoom_label()

    def fit_page(self):
        """整页显示：按当前页宽高与视口比例缩放，使整页完整可见。

        与「适应宽度」不同，这个操作语义上是要把某一页完整放进视口，
        因此缩放后把该页滚到视口顶部，而不是保持原来的滚动位置。
        """
        e = self.entry
        if e is None or e.page_count == 0:
            return
        v = e.view
        vp = v.viewport()
        avail_w = vp.width() - 28
        avail_h = vp.height() - 28
        if avail_w <= 0 or avail_h <= 0:
            return
        idx = v.current_center_page()
        if 0 <= idx < len(e.doc.page_rects):
            pw, ph = e.doc.page_rects[idx]
        else:
            pw, ph = 595.0, 842.0
        if pw <= 0 or ph <= 0:
            return
        # 锚点取该页顶部中线，缩放后仍停在该页顶部
        v.set_zoom(min(avail_w / pw, avail_h / ph), anchor=None)
        if 0 <= idx < len(v.page_offsets):
            v.verticalScrollBar().setValue(
                max(0, int(v.page_offsets[idx] - v.margin)))
        self._update_zoom_label()

    # ================= 滚动 / 页码 =================
    def _on_scroll(self):
        e = self.entry
        if e is None:
            return
        e.view.notify_scrolling()
        idx = e.view.current_center_page()
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(idx + 1)
        self.page_spin.blockSignals(False)
        # 主动跳转过程中不覆盖高亮：此时 _visible_pages 尚未刷新，
        # current_center_page() 还是旧值，会把手动选中的页改回上一页。
        if getattr(self, "_jumping", False):
            return
        self._pending_hl = idx
        self._hl_timer.start()

    def _do_highlight(self):
        if self._pending_hl >= 0:
            self.thumbs.highlight_page(self._pending_hl)

    def _goto_page_from_spin(self):
        e = self.entry
        if e is None:
            return
        self.goto_page(self.page_spin.value() - 1)

    def goto_page(self, index):
        e = self.entry
        if e is None:
            return
        if index < 0 or index >= e.page_count:
            return
        # 注意：_page_rect_on_view 返回的是**视口坐标**（已减去滚动偏移），
        # 不能直接用来设置滚动条。必须用内容坐标 page_offsets，
        # 否则从后面的页往回跳时算出的值是负数，被钳到 0 直接跳到顶部。
        v = e.view
        target = 0
        if 0 <= index < len(v.page_offsets):
            target = int(round(v.page_offsets[index] - v.margin))
        # 抑制滚动回调对高亮的覆盖，并取消待执行的高亮任务
        self._hl_timer.stop()
        self._jumping = True
        self._pending_hl = index
        self._jump_target = index
        e.scroll.verticalScrollBar().setValue(max(0, target))
        # 页码框与缩略图高亮都直接跟随目标页
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(index + 1)
        self.page_spin.blockSignals(False)
        self.thumbs.highlight_page(index)
        # 等布局/绘制稳定后解除抑制
        QTimer.singleShot(200, self._finish_jump)

    def _finish_jump(self):
        self._jumping = False
        e = self.entry
        if e is None:
            return
        # 以目标页为准，避免 _visible_pages 尚未刷新造成偏差
        idx = getattr(self, "_jump_target", e.view.current_center_page())
        self._pending_hl = idx
        self.thumbs.highlight_page(idx)
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(idx + 1)
        self.page_spin.blockSignals(False)

    def _on_thumb_clicked(self, item):
        idx = self.thumbs.index_of(item)
        if idx >= 0:
            self.goto_page(idx)

    # ================= 侧栏 =================
    def toggle_sidebar(self):
        """折叠/展开缩略图侧栏。用属性动画驱动一个 0~1 的进度，
        在每帧里按进度设置 splitter 尺寸，避免只改 maximumWidth 导致
        侧栏被 splitter 瞬间压回 0（表现为闪一下就不见）。"""
        idx = self.splitter.indexOf(self.sidebar)
        if idx < 0:
            return
        sizes = self.splitter.sizes()
        total = sum(sizes) or self.splitter.width()
        cur = sizes[idx]
        sidebar_idx = idx
        other = 1 - sidebar_idx

        if getattr(self, "_sidebar_open", True):
            self._sidebar_last = cur if cur > 1 else getattr(self, "_sidebar_last", 200)
            start, end = cur, 0
            self._sidebar_open = False
        else:
            w = getattr(self, "_sidebar_last", 200)
            start, end = cur, w
            self._sidebar_open = True

        if self._sidebar_anim is not None:
            self._sidebar_anim.stop()
        anim = QPropertyAnimation(self, b"sidebarWidth", self)
        anim.setDuration(200)
        anim.setEasingCurve(QEasingCurve.InOutCubic)
        anim.setStartValue(float(start))
        anim.setEndValue(float(end))
        if end < 1:
            anim.finished.connect(self._on_sidebar_collapsed)
        else:
            self.sidebar.setVisible(True)
        self._sidebar_anim = anim
        anim.start()

    def _on_sidebar_collapsed(self):
        # 折叠动画结束后隐藏侧栏，确保彻底收起（避免残留细条）
        idx = self.splitter.indexOf(self.sidebar)
        if idx >= 0 and not self._sidebar_open:
            self.sidebar.setVisible(False)

    def _get_sidebar_width(self):
        return float(getattr(self, "_sidebar_w", 0.0))

    def _set_sidebar_width(self, w):
        self._sidebar_w = float(w)
        idx = self.splitter.indexOf(self.sidebar)
        if idx < 0:
            return
        sizes = self.splitter.sizes()
        total = sum(sizes)
        if total <= 0:
            return
        wi = int(round(w))
        if idx == 0:
            self.splitter.setSizes([wi, max(0, total - wi)])
        else:
            self.splitter.setSizes([max(0, total - wi), wi])

    sidebarWidth = Property(float, _get_sidebar_width, _set_sidebar_width)

    def _on_splitter_moved(self, _pos, _index):
        """用户拖动分隔条后记住侧栏宽度，下次打开沿用。

        只在侧栏可见且宽度合理时记录：折叠动画期间会经过各种中间值，
        不能把 0 当成用户意图写进设置。
        """
        if not self.sidebar.isVisible():
            return
        idx = self.splitter.indexOf(self.sidebar)
        if idx < 0:
            return
        w = self.splitter.sizes()[idx]
        if w < 60:
            return
        self._sidebar_last = w
        self._set["sidebar_width"] = w
        QSettings("CuckooPDF", "Reader").setValue("sidebar_width", w)

    # ================= 工具 =================
    def _clear_tools(self, keep=None):
        """取消其他工具的勾选状态，keep 为当前要保留的工具名。"""
        for name, act in (("pen", self.act_pen),
                          ("eraser", self.act_eraser),
                          ("note", self.act_note),
                          ("ocr", self.act_ocr_region)):
            if name == keep:
                continue
            if act.isChecked():
                act.blockSignals(True)
                act.setChecked(False)
                act.blockSignals(False)

    def _apply_tool(self):
        """根据当前勾选状态，统一决定 PageView 的工具与光标。"""
        v = self.view
        if v is None:
            return
        if self.act_pen.isChecked():
            v.tool = "pen"
            v.setCursor(Qt.CrossCursor)
        elif self.act_eraser.isChecked():
            v.tool = "eraser"
            v.setCursor(Qt.PointingHandCursor)
        elif self.act_note.isChecked():
            v.tool = "note"
            v.setCursor(Qt.CrossCursor)
        elif self.act_ocr_region.isChecked():
            v.tool = "ocr"
            v.setCursor(Qt.CrossCursor)
        else:
            # 无工具：文本选择随鼠标自动生效（见 PageView 的浏览模式处理）
            v.tool = None
            v.setCursor(Qt.IBeamCursor)

    def _set_pen(self, on):
        if on:
            self._clear_tools("pen")
        self._apply_tool()

    def _set_eraser(self, on):
        if on:
            self._clear_tools("eraser")
        self._apply_tool()

    def _set_note(self, on):
        if on:
            self._clear_tools("note")
        else:
            v = self.view
            if v is not None:
                v.clear_note_selection()
        self._apply_tool()

    def _set_ocr(self, on):
        if on:
            self._clear_tools("ocr")
        self._apply_tool()

    def copy_selection(self):
        v = self.view
        if v is None:
            return
        text = v.selected_text()
        if not text:
            self.statusBar().showMessage("没有选中的文字。", 2500)
            return
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage(
            "已复制 %d 个字符。" % len(text), 2500)

    def pick_color(self):
        v = self.view
        if v is None:
            return
        c = QColorDialog.getColor(v.pen_color, self, "选择批注颜色")
        if c.isValid():
            v.pen_color = c
            self._refresh_color_chip()

    def _refresh_color_chip(self):
        v = self.view
        c = v.pen_color if v else QColor(220, 40, 40)
        self.color_chip.setStyleSheet(
            "QToolButton{background:%s;border-radius:11px;"
            "border:1px solid #c8ccd2;}"
            "QToolButton:hover{border:1px solid #8b9099;}" % c.name())

    def _change_width(self, val):
        v = self.view
        if v:
            v.pen_width = float(val)

    def _change_opacity(self, val):
        v = self.view
        if v:
            v.pen_opacity = float(val) / 100.0

    def clear_current_page(self):
        e = self.entry
        if e is None:
            return
        idx = e.view.current_center_page()
        e.view.clear_page_annotations(idx)
        self.statusBar().showMessage(
            "已清除第 %d 页未保存的批注" % (idx + 1), 3000)

    # ================= 撤销 / 重做 =================
    def undo(self):
        if self.view:
            self.view.undo()

    def redo(self):
        if self.view:
            self.view.redo()

    # ================= OCR =================
    def _ocr_settings(self):
        cfg = getattr(self, "_set", {})
        return {
            "output": int(cfg.get("ocr_output", 0)),
            "dpi": int(cfg.get("ocr_dpi", 300)),
        }

    def _ocr_spinner(self):
        """取得（懒创建）页面视图右上角的小转圈。"""
        v = self.view
        if v is None:
            return None
        spinner = getattr(self, "_spinner", None)
        vp = v.viewport()
        # 转圈绑在当前视口上：切文档后视口变了要重新创建
        if spinner is None or spinner.parentWidget() is not vp:
            try:
                spinner.hide()
            except Exception:
                pass
            from busy_spinner import BusySpinner
            spinner = BusySpinner(vp)
            self._spinner = spinner
        return spinner

    def _run_ocr_async(self, worker, on_done, title="正在识别…"):
        """在后台线程执行 OCR，只显示右上角转圈，不弹任何窗口。

        关键点 1：结果回调必须回到 GUI 线程执行。
        PySide6 中把信号连接到**普通函数**时默认走 DirectConnection，
        回调会在工作线程里运行；那样再调用 thread.wait() 就成了
        「工作线程等待自己退出」的永久死锁，且跨线程碰 UI 会崩溃。
        这里用 QThread 子类 + 连接到 MainWindow（QObject）的槽，
        信号自动走队列连接，回调在 GUI 线程执行。

        关键点 2：**不要用 QProgressDialog**。它是一个模态/浮层窗口，
        会挡住屏幕中央、抢走焦点，识别期间用户看不清正在识别哪块区域，
        也无法滚动或缩放下一步。改为在视图右上角显示一个非模态、
        鼠标可穿透的小转圈（见 busy_spinner.BusySpinner）。
        """
        from PySide6.QtCore import QThread, Signal

        outer = self

        class _OcrThread(QThread):
            done = Signal(object)

            def __init__(self, fn):
                super().__init__()
                self._fn = fn

            def run(self):
                try:
                    result = self._fn()
                except Exception as ex:
                    result = ("__error__", str(ex))
                self.done.emit(result)

        spinner = self._ocr_spinner()
        if spinner is not None:
            spinner.start()
            self.statusBar().showMessage(title, 0)

        thread = _OcrThread(worker)

        def _stop_busy():
            if spinner is not None:
                try:
                    spinner.stop()
                except Exception:
                    pass
            try:
                outer.statusBar().clearMessage()
            except Exception:
                pass

        def _finished(result):
            # 本函数由队列连接调用，运行在 GUI 线程
            _stop_busy()
            if (isinstance(result, tuple) and len(result) == 2
                    and result[0] == "__error__"):
                QMessageBox.critical(outer, "OCR 失败", str(result[1]))
                return
            try:
                on_done(result)
            except Exception as ex:
                QMessageBox.critical(outer, "OCR 出错", str(ex))

        thread.done.connect(_finished)
        # 兜底：线程异常结束/被丢弃时也要收掉转圈，避免一直转
        thread.finished.connect(_stop_busy)
        # 线程结束后自行释放，避免堆积
        thread.finished.connect(thread.deleteLater)
        # 保活引用，防止被 GC
        self._ocr_thread = thread
        thread.start()

    def _on_ocr_region(self, page, rect):
        v = self.view
        e = self.entry
        if v is None or e is None:
            return
        import ocr_engine
        if not ocr_engine.available():
            QMessageBox.warning(
                self, "OCR 不可用",
                "未找到 RapidOCR。请先安装：\n\npip install rapidocr onnxruntime")
            return
        cfg = self._ocr_settings()
        doc = e.doc

        def worker():
            items = doc.ocr_region(page, rect, dpi=cfg["dpi"])
            return items

        def done(items):
            if not items:
                QMessageBox.information(self, "OCR", "该区域没有识别到文字。")
                return
            import ocr_engine
            text = ocr_engine.to_text(items)
            if cfg["output"] == 1:
                # 「同时写回文本层」是给"让当前页可搜索/可复制"用的后台动作，
                # 用户已经知道要做什么、也看不到需要阅读的文本，
                # 再弹一个结果对话框只是打断阅读。这里只写回 + 状态栏提示。
                n = doc.write_invisible_text(page, items, dpi=cfg["dpi"])
                # 必须清掉该页的文字缓存，否则文字选择仍读旧的空数据
                e.view._text_cache.pop(page, None)
                # 文本层写在主文档内存里，工作线程看不到，必须同步重渲染
                e.view._rerender_now(page)
                self.statusBar().showMessage(
                    "已识别 %d 行，并写回文本层（%d 段文字可搜索）。"
                    % (len(items), n), 4000)
                return
            # 「仅显示结果」：用户的目的就是看识别出的文字，才需要弹窗
            info = "已识别 %d 行文字。" % len(items)
            OcrResultDialog(text, "选框 OCR", info, self).exec()

        self._run_ocr_async(worker, done, "正在识别选区…")

    def _commit_note(self, v, page, rect, text, fontsize):
        """调用 commit_note 并透传字号。

        view-ui 正在并行给 PageView.commit_note 加 fontsize 参数，
        在它落地之前该方法还是 3 参签名。这里先按契约传参，
        遇到 TypeError 再退回旧签名，保证并行开发期间功能不崩；
        接口一旦对齐就自动走带字号的路径。
        """
        try:
            return v.commit_note(page, rect, text, fontsize=fontsize)
        except TypeError:
            return v.commit_note(page, rect, text)

    def _on_note_create(self, page, rect):
        v = self.view
        if v is None:
            return
        text, ok = QInputDialog.getMultiLineText(
            self, "添加文本", "请输入要添加的文字：", "")
        if not ok or not text.strip():
            return
        # 字号取自用户设置的默认值（不是控件当前显示值——
        # 控件可能正显示某条旧注释的字号）
        if self._commit_note(v, page, rect, text, self._note_font_size):
            self.statusBar().showMessage(
                "已添加文本（%d pt）。" % self._note_font_size, 2500)
            self._refresh_note_state()

    def _on_note_edit(self, page, note):
        v = self.view
        if v is None:
            return
        text, ok = QInputDialog.getMultiLineText(
            self, "编辑文本", "修改文字内容：", note.get("text", ""))
        if not ok:
            return
        if v.doc.update_text_note(page, note["annot"], None, text):
            v.invalidate_notes(page)
            v.images.pop(page, None)
            # 必须同步重渲染：_request_render 会派给工作线程，
            # 而工作线程持有独立的 MuPDF 文档，看不到主文档内存里的改动，
            # 结果就是"文字改了但画面没变"。
            v._rerender_now(page)
            self.statusBar().showMessage("已更新文本。", 2500)
            self._refresh_note_state()

    def _on_text_unavailable(self, page):
        self.statusBar().showMessage(
            "第 %d 页没有可提取的文字（可能是扫描件，需要 OCR）。"
            % (page + 1), 5000)

    def _refresh_action_state(self):
        v = self.view
        has = v is not None
        for a in (self.act_save, self.act_undo, self.act_redo, self.act_pen,
                  self.act_eraser, self.act_note,
                  self.act_ocr_region,
                  self.act_copy, self.act_clear, self.act_zoom_in,
                  self.act_zoom_out, self.act_fit, self.act_print,
                  self.act_sidebar, self.act_export):
            a.setEnabled(has)
        if has:
            self.act_undo.setEnabled(v.can_undo())
            self.act_redo.setEnabled(v.can_redo())
        # 删除文本 / 字号控件受「是否有选中注释」控制
        self._refresh_note_state()

    def _note_selection(self):
        """当前选中的文本注释（没有则为 None）。

        view-ui 提供的主接口是 selected_note()，契约里还提到保留
        get_selected_note()，两个都试一下，避免并行开发期间顺序不同步。
        """
        v = self.view
        if v is None:
            return None
        for name in ("selected_note", "get_selected_note"):
            getter = getattr(v, name, None)
            if getter is None:
                continue
            try:
                note = getter()
            except Exception:
                continue
            if note is not None:
                return note
        return None

    def _fit_note_font_spin_width(self):
        """按当前 UI 字体把字号控件宽度压到「刚好放得下 96 pt」的最小值。

        工具栏宽度有限（默认 62px 已够用），但设置里的界面字号可以调大到
        16.5pt，此时 62px 会截断文本。这里取「稿定最小值 62」与
        「文本实际需要」两者的大者，既保持默认外观又不会在放大字体后露馅。
        """
        base = 62
        try:
            fm = self.note_font_spin.fontMetrics()
            # 样式表的内边距已经在 QSpinBox 的 62px 里，lineEdit 实测宽度
            # 就等于控件宽度，所以只需要留 2px 余量
            need = fm.horizontalAdvance("96 pt") + 2
            base = max(base, need)
        except Exception:
            pass
        # 最多不超过 110，避免把工具栏撑爆
        self.note_font_spin.setFixedWidth(min(base, 110))

    def _refresh_note_state(self):
        """刷新删除按钮的启停，以及字号控件的显示值。

        关键：控件显示值 != 新建默认字号。选中注释时控件显示该注释字号，
        取消选中后回到 self._note_font_size（用户设置的默认值），
        全程都不改默认值，否则"看一眼旧注释"就把默认字号改了。
        """
        v = self.view
        note = self._note_selection()
        self.act_del_note.setEnabled(note is not None)
        if v is not None and note is not None:
            fs = note.get("fontsize")
            if fs is None:
                fs = getattr(v, "note_font_size", self._note_font_size)
            shown = int(round(float(fs)))
            shown = max(self.note_font_spin.minimum(),
                        min(self.note_font_spin.maximum(), shown))
        else:
            shown = int(round(float(self._note_font_size)))
            shown = max(self.note_font_spin.minimum(),
                        min(self.note_font_spin.maximum(), shown))
        # blockSignals：把控件显示值同步过去，不代表用户改了默认值，
        # 否则 valueChanged 会把 _note_font_size 覆盖成旧注释的字号。
        self.note_font_spin.blockSignals(True)
        self.note_font_spin.setValue(shown)
        self.note_font_spin.blockSignals(False)

    def delete_selected_note(self):
        v = self.view
        if v is None:
            return
        try:
            ok = v.delete_selected_note()
        except Exception as ex:
            self.statusBar().showMessage("删除文本失败：%s" % ex, 4000)
            return
        if ok:
            self.statusBar().showMessage("已删除选中的文本。", 2500)
        else:
            self.statusBar().showMessage("没有选中的文本可删除。", 2500)
        self._refresh_note_state()
        return ok

    def _change_note_fontsize(self, val):
        """字号控件变化：更新新建默认值，并对选中注释立即改字号。"""
        self._note_font_size = int(val)
        # 只有用户真的动了控件才会走到这里（程序同步用 blockSignals），
        # 所以可以安全地持久化
        QSettings("CuckooPDF", "Reader").setValue(
            "note_font_size", self._note_font_size)
        v = self.view
        if v is None:
            return
        v.note_font_size = self._note_font_size
        note = self._note_selection()
        if note is None:
            return
        # 选中了已有注释：控件改值同时也改这条注释的字号。
        # 注意 set_selected_note_fontsize 只在 view-ui 落地后才存在；
        # 没有它时只更新新建默认值，不做破坏性调用。
        setter = getattr(v, "set_selected_note_fontsize", None)
        if setter is None:
            return
        try:
            ok = setter(self._note_font_size)
        except Exception:
            return
        if ok:
            self.statusBar().showMessage(
                "已把选中文本字号改为 %d pt。" % self._note_font_size, 2500)

    # ================= 保存 =================
    def save_annotations(self):
        e = self.entry
        if e is None:
            return
        if not e.doc.has_unsaved():
            self.statusBar().showMessage("没有新的批注需要保存。", 3000)
            return
        try:
            _ok, dirty = e.doc.save_annotations()
        except Exception as ex:
            QMessageBox.critical(self, "保存失败", str(ex))
            return
        # 用主文档重渲染有改动的页：缓存里仍是保存前的图像，
        # 不重渲染的话画面会"退回"到没有注释的状态
        for pno in (dirty or ()):
            img = e.doc.render_sync(pno, e.view.effective_scale())
            if img is not None and not img.isNull():
                e.view.images[pno] = img
                e.view.images.move_to_end(pno)
                e.view._pixmaps.pop(pno, None)
        e.view.reset_history()
        e.view.invalidate()
        for pno in (dirty or ()):
            e.view._request_render(pno)
        e.view.viewport().update()
        self.statusBar().showMessage("批注已增量保存到文件。", 4000)

    # ================= 打印 =================
    def do_print(self):
        e = self.entry
        if e is None or e.page_count == 0:
            return
        cur = e.view.current_center_page()
        dlg = PrintDialog(e.doc, cur, self)
        dlg.exec()

    # ================= 最近文件 =================
    def _load_recent(self):
        s = QSettings("CuckooPDF", "Reader")
        rec = s.value("recent", []) or []
        rec = [p for p in rec if isinstance(p, str) and os.path.exists(p)]
        self.home.set_recent(rec, self._read_opened_times())

    def _read_opened_times(self):
        """读出「最近打开时间」表：{路径: 时间戳}。

        存成两份平行的字符串列表（QSettings 对 dict 的序列化在不同
        Qt 版本上表现不一致，字符串列表最稳）。
        """
        s = QSettings("CuckooPDF", "Reader")
        paths = s.value("recent_opened_paths", []) or []
        times = s.value("recent_opened_times", []) or []
        out = {}
        for p, t in zip(paths, times):
            try:
                out[str(p)] = float(t)
            except (TypeError, ValueError):
                continue
        return out

    def _add_recent(self, path):
        s = QSettings("CuckooPDF", "Reader")
        rec = s.value("recent", []) or []
        ap = os.path.abspath(path)
        rec = [p for p in rec if os.path.normcase(p) != os.path.normcase(ap)]
        rec.insert(0, ap)
        rec = rec[:10]
        s.setValue("recent", rec)

        # 记录打开时间。「最近打开」分组靠它，文件自身的修改时间不能代表
        # 用户何时打开过它。
        opened = self._read_opened_times()
        opened[ap] = time.time()
        # 只保留仍在 recent 里的条目，避免无限增长
        keep = {os.path.normcase(p) for p in rec}
        opened = {p: t for p, t in opened.items()
                  if os.path.normcase(p) in keep}
        s.setValue("recent_opened_paths", list(opened.keys()))
        s.setValue("recent_opened_times", [opened[k] for k in opened])

        self.home.set_recent(rec, opened)

    def _clear_recent(self):
        r = QMessageBox.question(
            self, "清空历史", "确定要清空最近打开记录吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        s = QSettings("CuckooPDF", "Reader")
        s.setValue("recent", [])
        s.setValue("recent_opened_paths", [])
        s.setValue("recent_opened_times", [])
        self.home.set_recent([], {})

    # ================= 无边框窗口：边缘缩放 =================
    # 重要：nativeEvent 内绝不能调用 self.winId() / self.isMaximized() /
    # self.devicePixelRatioF() 等 Qt 窗口方法——它们会重入 nativeEvent，
    # 造成无限递归（栈溢出崩溃）。这里一律用 Win32 API 与消息自带字段。
    def nativeEvent(self, eventType, message):
        if eventType != "windows_generic_MSG":
            return super().nativeEvent(eventType, message)
        try:
            msg = wintypes.MSG.from_address(int(message))
        except Exception:
            return super().nativeEvent(eventType, message)

        user32 = ctypes.windll.user32
        hwnd = int(msg.hWnd)

        # WM_NCCALCSIZE：裁掉非客户区，隐藏系统边框/标题栏，
        # 同时保留窗口由系统管理（Aero Snap 生效）。
        if msg.message == 0x0083:   # WM_NCCALCSIZE
            if not msg.wParam:
                return super().nativeEvent(eventType, message)
            try:
                params = ctypes.cast(
                    ctypes.c_void_p(msg.lParam),
                    ctypes.POINTER(_NCCALCSIZE_PARAMS)).contents
                rgrc = params.rgrc[0]
                if user32.IsZoomed(hwnd):
                    # 最大化（含拖到顶部触发的 Aero Snap）：客户区设为
                    # 显示器工作区，避免贴边内容被裁。
                    mon = user32.MonitorFromWindow(hwnd, 2)
                    mi = _MONITORINFO()
                    mi.cbSize = ctypes.sizeof(_MONITORINFO)
                    user32.GetMonitorInfoW(mon, ctypes.byref(mi))
                    rgrc.left = mi.rcWork.left
                    rgrc.top = mi.rcWork.top
                    rgrc.right = mi.rcWork.right
                    rgrc.bottom = mi.rcWork.bottom
            except Exception:
                pass
            return True, 0

        # 边缘缩放：最大化时不需要处理
        if msg.message == 0x0084 and not user32.IsZoomed(hwnd):   # WM_NCHITTEST
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            x = ctypes.c_short(msg.lParam & 0xFFFF).value
            y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
            dpi = user32.GetDpiForWindow(hwnd) or 96
            b = max(6, int(round(6 * dpi / 96.0)))
            left = x < rect.left + b
            right = x > rect.right - b
            top = y < rect.top + b
            bottom = y > rect.bottom - b
            if top and left:
                return True, 13
            if top and right:
                return True, 14
            if bottom and left:
                return True, 16
            if bottom and right:
                return True, 17
            if left:
                return True, 10
            if right:
                return True, 11
            if top:
                return True, 12
            if bottom:
                return True, 15

        return super().nativeEvent(eventType, message)

    # ================= 关闭 =================
    def closeEvent(self, event):
        for e in list(self.documents):
            if e.doc.has_unsaved():
                r = QMessageBox.question(
                    self, "未保存的批注",
                    "「%s」有未保存的批注。是否保存后退出？" % e.title,
                    QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
                if r == QMessageBox.Cancel:
                    event.ignore()
                    return
                if r == QMessageBox.Save:
                    try:
                        e.doc.save_annotations()
                    except Exception as ex:
                        QMessageBox.critical(self, "保存失败", str(ex))
                    e.view.invalidate()
            e.close()
        super().closeEvent(event)
