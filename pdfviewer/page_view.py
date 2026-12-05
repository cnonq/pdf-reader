import bisect
import inspect
import time
from collections import OrderedDict

from PySide6.QtCore import Qt, QRect, QRectF, Signal, QTimer, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QPainterPath, QImage
from PySide6.QtWidgets import (QAbstractScrollArea, QFrame, QWidget,
                               QMenu, QApplication)


def _pt_seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    if dx == 0.0 and dy == 0.0:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    cx, cy = ax + t * dx, ay + t * dy
    return ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5


class PageView(QAbstractScrollArea):
    """虚拟滚动视图，支持手绘、橡皮擦与撤销/重做。

    继承 QAbstractScrollArea 而非 QWidget：视口尺寸固定为窗口大小，
    只绘制可见区域，滚动时仅重绘视口。
    早先版本用 QScrollArea 承载一个"高度等于全部页面"的 QWidget，
    超大文档下会生成几百 MB 的后备位图，每次滚动都在 CPU 上搬运，
    这是卡顿的真正原因（实测 paintEvent 仅 2ms，滚动却要 15ms/步）。
    """

    MAX_CACHE = 40
    # 清晰度倍率上限。2 倍时单页已约 20MB（dpr=2 屏上 81MB），
    # 再往上内存与渲染耗时代价远超肉眼收益，夹住避免用户误设导致卡死。
    MAX_RENDER_SCALE = 2.0
    annotations_changed = Signal()
    text_unavailable = Signal(int)
    note_create_requested = Signal(int, object)
    note_edit_requested = Signal(int, object)
    note_selection_changed = Signal()
    ocr_region_requested = Signal(int, object)

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        # 视口默认用普通 QWidget（CPU raster）。
        #
        # 曾尝试把视口换成 QOpenGLWidget 走 GPU 合成，实测反而更慢：
        # 纯静态图像滚动场景下，GPU 路径每帧都要把整屏图像重新上传成
        # 纹理再交换缓冲（约 11-14ms），而 CPU 直接内存 blit 只要 4.4ms。
        # GPU 的优势在复杂滤镜/3D，不适用于这种"搬图"场景。
        # 真正的性能提升来自把 QScrollArea 换成 QAbstractScrollArea：
        # 视口恒为一屏大小，不再为整篇文档分配几百 MB 后备位图。
        # 如需强制 GPU 渲染，可调用 enable_gpu(True)。
        self._gl_viewport = False
        vp = self.viewport()
        vp.setMouseTracking(True)
        vp.setAttribute(Qt.WA_OpaquePaintEvent, True)
        vp.setAutoFillBackground(False)
        # 视口与自身都能持有焦点：QAbstractScrollArea 的按键事件先发给视口，
        # 视口没有 StrongFocus 时 Delete/Backspace 收不到（由 eventFilter 转发）
        vp.setFocusPolicy(Qt.StrongFocus)
        vp.installEventFilter(self)
        self.setFocusPolicy(Qt.StrongFocus)

        self.doc = doc
        self.zoom = 1.0
        # 清晰度倍率：实际渲染矩阵 = zoom × devicePixelRatio × render_scale。
        # - devicePixelRatio：高分屏上 1 个逻辑像素对应多个物理像素，不乘就会
        #   被 drawImage 放大而发虚（这是"打开 PDF 分辨率低"的主要原因）。
        # - render_scale：用户可调的额外倍率，1.0 即"按屏幕原生像素渲染"。
        self.render_scale = 1.0
        self.gap = 12
        self.margin = 12
        self._content_width = 0.0
        self._content_height = 0.0
        self._max_page_width = 200.0
        self.images = OrderedDict()
        # GL 视口下把 QImage 转成 QPixmap 缓存：
        # QPixmap 在 OpenGL 后端里本身就是 GPU 纹理，
        # 只需上传一次，之后每帧直接采样，避免反复上传。
        self._pixmaps = {}
        self._pending = set()
        # 页级渲染版本号：每页每发生一次"主文档同步渲染"就 +1。
        # 工作线程的异步结果可能比同步结果晚到（它读的是文件，
        # 看不到内存里的 FreeText），回来时若无条件覆盖 images，
        # 刚添加的文字就会凭空消失且不会自愈。_inflight 记录"派发时"
        # 的版本号，回来时版本不一致即判为过期结果，直接丢弃。
        self._page_ver = {}         # page -> int
        self._inflight = {}         # page -> 派发时的 _page_ver 值
        self._visible_pages = []
        self.page_offsets = []

        self.tool = None           # None | pen | eraser
        self.pen_color = QColor(220, 40, 40)
        self.pen_width = 2.0
        self.pen_opacity = 1.0
        self.pen_min_dist = 1.6    # 采样最小间距（屏幕像素），过滤冗余点
        self.eraser_radius = 9

        # 外观（由设置控制）
        self.page_bg = QColor(232, 234, 237)
        self.page_shadow = True
        self.animations = True

        self.current_stroke = None
        self.current_page = -1
        self._erasing = None

        # 文本选择
        self._text_cache = {}
        self._sel_page = -1
        self._sel_anchor_idx = 0
        self._sel_range = None      # (起始字符索引, 结束字符索引)
        self._selecting = False

        # 添加文本（FreeText 注释）
        self.text_font_size = 12
        self.note_font_size = 12    # 新建文本的默认字号（main_window 会改写）
        self._fontsize_api = None   # 探测 doc 是否支持 fontsize 参数，None=未探测
        self._notes = {}            # page -> [{annot, rect, text, fontsize}]
        self._note_drag = None      # 拖框创建中的起始页面坐标
        self._note_dragging = False
        self._sel_note = None       # 当前选中的注释 {"page", "rect", "text", "annot"}
        self._note_move = None      # 拖动注释时的状态
        self._note_resize = None    # 缩放手柄拖动状态

        # OCR 选框
        self._ocr_dragging = False
        self._ocr_drag = None       # (page, start, end)

        # 鼠标拖拽平移（滚动条由 QAbstractScrollArea 自身提供）
        self._panning = False
        self._pan_origin = None
        self._pan_start = None

        self.undo_stack = []
        self.redo_stack = []

        # 滚动期间禁用淡入，避免页面反复进出视口时闪烁
        self._scroll_until = 0.0

        # 页面淡入动画
        self._fade = {}
        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(16)
        self._fade_timer.timeout.connect(self._tick_fade)

        self.setMouseTracking(True)
        self.doc.page_ready.connect(self._on_page_ready)
        self.verticalScrollBar().valueChanged.connect(self._on_scrolled)
        self.horizontalScrollBar().valueChanged.connect(self._on_scrolled)
        self._layout()

    # ---------- 布局 ----------
    def _layout(self):
        self.page_offsets = []
        y = float(self.margin)
        for (w, h) in self.doc.page_rects:
            self.page_offsets.append(y)
            y += h * self.zoom + self.gap
        self._content_height = y - self.gap + self.margin
        maxw = max((w for (w, h) in self.doc.page_rects), default=200.0)
        self._max_page_width = maxw
        self._content_width = max(self.viewport().width(),
                                  maxw * self.zoom + self.margin * 2)
        self._update_scrollbars()
        self.viewport().update()

    def _update_scrollbars(self):
        """按内容尺寸与视口尺寸更新滚动条范围。"""
        vp = self.viewport()
        vbar = self.verticalScrollBar()
        vbar.blockSignals(True)
        vbar.setRange(0, int(max(0.0, self._content_height - vp.height())))
        vbar.setPageStep(max(1, vp.height()))
        vbar.setSingleStep(48)
        vbar.blockSignals(False)
        hbar = self.horizontalScrollBar()
        hbar.blockSignals(True)
        hbar.setRange(0, int(max(0.0, self._content_width - vp.width())))
        hbar.setPageStep(max(1, vp.width()))
        hbar.setSingleStep(48)
        hbar.blockSignals(False)

    def scrollContentsBy(self, dx, dy):
        """滚动时平移视口位图，只重绘新露出的区域。

        交给基类做位图 blit（viewport().scroll()），比整屏重绘快得多；
        平移留下的空白条带由随后的 paintEvent 补齐。
        """
        self.notify_scrolling()
        super().scrollContentsBy(dx, dy)

    def _on_scrolled(self, _value=None):
        """滚动时重绘视口并抑制淡入。

        实测必须显式 update()：QAbstractScrollArea 的 scrollContentsBy
        只做位图平移，新露出的区域要由 paintEvent 补齐；仅依赖基类时
        部分环境下不会触发重绘，表现为滚动后画面不更新。
        """
        self.notify_scrolling()
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.doc is None:
            return
        self._content_width = max(self.viewport().width(),
                                  self._max_page_width * self.zoom
                                  + self.margin * 2)
        self._update_scrollbars()
        self.viewport().update()

    def _page_rect_on_view(self, index):
        """返回某页在视口坐标系中的矩形（已减去滚动偏移）。"""
        w, h = self.doc.page_rects[index]
        pw = w * self.zoom
        ph = h * self.zoom
        x = (self._content_width - pw) / 2.0 - self.horizontalScrollBar().value()
        y = self.page_offsets[index] - self.verticalScrollBar().value()
        return QRect(int(round(x)), int(round(y)),
                     int(round(pw)), int(round(ph)))

    def enable_gpu(self, on):
        """切换视口渲染后端。

        on=True 时把视口换成 QOpenGLWidget（GPU 合成）。
        实测在本程序的纯图像滚动场景下，GPU 路径比 CPU raster 慢约 2-3 倍，
        因此默认关闭；保留此开关以便在复杂批注/高 DPI 场景下试验。
        """
        want = bool(on)
        if want == self._gl_viewport:
            return
        try:
            if want:
                from PySide6.QtOpenGLWidgets import QOpenGLWidget
                gl_vp = QOpenGLWidget()
                gl_vp.setMouseTracking(True)
                gl_vp.setAttribute(Qt.WA_OpaquePaintEvent, True)
                gl_vp.setFocusPolicy(Qt.StrongFocus)
                self.setViewport(gl_vp)
                self._gl_viewport = True
            else:
                plain = QWidget()
                plain.setFocusPolicy(Qt.StrongFocus)
                self.setViewport(plain)
                self._gl_viewport = False
            vp = self.viewport()
            vp.setMouseTracking(True)
            vp.setAttribute(Qt.WA_OpaquePaintEvent, True)
            # 新视口同样要 StrongFocus，否则换后端后 Delete/Backspace 失效
            vp.setFocusPolicy(Qt.StrongFocus)
            vp.installEventFilter(self)
            self._pixmaps.clear()
            self.viewport().update()
        except Exception:
            self._gl_viewport = False

    @property
    def max_page_width(self):
        return self._max_page_width

    def set_page_bg(self, color):
        self.page_bg = QColor(color)
        self.viewport().update()

    def set_zoom(self, z, anchor=None):
        """改变缩放，保持视口中心（或指定锚点）对应的页面位置不变。

        早先版本只重算布局与滚动条范围，没有恢复视口中心对应的内容位置：
        放大时 _content_width 从"视口宽度"突变为"页面宽度 × 新缩放"，
        水平滚动条范围随之变大而值仍是 0，视口中心对应的内容点因此左移，
        看起来就像页面整体向右跑。垂直方向同理。
        现以"页索引 + 页内比例"为锚点，缩放后把同一锚点放回视口中心。
        """
        new_zoom = max(0.05, min(float(z), 10.0))
        if abs(new_zoom - self.zoom) < 1e-6:
            return

        vp = self.viewport()
        vbar = self.verticalScrollBar()
        hbar = self.horizontalScrollBar()

        # 锚点：默认取视口中心的内容坐标
        if anchor is None:
            ax = hbar.value() + vp.width() / 2.0
            ay = vbar.value() + vp.height() / 2.0
        else:
            ax, ay = anchor

        page_i, t_y = self._page_at_content_y(ay)
        old_w = max(1.0, self._content_width)
        x_ratio = ax / old_w

        self.zoom = new_zoom
        self.images.clear()
        self._pixmaps.clear()
        self._pending.clear()
        # 缩放后旧的在途结果一律作废：只靠 zoom 相等判断不严谨，
        # 缩放回落（1.0→2.0→1.0）时旧结果会重新"匹配"上新 zoom。
        self._inflight.clear()
        for p in list(self._page_ver.keys()):
            self._page_ver[p] = self._page_ver[p] + 1
        self._fade.clear()
        self._notes.clear()
        self.clear_selection()
        self.clear_note_selection()
        self._layout()

        # 把锚点放回视口中心
        if self.page_offsets and 0 <= page_i < len(self.page_offsets):
            ph = self.doc.page_rects[page_i][1] * new_zoom
            new_ay = self.page_offsets[page_i] + t_y * ph
            vbar.setValue(int(round(new_ay - vp.height() / 2.0)))
        # 水平方向：页面比视口窄时无需滚动（保持居中），
        # 否则按比例恢复，避免放大瞬间页面"向右跳"
        if self._content_width <= vp.width():
            hbar.setValue(0)
        else:
            hbar.setValue(int(round(x_ratio * self._content_width
                                    - vp.width() / 2.0)))
        self.viewport().update()

    def _page_at_content_y(self, y):
        """返回内容坐标 y 所在的页索引与页内比例（0~1）。"""
        if not self.page_offsets:
            return 0, 0.0
        idx = bisect.bisect_right(self.page_offsets, y) - 1
        idx = max(0, min(idx, len(self.page_offsets) - 1))
        h = self.doc.page_rects[idx][1] * self.zoom
        if h <= 0:
            return idx, 0.0
        t = (y - self.page_offsets[idx]) / h
        return idx, max(0.0, min(1.0, t))

    # ---------- 渲染 ----------
    def effective_scale(self):
        """传给 MuPDF 的实际渲染倍率（zoom × 屏幕像素比 × 用户清晰度倍率）。

        paintEvent 仍把图像画进 `pr` 这个逻辑像素矩形，QImage 会自动缩放，
        因此这个倍率只影响"每页渲染多少像素"，不影响任何布局与命中计算。
        """
        try:
            dpr = float(self.viewport().devicePixelRatioF())
        except Exception:
            dpr = 1.0
        if dpr <= 0:
            dpr = 1.0
        try:
            rs = float(self.render_scale)
        except (TypeError, ValueError):
            rs = 1.0
        if rs <= 0:
            rs = 1.0
        rs = max(0.5, min(rs, self.MAX_RENDER_SCALE))
        return max(0.05, self.zoom * dpr * rs)

    def set_render_scale(self, scale):
        """设置清晰度倍率并立即让所有缓存失效。

        必须清空 images/_pixmaps/_pending/_inflight 并 bump _page_ver：
        否则已缓存的旧分辨率图像会继续被画出来（在途的异步结果也会
        回来覆盖），开关看起来"没反应"。
        """
        try:
            v = float(scale)
        except (TypeError, ValueError):
            v = 1.0
        v = max(0.5, min(v, self.MAX_RENDER_SCALE))
        if abs(v - float(getattr(self, "render_scale", 1.0))) < 1e-6:
            return v
        self.render_scale = v
        self._drop_render_cache()
        return v

    def _drop_render_cache(self):
        """作废所有已渲染页面，强制按当前倍率重新渲染。"""
        self.images.clear()
        self._pixmaps.clear()
        self._pending.clear()
        self._inflight.clear()
        for p in list(self._page_ver.keys()):
            self._page_ver[p] = self._page_ver[p] + 1
        self._fade.clear()
        # 重新渲染当前可见页；缓存已空，paintEvent 会自动补请求
        self.viewport().update()

    def changeEvent(self, event):
        """屏幕像素比变化（拖到另一块屏幕 / 改系统缩放）时重渲染。

        effective_scale() 含 devicePixelRatio，dpr 变了但已缓存的页面
        仍是旧像素数；_request_render 又会因 `index in self.images` 早退，
        于是页面永远停留在旧分辨率。必须在这里主动作废缓存。
        """
        if event.type() == QEvent.DevicePixelRatioChange:
            self._drop_render_cache()
        super().changeEvent(event)

    def _request_render(self, index):
        scale = self.effective_scale()
        key = (index, round(scale, 4))
        if key in self._pending:
            return
        # 已有当前缩放下的缓存，无需重复渲染。
        # 早先遗漏这一步，滚动时每帧都会对可见页与预取页重复发起渲染，
        # 120 帧能触发 480 次请求，把线程池占满反过来拖慢主线程。
        if index in self.images:
            return
        # 该页有未保存的注释：工作线程读的是文件，看不到它们，
        # 必须用主文档渲染，否则文字会在重渲染后消失。
        if index in getattr(self.doc, "pending_pages", ()):
            img = self.doc.render_sync(index, scale)
            if img is not None and not img.isNull():
                self.images[index] = img
                self.images.move_to_end(index)
                # 这条分支同样是"主文档同步渲染"，必须 bump 版本号：
                # 否则先前派发、仍在途的异步结果回来时版本号仍匹配，
                # 会把刚同步渲染出的注释文字覆盖掉（同 _rerender_now 的坑）。
                self._page_ver[index] = self._page_ver.get(index, 0) + 1
                self._evict()
                self.viewport().update(self._page_rect_on_view(index))
            return
        self._pending.add(key)
        # 记录派发时的页版本号，异步结果回来时据此判断是否已过期
        self._inflight[index] = self._page_ver.get(index, 0)
        self.doc.render(index, scale)

    def _on_page_ready(self, index, zoom, img):
        """工作线程渲染完成。

        注意参数名仍叫 zoom，但它是**渲染倍率**（zoom × dpr × render_scale），
        与 self.zoom 不是同一个量，比较时必须用 effective_scale()。
        """
        key = (index, round(zoom, 4))
        self._pending.discard(key)
        if abs(zoom - self.effective_scale()) > 1e-4:
            return
        # 关键校验：主文档同步渲染（_rerender_now）已经把该页版本号 +1，
        # 这里持有的是派发时的旧版本号——不一致说明结果已过期，丢弃。
        # 否则迟到的工作线程图像会覆盖掉内存改动（文字添加后消失且不自愈）。
        if self._inflight.get(index) != self._page_ver.get(index, 0):
            return
        if img is not None and not img.isNull():
            self.images[index] = img
            self.images.move_to_end(index)
            self._pixmaps.pop(index, None)
            if self._gl_viewport:
                try:
                    from PySide6.QtGui import QPixmap
                    self._pixmaps[index] = QPixmap.fromImage(img)
                except Exception:
                    pass
            self._evict()
            if self.animations and time.monotonic() >= self._scroll_until:
                self._fade[index] = 0.0
                if not self._fade_timer.isActive():
                    self._fade_timer.start()
            self.viewport().update(self._page_rect_on_view(index))

    def notify_scrolling(self):
        """由外部滚动条变化时调用，短暂禁用淡入，避免滚动闪烁。"""
        self._scroll_until = time.monotonic() + 0.35

    def _tick_fade(self):
        done = []
        for k in list(self._fade.keys()):
            v = self._fade[k] + 0.2
            if v >= 1.0:
                done.append(k)
            else:
                self._fade[k] = v
        for k in done:
            del self._fade[k]
        # 只重绘正在淡入的页面区域，避免整屏重绘导致闪烁
        for k in list(self._fade.keys()) + done:
            if 0 <= k < len(self.doc.page_rects):
                self.viewport().update(self._page_rect_on_view(k))
        if not self._fade:
            self._fade_timer.stop()

    def _cache_limit(self):
        """按像素总量折算的缓存页数上限。

        清晰度倍率翻倍时每页像素数 ×4，固定 40 页的内存会从约 200MB 涨到
        800MB。这里按 (dpr × render_scale)² 反向收缩页数，让总像素预算
        基本不变；下限 8 页保证连续滚动不会频繁重渲染。
        """
        try:
            k = self.effective_scale() / max(self.zoom, 0.05)
        except Exception:
            k = 1.0
        k = max(1.0, k)
        return max(8, int(self.MAX_CACHE / (k * k)))

    def _evict(self):
        limit = self._cache_limit()
        if len(self.images) <= limit:
            return
        # 可见页及其邻近页绝不淘汰，避免滚动时反复重渲染造成闪烁
        keep = set()
        for v in self._visible_pages:
            for d in range(-8, 9):
                keep.add(v + d)
        for k in list(self.images.keys()):
            if len(self.images) <= limit:
                break
            if k not in keep:
                del self.images[k]
                self._pixmaps.pop(k, None)

    def invalidate(self):
        """清空所有页面缓存，强制重新渲染。

        同时清空在途派发记录并让页版本号脱钩：缓存已清空，
        任何在途结果都没有可信的版本号可对，一律按过期丢弃。
        """
        self.images.clear()
        self._pixmaps.clear()
        self._pending.clear()
        self._inflight.clear()
        self._page_ver.clear()
        self._fade.clear()
        self._notes.clear()
        self._text_cache.clear()
        self.viewport().update()

    # ---------- 绘制 ----------
    def paintEvent(self, event):
        """只在视口范围内绘制可见页面。

        QAbstractScrollArea 的视口尺寸恒等于窗口大小，
        不会为整个文档分配后备位图，因此滚动时只需重绘视口。
        """
        painter = QPainter(self.viewport())
        rect = event.rect()
        painter.fillRect(rect, self.page_bg)

        n = self.doc.page_count()
        if n == 0 or not self.page_offsets:
            return

        # rect 是视口坐标，换算成内容坐标后定位起始页
        off_y = self.verticalScrollBar().value()
        top = rect.top() + off_y
        bottom = rect.bottom() + off_y
        start = bisect.bisect_right(self.page_offsets, top) - 1
        if start < 0:
            start = 0

        visible = []
        last = start
        for i in range(start, n):
            pr = self._page_rect_on_view(i)
            if pr.top() > rect.bottom():
                break
            if pr.bottom() < rect.top():
                continue
            visible.append(i)
            last = i
            self._paint_page(painter, i, pr)
        self._visible_pages = visible

        # 预取视口下方紧邻的若干页，滚动时无需等待
        for j in range(last + 1, min(last + 5, n)):
            self._request_render(j)

        if self.current_stroke and self.current_page >= 0:
            self._paint_stroke(painter, self.current_page, self.current_stroke,
                               self.pen_color, self.pen_width,
                               self.pen_opacity)

    def _paint_page(self, painter, i, pr):
        # 页面投影，让白页从背景中浮起
        if self.page_shadow:
            painter.setPen(Qt.NoPen)
            for k in range(4, 0, -1):
                a = 10 - k * 2
                if a <= 0:
                    continue
                painter.setBrush(QColor(0, 0, 0, a))
                painter.drawRoundedRect(pr.adjusted(-k, -k + 1, k, k + 1), 3, 3)

        img = self.images.get(i)
        if img is not None:
            pm = self._pixmaps.get(i)
            op = self._fade.get(i, 1.0)
            # 图像像素与目标矩形不是 1:1 时（渲染倍率与屏幕像素比不匹配、
            # 或缩放动画的中间态），必须开平滑插值，否则 QPainter 默认用
            # 最近邻放大，文字边缘会出现明显锯齿阶梯。
            # 1:1 时保持默认的最快直接绘制路径，不影响滚动帧率。
            if img.width() != pr.width() or img.height() != pr.height():
                painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            if op < 1.0:
                # 淡入过程才需要改不透明度，平时走最快的直接绘制
                painter.save()
                painter.setOpacity(op)
                if pm is not None and not pm.isNull():
                    painter.drawPixmap(pr, pm)
                else:
                    painter.drawImage(pr, img)
                painter.restore()
            elif pm is not None and not pm.isNull():
                painter.drawPixmap(pr, pm)
            else:
                painter.drawImage(pr, img)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
        else:
            painter.fillRect(pr, Qt.white)
            self._request_render(i)
            painter.setPen(QColor(158, 161, 168))
            painter.drawText(pr, Qt.AlignCenter, "第 %d 页 加载中…" % (i + 1))
        strokes = self.doc.annotations.get(i)
        if strokes:
            for st in strokes:
                self._paint_stroke(painter, i, st["points"],
                                   QColor.fromRgbF(*st["color"]), st["width"],
                                   st.get("opacity", 1.0))
        # 文字选择高亮画在最上层
        self._paint_selection(painter, i, pr)
        self._paint_notes(painter, i, pr)
        # 拖框预览必须无条件绘制，不能受注释状态影响
        self._paint_drag_preview(painter, i)

    @staticmethod
    def _smooth_path(pts):
        """用 Catmull-Rom 样条把折线拟合为平滑曲线，消除快速绘制时的棱角。"""
        path = QPainterPath()
        n = len(pts)
        if n == 0:
            return path
        path.moveTo(pts[0][0], pts[0][1])
        if n == 1:
            return path
        if n == 2:
            path.lineTo(pts[1][0], pts[1][1])
            return path
        for i in range(n - 1):
            p0 = pts[i - 1] if i > 0 else pts[i]
            p1 = pts[i]
            p2 = pts[i + 1]
            p3 = pts[i + 2] if i + 2 < n else p2
            c1x = p1[0] + (p2[0] - p0[0]) / 6.0
            c1y = p1[1] + (p2[1] - p0[1]) / 6.0
            c2x = p2[0] - (p3[0] - p1[0]) / 6.0
            c2y = p2[1] - (p3[1] - p1[1]) / 6.0
            path.cubicTo(c1x, c1y, c2x, c2y, p2[0], p2[1])
        return path

    def _paint_stroke(self, painter, index, points, color, width, opacity=1.0):
        if not points:
            return
        pr = self._page_rect_on_view(index)
        z = self.zoom
        pts = [(pr.x() + p[0] * z, pr.y() + p[1] * z) for p in points]
        # 用 painter 的整体不透明度，而非颜色的 alpha 通道，
        # 这样笔迹颜色保持纯净，只是整体通透，不会发灰发虚。
        painter.save()
        painter.setOpacity(max(0.0, min(1.0, float(opacity))))
        pen = QPen(color)
        pen.setWidthF(max(1.0, width * z))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        if len(pts) == 1:
            painter.drawPoint(pts[0][0], pts[0][1])
        else:
            painter.drawPath(self._smooth_path(pts))
        painter.restore()

    # ---------- FreeText 注释辅助 ----------
    HANDLE_SIZE = 7      # 手柄边长（屏幕像素）
    NOTE_HANDLES = [     # 8 个手柄的相对位置：(fx, fy)
        (0.0, 0.0), (0.5, 0.0), (1.0, 0.0),
        (0.0, 0.5),             (1.0, 0.5),
        (0.0, 1.0), (0.5, 1.0), (1.0, 1.0),
    ]

    def _get_notes(self, page):
        if page not in self._notes:
            notes = self.doc.text_notes(page)
            # 补上所属页码，供选中/移动/删除时定位；
            # fontsize 由 doc-core 的 text_notes 提供，缺失时回落到默认字号，
            # 这样 _paint_notes 与工具栏读数都不会因字段缺失而不稳。
            for n in notes:
                n["page"] = page
                if "fontsize" not in n:
                    n["fontsize"] = float(self.note_font_size)
            self._notes[page] = notes
        return self._notes[page]

    def invalidate_notes(self, page):
        self._notes.pop(page, None)

    def _note_at(self, page, page_pt):
        """返回包含该点的注释（从后往前，后加的在上层）。"""
        px, py = page_pt
        for note in reversed(self._get_notes(page)):
            x0, y0, x1, y1 = note["rect"]
            if x0 <= px <= x1 and y0 <= py <= y1:
                return note
        return None

    def _note_handle_at(self, rect, page_pt):
        """判断点是否落在某个缩放手柄上，返回手柄索引或 None。"""
        x0, y0, x1, y1 = rect
        tol = (self.HANDLE_SIZE / max(self.zoom, 0.01)) / 2.0
        px, py = page_pt
        for i, (fx, fy) in enumerate(self.NOTE_HANDLES):
            hx = x0 + (x1 - x0) * fx
            hy = y0 + (y1 - y0) * fy
            if abs(px - hx) <= tol and abs(py - hy) <= tol:
                return i
        return None

    def _note_rect_on_view(self, page, rect):
        pr = self._page_rect_on_view(page)
        z = self.zoom
        x0, y0, x1, y1 = rect
        return QRectF(pr.x() + x0 * z, pr.y() + y0 * z,
                      (x1 - x0) * z, (y1 - y0) * z)

    def _paint_notes(self, painter, page, pr):
        notes = self._get_notes(page)
        if not notes:
            return
        # 绘制注释文字本身（FreeText 已由 PDF 渲染进页面图像，
        # 这里只画选中框与手柄，避免重复绘制）
        sel = self._sel_note
        if sel is None or sel.get("page") != page:
            return
        live_rect = sel["rect"]
        if self._note_move and self._note_move.get("new_rect"):
            live_rect = self._note_move["new_rect"]
        elif self._note_resize and self._note_resize.get("new_rect"):
            live_rect = self._note_resize["new_rect"]
        r = self._note_rect_on_view(page, live_rect)
        painter.save()
        pen = QPen(QColor(74, 108, 247))
        pen.setWidthF(1.5)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(r)
        # 手柄
        painter.setPen(QPen(QColor(74, 108, 247)))
        painter.setBrush(QColor(255, 255, 255))
        hs = self.HANDLE_SIZE
        for fx, fy in self.NOTE_HANDLES:
            hx = r.x() + r.width() * fx
            hy = r.y() + r.height() * fy
            painter.drawRect(QRectF(hx - hs / 2, hy - hs / 2, hs, hs))
        painter.restore()

    def _paint_drag_preview(self, painter, page):
        """绘制拖框过程中的实时预览（OCR 选框、添加文本框）。

        必须独立于 _paint_notes：后者在"页面无注释"或"未选中注释"时
        会提前 return，选框预览就永远画不出来——这正是选框不可见的原因。
        """
        # OCR 选框预览（绿色）
        if self._ocr_dragging and self._ocr_drag is not None:
            p, start, end = self._ocr_drag
            if p == page:
                x0, y0 = min(start[0], end[0]), min(start[1], end[1])
                x1, y1 = max(start[0], end[0]), max(start[1], end[1])
                painter.save()
                painter.setPen(QPen(QColor(46, 160, 67), 1.5, Qt.DashLine))
                painter.setBrush(QColor(46, 160, 67, 40))
                painter.drawRect(self._note_rect_on_view(page, (x0, y0, x1, y1)))
                painter.restore()
        # 添加文本拖框预览（蓝色）
        if self._note_dragging and self._note_drag is not None:
            p, start, end = self._note_drag
            if p == page:
                x0, y0 = min(start[0], end[0]), min(start[1], end[1])
                x1, y1 = max(start[0], end[0]), max(start[1], end[1])
                painter.save()
                painter.setPen(QPen(QColor(74, 108, 247), 1.2, Qt.DashLine))
                painter.setBrush(QColor(74, 108, 247, 35))
                painter.drawRect(self._note_rect_on_view(page, (x0, y0, x1, y1)))
                painter.restore()

    def _rerender_now(self, page):
        """用主文档同步重渲染某页，立即反映内存中的注释改动。

        不能用 _request_render：那会派给工作线程，而工作线程持有的是
        独立的 MuPDF 文档实例，看不到主文档里刚加的注释，
        渲染结果与改动前完全一样，表现为"文字添加了但看不见"。
        """
        self.images.pop(page, None)
        self._pixmaps.pop(page, None)
        img = self.doc.render_sync(page, self.effective_scale())
        if img is not None and not img.isNull():
            self.images[page] = img
            self.images.move_to_end(page)
            if self._gl_viewport:
                try:
                    from PySide6.QtGui import QPixmap
                    self._pixmaps[page] = QPixmap.fromImage(img)
                except Exception:
                    pass
            # 同步渲染成功 -> 该页版本号 +1，作废所有在途的异步结果
            self._page_ver[page] = self._page_ver.get(page, 0) + 1
        if 0 <= page < len(self.doc.page_rects):
            self.viewport().update(self._page_rect_on_view(page))

    def _doc_supports_fontsize(self):
        """doc.add_text_note / update_text_note 是否已支持 fontsize 参数。

        pdf_document.py 由队友并行改造，这里探测一次函数签名：
        接口尚未带 fontsize 时退化为不传字号，避免 TypeError 让交互整体失效；
        doc-core 完成后自然走带字号的路径。
        """
        if self._fontsize_api is None:
            ok = True
            for name in ("update_text_note", "add_text_note"):
                try:
                    params = inspect.signature(
                        getattr(self.doc, name)).parameters
                except Exception:
                    continue
                if "fontsize" not in params:
                    ok = False
                    break
            # 只在确认支持时缓存；未支持时留 None，下次再探测，
            # 这样 doc-core 热更新/延迟落地后无需重启就能自动用上新接口。
            if ok:
                self._fontsize_api = True
            else:
                return False
        return self._fontsize_api

    def _update_note(self, page, annot, rect, text, fontsize=None):
        """调用 doc.update_text_note，统一异常处理与字号兼容。

        字号是 doc-core 新增的能力：接口尚未带 fontsize 参数时，
        **不能**把 fontsize 静默丢掉再按「只改矩形」调用（那样 rect=None
        会被旧实现当成非法矩形直接失败），而是明确返回 False，
        让上层（set_selected_note_fontsize）知道本次字号修改未生效。
        """
        try:
            if fontsize is None:
                return bool(self.doc.update_text_note(page, annot, rect, text))
            if not self._doc_supports_fontsize():
                return False
            return bool(self.doc.update_text_note(
                page, annot, rect, text, fontsize=fontsize))
        except Exception:
            return False

    @staticmethod
    def _note_sel_key(note):
        """选中状态的稳定标识。

        不能用对象 identity：_notes 缓存被清掉后，同一条注释会得到
        新的 dict，点击两次就会误发两次 note_selection_changed。
        """
        if note is None:
            return None
        rect = note.get("rect") or (0.0, 0.0, 0.0, 0.0)
        return (note.get("page"), tuple(round(float(v), 2) for v in rect),
                note.get("text"))

    def _set_sel_note(self, note):
        """统一设置 _sel_note；选中状态真正变化时才发 note_selection_changed。"""
        if self._note_sel_key(self._sel_note) == self._note_sel_key(note):
            self._sel_note = note
            return
        self._sel_note = note
        self.note_selection_changed.emit()

    def has_note_selection(self):
        """是否有选中的文本注释。"""
        return self._sel_note is not None

    def _sync_selected_note(self, page, text=None):
        """注释被重建（annot 失效）后，让 _sel_note 指向当前有效对象。

        不改选中语义，因此不发 note_selection_changed。
        同页可能有内容相同的多条注释：优先选矩形最接近旧 rect 的那条。
        """
        sel = self._sel_note
        if sel is None or sel.get("page") != page:
            return
        if text is not None and sel.get("text") != text:
            return
        old_rect = sel.get("rect")
        try:
            notes = self._get_notes(page)
        except Exception:
            return
        best = None
        best_d = None
        for n in notes:
            if text is not None and n.get("text") != text:
                continue
            if old_rect is None:
                best = n
                break
            r = n["rect"]
            d = sum(abs(float(r[i]) - float(old_rect[i])) for i in range(4))
            if best_d is None or d < best_d:
                best_d = d
                best = n
        if best is not None:
            self._sel_note = best

    def _apply_note_rect(self, page, rect, fontsize=None):
        """把选中注释移到新矩形（可选同时改字号），走主文档同步重渲染。

        移动与缩放在松手后都必须走这里，不要另写一套 update 路径。
        """
        note = self._sel_note
        if note is None:
            return False
        annot = note.get("annot")
        if annot is None:
            return False
        ok = self._update_note(page, annot, tuple(rect), None,
                               fontsize=fontsize)
        if ok:
            note["rect"] = tuple(rect)
            if fontsize is not None:
                note["fontsize"] = float(fontsize)
            self._notes.pop(page, None)
            self._rerender_now(page)
            self._sync_selected_note(page, note.get("text"))
        return ok

    def commit_note(self, page, rect, text, fontsize=None):
        """创建一条 FreeText 注释，并压入撤销栈；fontsize 透传给 doc-core。"""
        try:
            if fontsize is not None and self._doc_supports_fontsize():
                ok = bool(self.doc.add_text_note(
                    page, rect, text, fontsize=fontsize))
            else:
                ok = bool(self.doc.add_text_note(page, rect, text))
        except Exception:
            ok = False
        if ok:
            self._notes.pop(page, None)
            self._rerender_now(page)
            op = {"type": "add_note", "page": page,
                  "rect": tuple(rect), "text": text}
            if fontsize is not None:
                op["fontsize"] = float(fontsize)
            self._push(op)
        return ok

    def selected_note(self):
        return self._sel_note

    # 契约 4.1 要求保留 get_selected_note()，两个名字都指向同一状态
    def get_selected_note(self):
        return self._sel_note

    def clear_note_selection(self):
        note = self._sel_note
        if note is None:
            return
        page = note.get("page", -1)
        self._set_sel_note(None)
        if 0 <= page < len(self.doc.page_rects):
            self.viewport().update(self._page_rect_on_view(page))

    def _finish_note_geometry(self, st, op_type):
        """拖动移动/缩放松手：应用新矩形并压入撤销栈（拖动中不压栈）。"""
        new_rect = st.get("new_rect")
        page = st.get("page")
        note = self._sel_note
        if new_rect is None or note is None:
            return
        old_rect = tuple(st["orig_rect"])
        if all(abs(float(new_rect[i]) - old_rect[i]) < 0.5 for i in range(4)):
            # 拖回原位：视为未改动，不压栈
            self.viewport().update(self._page_rect_on_view(page))
            return
        if not self._apply_note_rect(page, new_rect):
            return
        note = self._sel_note
        rect_applied = tuple(note.get("rect", new_rect)) if note else \
            tuple(new_rect)
        text_applied = note.get("text", "") if note else st.get("text", "")
        self._push({"type": op_type, "page": page,
                    "rect_old": old_rect,
                    "rect_new": rect_applied,
                    "text": text_applied})

    def set_selected_note_fontsize(self, fs):
        """修改选中注释的字号（缩放框 ≠ 缩放文字，字号只能独立改）。"""
        note = self._sel_note
        if note is None or note.get("annot") is None:
            return False
        try:
            fs_new = float(fs)
        except (TypeError, ValueError):
            return False
        page = note["page"]
        fs_old = float(note.get("fontsize") or self.note_font_size)
        ok = self._update_note(page, note["annot"], None, None,
                               fontsize=fs_new)
        if not ok:
            return False
        note["fontsize"] = fs_new
        self._notes.pop(page, None)
        self._rerender_now(page)
        self._push({"type": "font_note", "page": page,
                    "rect": tuple(note.get("rect", (0, 0, 0, 0))),
                    "text": note.get("text", ""),
                    "fs_old": fs_old, "fs_new": fs_new})
        self._sync_selected_note(page, note.get("text"))
        return True

    def delete_selected_note(self):
        note = self._sel_note
        if note is None:
            return False
        page = note["page"]
        rect = tuple(note["rect"])
        text = note.get("text", "")
        fs = note.get("fontsize")
        annot = note.get("annot")
        if annot is None:
            return False
        try:
            ok = bool(self.doc.delete_text_note(page, annot))
        except Exception:
            ok = False
        if ok:
            self._set_sel_note(None)
            self._notes.pop(page, None)
            self._rerender_now(page)
            op = {"type": "del_note", "page": page,
                  "rect": rect, "text": text}
            if fs is not None:
                op["fontsize"] = float(fs)
            self._push(op)
        return ok

    # ---------- 文本选择辅助 ----------
    def _get_text_chars(self, page):
        """取某页的字符数据，按页缓存。"""
        if page in self._text_cache:
            return self._text_cache[page]
        chars = self.doc.page_text_data(page)
        # 缓存上限，避免大文档占用过多
        if len(self._text_cache) > 24:
            self._text_cache.pop(next(iter(self._text_cache)))
        self._text_cache[page] = chars
        return chars

    def _char_index_at(self, page, page_pt):
        """返回距离页面坐标点最近的字符索引。"""
        chars = self._get_text_chars(page)
        if not chars:
            return 0
        px, py = page_pt
        best = 0
        best_d = None
        for i, ch in enumerate(chars):
            x0, y0, x1, y1 = ch["bbox"]
            # 点在 bbox 内直接命中
            if x0 <= px <= x1 and y0 <= py <= y1:
                return i
            cx = (x0 + x1) / 2.0
            cy = (y0 + y1) / 2.0
            d = (px - cx) ** 2 + (py - cy) ** 2
            if best_d is None or d < best_d:
                best_d = d
                best = i
        return best

    def _char_hit(self, page, page_pt, pad=0.0):
        """点是否落在某个字符上。返回字符索引或 None。

        用于浏览模式下判断"该不该进入文本选择"。
        pad 为容差（页面 pt）：用户不必精确点中字框也能开始选择，
        否则从文字左边缘或行间稍偏一点就退化成了平移页面。
        """
        chars = self._get_text_chars(page)
        if not chars:
            return None
        px, py = page_pt
        for i, ch in enumerate(chars):
            x0, y0, x1, y1 = ch["bbox"]
            if (x0 - pad) <= px <= (x1 + pad) and (y0 - pad) <= py <= (y1 + pad):
                return i
        return None

    def _line_range_at(self, page, char_index):
        """返回该字符所在行的首尾索引，用于双击选词/三击选行。"""
        chars = self._get_text_chars(page)
        if not chars or char_index < 0 or char_index >= len(chars):
            return (0, 0)
        line = chars[char_index]["line"]
        a = char_index
        b = char_index
        while a > 0 and chars[a - 1]["line"] == line:
            a -= 1
        while b < len(chars) - 1 and chars[b + 1]["line"] == line:
            b += 1
        return (a, b)

    def selected_text(self):
        """返回当前选中的文字。"""
        if self._sel_range is None or self._sel_page < 0:
            return ""
        chars = self._get_text_chars(self._sel_page)
        if not chars:
            return ""
        a, b = self._sel_range
        a = max(0, a)
        b = min(len(chars) - 1, b)
        parts = []
        prev_line = None
        for i in range(a, b + 1):
            ch = chars[i]
            if prev_line is not None and ch["line"] != prev_line:
                parts.append("\n")
            parts.append(ch["c"])
            prev_line = ch["line"]
        return "".join(parts)

    def clear_selection(self):
        if self._sel_range is None:
            return
        page = self._sel_page
        self._sel_range = None
        self._sel_page = -1
        if 0 <= page < len(self.doc.page_rects):
            self.viewport().update(self._page_rect_on_view(page))

    def _paint_selection(self, painter, page, pr):
        if self._sel_range is None or page != self._sel_page:
            return
        chars = self._get_text_chars(page)
        if not chars:
            return
        a, b = self._sel_range
        a = max(0, a)
        b = min(len(chars) - 1, b)
        z = self.zoom
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(74, 108, 247, 70))
        for i in range(a, b + 1):
            x0, y0, x1, y1 = chars[i]["bbox"]
            r = QRectF(pr.x() + x0 * z, pr.y() + y0 * z,
                       (x1 - x0) * z, (y1 - y0) * z)
            painter.drawRect(r)
        painter.restore()

    def select_all_text(self):
        """选中当前页全部文字。"""
        page = self.current_center_page()
        chars = self._get_text_chars(page)
        if not chars:
            self.text_unavailable.emit(page)
            return
        self._sel_page = page
        self._sel_anchor_idx = 0
        self._sel_range = (0, len(chars) - 1)
        self.viewport().update(self._page_rect_on_view(page))

    # ---------- 命中 ----------
    def _hit(self, pos, same_page=False):
        n = self.doc.page_count()
        if n == 0 or not self.page_offsets:
            return None
        # pos 是视口坐标，加上滚动偏移才是内容坐标
        y = pos.y() + self.verticalScrollBar().value()
        start = bisect.bisect_right(self.page_offsets, y) - 1
        if start < 0:
            start = 0
        for i in range(start, min(start + 3, n)):
            pr = self._page_rect_on_view(i)
            if pr.contains(pos):
                if same_page and i != self.current_page:
                    return None
                x = (pos.x() - pr.x()) / self.zoom
                yy = (pos.y() - pr.y()) / self.zoom
                return i, (x, yy)
        return None

    def _stroke_hit(self, page_index, page_pt, screen_threshold):
        strokes = self.doc.annotations.get(page_index, [])
        thr = screen_threshold / self.zoom
        for s in strokes:
            pts = s["points"]
            for k in range(len(pts) - 1):
                if _pt_seg_dist(page_pt, pts[k], pts[k + 1]) < thr + s["width"] / 2.0:
                    return s
        return None

    # ---------- 事件分发 ----------
    def eventFilter(self, obj, event):
        """把视口上的鼠标/滚轮/键盘事件转交给本类处理。

        QAbstractScrollArea 的滚动条与视口是独立子控件，
        鼠标事件默认发给视口，这里显式转发给对应处理方法。
        键盘事件同样优先发给视口：视口持有焦点时 Delete/Backspace
        到不了 PageView.keyPressEvent，必须在这里转发。
        """
        if obj is self.viewport():
            et = event.type()
            # QOpenGLWidget 视口需要自己处理绘制；
            # 普通 QWidget 视口交由 QAbstractScrollArea 默认流程。
            if et == QEvent.Paint and self._gl_viewport:
                self.paintEvent(event)
                return True
            if et == QEvent.KeyPress:
                self.keyPressEvent(event)
                return True
            if et == QEvent.MouseButtonPress:
                self.mousePressEvent(event)
                return True
            if et == QEvent.MouseMove:
                self.mouseMoveEvent(event)
                return True
            if et == QEvent.MouseButtonRelease:
                self.mouseReleaseEvent(event)
                return True
            if et == QEvent.MouseButtonDblClick:
                self.mouseDoubleClickEvent(event)
                return True
            if et == QEvent.ContextMenu:
                # QAbstractScrollArea 的视口单独接收右键事件，
                # 这里转发给 contextMenuEvent（pos() 已是视口坐标）
                self.contextMenuEvent(event)
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        """Delete/Backspace 删除选中的文本注释。

        QAbstractScrollArea 的视口持有焦点时按键先到视口，
        eventFilter 已把 QEvent.KeyPress 转发到这里；未处理时交还基类。

        注意：同一次按键会走到这里**两次**——eventFilter 显式转发一次，
        QAbstractScrollArea 自身还会把视口的按键再转发一次。
        目前无害：Delete/Esc 第二次进来时状态已清空会自然早退，
        方向键滚动实测也只有一次（48px = 1×singleStep）。
        曾尝试按事件对象去重，但 PySide6 每次访问都会新建 QEvent 包装、
        且 C++ 指针会在两次按键之间复用，无法可靠识别"同一次按键"，
        因此不做去重（强行去重有漏掉真实按键的风险）。
        将来若新增非幂等的按键处理，需先解决这一点。
        """
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if self._sel_note is not None:
                if self.delete_selected_note():
                    event.accept()
                    return
        # Esc：蓝框是文字选择高亮、_sel_note 是注释选中，
        # 两者任一存在时按下都清掉，然后 accept 不再往下传
        if event.key() == Qt.Key_Escape:
            if self._sel_range is not None or self._sel_note is not None:
                self.clear_selection()
                self.clear_note_selection()
                event.accept()
                return
        super().keyPressEvent(event)

    def _note_menu_actions(self, page, note):
        """构造注释右键菜单：删除文本 / 编辑文本 / 复制文字。"""
        menu = QMenu(self)
        acts = {
            "delete": menu.addAction("删除文本"),
            "edit": menu.addAction("编辑文本"),
            "copy": menu.addAction("复制文字"),
        }
        return menu, acts

    def _activate_note_menu(self, page, note, kind):
        """执行右键菜单动作。"""
        if kind == "delete":
            self.delete_selected_note()
        elif kind == "edit":
            self._set_sel_note(note)
            self.note_edit_requested.emit(page, note)
        elif kind == "copy":
            text = note.get("text", "")
            if text:
                QApplication.clipboard().setText(text)

    def _show_note_menu(self, page, note, global_pos):
        menu, acts = self._note_menu_actions(page, note)
        try:
            chosen = menu.exec(global_pos)
        except Exception:
            return
        for kind, act in acts.items():
            if chosen == act:
                self._activate_note_menu(page, note, kind)
                break

    def contextMenuEvent(self, event):
        """右键菜单：注释上弹「删除文本 / 编辑文本 / 复制文字」。

        QAbstractScrollArea 把视口上的右键事件经 viewportEvent 转成
        PageView 的 contextMenuEvent，event.pos() 为视口坐标，
        直接走 _hit 命中注释即可；非注释处不弹菜单。
        """
        if self.doc is None:
            super().contextMenuEvent(event)
            return
        hit = self._hit(event.pos())
        if hit is None:
            # 点到页面外空白：蓝框（文字选择高亮）应随之消失
            self.clear_selection()
            super().contextMenuEvent(event)
            return
        page, pt = hit
        note = self._note_at(page, pt)
        if note is None:
            # 点在没有注释的地方：同样清掉文字选择蓝框
            self.clear_selection()
            super().contextMenuEvent(event)
            return
        self._set_sel_note(note)
        self.viewport().update(self._page_rect_on_view(page))
        event.accept()
        self._show_note_menu(page, note, event.globalPos())

    def mouseDoubleClickEvent(self, event):
        if self.doc is None or self.tool != "note":
            super().mouseDoubleClickEvent(event)
            return
        hit = self._hit(event.position().toPoint())
        if hit is None:
            return
        page, pt = hit
        note = self._note_at(page, pt)
        if note is not None:
            self._set_sel_note(note)
            self.viewport().update(self._page_rect_on_view(page))
            self.note_edit_requested.emit(page, note)

    def mousePressEvent(self, event):
        if self.doc is None:
            super().mousePressEvent(event)
            return
        # 点进视口即接管焦点，Delete/Backspace 才能到 keyPressEvent
        self.viewport().setFocus()
        # 浏览模式：文字上拖动 = 选择文字；空白处拖动 = 平移页面
        if self.tool is None and event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            hit = self._hit(pos)
            if hit is not None:
                page, pt = hit
                # 8 屏幕像素的容差换算成页面单位，避免必须精确点中字框
                idx = self._char_hit(page, pt, pad=8.0 / max(self.zoom, 0.01))
                if idx is not None:
                    # 先清掉旧的文字选择蓝框（可能在第 1 页），
                    # 否则换页选字后旧页高亮无人重绘，会一直残留
                    self.clear_selection()
                    self._sel_page = page
                    self._sel_anchor_idx = idx
                    self._sel_range = (idx, idx)
                    self._selecting = True
                    self.setCursor(Qt.IBeamCursor)
                    self.viewport().update(self._page_rect_on_view(page))
                    event.accept()
                    return
            # 点空白处退出注释选中；蓝框是文字选择高亮
            # （_paint_selection 画的），也要一并清掉
            self.clear_note_selection()
            self.clear_selection()
            self._selecting = False
            self._panning = True
            self._pan_origin = event.globalPosition().toPoint()
            self._pan_start = (self.horizontalScrollBar().value(),
                               self.verticalScrollBar().value())
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        # 工具模式下不会走上面的浏览分支，这里统一清掉文字选择蓝框；
        # text 工具随后会自己用 _char_index_at 建立新的选择
        self.clear_selection()
        if self.tool == "eraser":
            self._erasing = {}
            self._erase_at(event.position().toPoint())
        elif self.tool == "pen":
            hit = self._hit(event.position().toPoint())
            if hit is None:
                return
            self.current_page, pt = hit
            self.current_stroke = [pt]
            self.viewport().update()
        elif self.tool == "text":
            hit = self._hit(event.position().toPoint())
            if hit is None:
                return
            page, pt = hit
            chars = self._get_text_chars(page)
            if not chars:
                self.text_unavailable.emit(page)
                return
            idx = self._char_index_at(page, pt)
            self._sel_page = page
            self._sel_anchor_idx = idx
            self._sel_range = (idx, idx)
            self._selecting = True
            self.viewport().update(self._page_rect_on_view(page))
        elif self.tool == "note":
            # 先判断是否点中已有注释
            hit = self._hit(event.position().toPoint())
            if hit is None:
                return
            page, pt = hit
            note = self._note_at(page, pt)
            if note is not None:
                self._set_sel_note(note)
                self.viewport().update(self._page_rect_on_view(page))
                # 先看是否点中缩放手柄
                handle = self._note_handle_at(note["rect"], pt)
                if handle is not None:
                    self._note_resize = {
                        "page": page,
                        "handle": handle,
                        "orig_rect": note["rect"],
                    }
                    return
                self._note_move = {
                    "page": page,
                    "start_pt": pt,
                    "orig_rect": note["rect"],
                }
                self.setCursor(Qt.SizeAllCursor)
                return
            # 未点中：开始拖框或单击创建
            self.clear_note_selection()
            self._note_dragging = True
            self._note_drag = (page, pt, pt)
            self.viewport().update(self._page_rect_on_view(page))
        elif self.tool == "ocr":
            hit = self._hit(event.position().toPoint())
            if hit is None:
                return
            page, pt = hit
            self._ocr_dragging = True
            self._ocr_drag = (page, pt, pt)
            self.viewport().update(self._page_rect_on_view(page))

    def mouseMoveEvent(self, event):
        # 浏览模式：根据鼠标下是否有文字，动态切换 I 形/抓手光标
        if (self.tool is None and not self._selecting and not self._panning
                and event.buttons() == Qt.NoButton):
            pos = event.position().toPoint()
            hit = self._hit(pos)
            on_text = False
            if hit is not None:
                on_text = self._char_hit(hit[0], hit[1]) is not None
            want = Qt.IBeamCursor if on_text else Qt.OpenHandCursor
            if self.cursor().shape() != want:
                self.setCursor(want)
        if self._panning and self._pan_origin is not None:
            d = event.globalPosition().toPoint() - self._pan_origin
            self.horizontalScrollBar().setValue(self._pan_start[0] - d.x())
            self.verticalScrollBar().setValue(self._pan_start[1] - d.y())
            event.accept()
            return
        if self._selecting:
            hit = self._hit(event.position().toPoint())
            if hit is not None:
                page, pt = hit
                if page == self._sel_page:
                    idx = self._char_index_at(page, pt)
                    a = self._sel_anchor_idx
                    self._sel_range = (min(a, idx), max(a, idx))
                    self.viewport().update(self._page_rect_on_view(page))
            return
        if self._note_dragging and self._note_drag is not None:
            hit = self._hit(event.position().toPoint())
            if hit is not None:
                page, pt = hit
                # 与 _ocr_drag 同构：(页码, 起点, 当前点)。
                # 早先 p0, _, _ 配合 _, sx, sy 的写法会把起点拆成
                # 两个分量再嵌套，松手时对元组做减法抛异常。
                p0, start, _cur = self._note_drag
                if page == p0:
                    self._note_drag = (page, start, pt)
                    self.viewport().update(self._page_rect_on_view(page))
            return
        if self._ocr_dragging and self._ocr_drag is not None:
            hit = self._hit(event.position().toPoint())
            if hit is not None:
                page, pt = hit
                # _ocr_drag 的结构是 (页码, 起点, 当前点)，
                # 起点是一个 (x, y) 二元组，必须整体取出。
                # 早先写成 p0, sx, sy = ... 会把起点拆成两个分量，
                # 再重新组合成 ((x, y), (x, y)) 的嵌套元组，
                # 松手时对元组做减法抛异常，导致 OCR 信号发不出去。
                p0, start, _cur = self._ocr_drag
                if page == p0:
                    self._ocr_drag = (page, start, pt)
                    self.viewport().update(self._page_rect_on_view(page))
            return
        if self._note_move is not None:
            hit = self._hit(event.position().toPoint())
            if hit is not None:
                page, pt = hit
                st = self._note_move
                if page == st["page"]:
                    dx = pt[0] - st["start_pt"][0]
                    dy = pt[1] - st["start_pt"][1]
                    x0, y0, x1, y1 = st["orig_rect"]
                    st["new_rect"] = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
                    self.viewport().update(self._page_rect_on_view(page))
            return
        if self._note_resize is not None:
            hit = self._hit(event.position().toPoint())
            if hit is not None:
                page, pt = hit
                st = self._note_resize
                if page == st["page"]:
                    x0, y0, x1, y1 = st["orig_rect"]
                    if st["handle"] in (0, 3, 5):   # 左/左上/左下
                        x0 = pt[0]
                    if st["handle"] in (2, 4, 7):   # 右/右上/右下
                        x1 = pt[0]
                    if st["handle"] in (0, 1, 2):   # 上
                        y0 = pt[1]
                    if st["handle"] in (5, 6, 7):   # 下
                        y1 = pt[1]
                    if x1 - x0 < 20:
                        x1 = x0 + 20
                    if y1 - y0 < 12:
                        y1 = y0 + 12
                    st["new_rect"] = (x0, y0, x1, y1)
                    self.viewport().update(self._page_rect_on_view(page))
            return
        if self.tool == "eraser" and self._erasing is not None:
            self._erase_at(event.position().toPoint())
            return
        if self.current_stroke is None:
            super().mouseMoveEvent(event)
            return
        hit = self._hit(event.position().toPoint(), same_page=True)
        if hit is None:
            return
        _, pt = hit
        # 过滤过近的点，减少冗余同时保留曲线拟合所需密度
        if self.current_stroke:
            lp = self.current_stroke[-1]
            d = ((pt[0] - lp[0]) ** 2 + (pt[1] - lp[1]) ** 2) ** 0.5
            if d * self.zoom < self.pen_min_dist:
                return
        self.current_stroke.append(pt)
        self.viewport().update(self._page_rect_on_view(self.current_page))

    def wheelEvent(self, event):
        self.notify_scrolling()
        super().wheelEvent(event)

    def mouseReleaseEvent(self, event):
        if self._panning:
            self._panning = False
            self._pan_origin = None
            self.setCursor(Qt.OpenHandCursor if self.tool is None
                           else Qt.CrossCursor)
            event.accept()
            return
        if self._selecting:
            self._selecting = False
            event.accept()
            return
        if self._ocr_dragging:
            self._ocr_dragging = False
            page, start, end = self._ocr_drag
            self._ocr_drag = None
            x0, y0 = min(start[0], end[0]), min(start[1], end[1])
            x1, y1 = max(start[0], end[0]), max(start[1], end[1])
            if x1 - x0 < 5 or y1 - y0 < 5:
                self.viewport().update(self._page_rect_on_view(page))
                return
            self.ocr_region_requested.emit(page, (x0, y0, x1, y1))
            self.viewport().update(self._page_rect_on_view(page))
            return
        if self._note_dragging:
            self._note_dragging = False
            page, start, end = self._note_drag
            self._note_drag = None
            x0, y0 = min(start[0], end[0]), min(start[1], end[1])
            x1, y1 = max(start[0], end[0]), max(start[1], end[1])
            # 单击（几乎无拖动）时给一个默认尺寸
            if x1 - x0 < 10 and y1 - y0 < 10:
                x1 = x0 + 200
                y1 = y0 + 40
            rect = (x0, y0, x1, y1)
            self.note_create_requested.emit(page, rect)
            return
        if self._note_move is not None:
            st = self._note_move
            self._note_move = None
            self.setCursor(Qt.CrossCursor)
            self._finish_note_geometry(st, "move_note")
            return
        if self._note_resize is not None:
            st = self._note_resize
            self._note_resize = None
            self._finish_note_geometry(st, "resize_note")
            return
        if self.tool == "eraser" and self._erasing is not None:
            if self._erasing:
                for page_index, strokes in self._erasing.items():
                    self._push({"type": "erase", "page": page_index,
                                "strokes": strokes})
            self._erasing = None
            return
        if self.current_stroke is None:
            super().mouseReleaseEvent(event)
            return
        if len(self.current_stroke) >= 2:
            stroke = {
                "points": list(self.current_stroke),
                "color": (self.pen_color.redF(), self.pen_color.greenF(),
                          self.pen_color.blueF()),
                "width": float(self.pen_width),
                "opacity": float(self.pen_opacity),
            }
            self.doc.annotations.setdefault(self.current_page, []).append(stroke)
            self._push({"type": "add", "page": self.current_page,
                        "stroke": stroke})
        self.current_stroke = None
        self.current_page = -1
        self.viewport().update()

    def _erase_at(self, pos):
        hit = self._hit(pos)
        if hit is None:
            return
        page_index, page_pt = hit
        s = self._stroke_hit(page_index, page_pt, self.eraser_radius)
        if s is None:
            return
        lst = self.doc.annotations.get(page_index, [])
        if s in lst:
            lst.remove(s)
            self._erasing.setdefault(page_index, []).append(s)
            self.viewport().update(self._page_rect_on_view(page_index))

    # ---------- 撤销 / 重做 ----------
    def _push(self, op):
        self.undo_stack.append(op)
        self.redo_stack.clear()
        self.annotations_changed.emit()

    def can_undo(self):
        return bool(self.undo_stack)

    def can_redo(self):
        return bool(self.redo_stack)

    def undo(self):
        if not self.undo_stack:
            return
        op = self.undo_stack.pop()
        self._apply_inverse(op)
        self.redo_stack.append(op)
        self.viewport().update()
        self.annotations_changed.emit()

    def redo(self):
        if not self.redo_stack:
            return
        op = self.redo_stack.pop()
        self._apply(op)
        self.undo_stack.append(op)
        self.viewport().update()
        self.annotations_changed.emit()

    def _find_note(self, page, rect, text, rect2=None):
        """按文字内容 + 矩形（带容差）查找注释。

        不能要求矩形完全相等：PyMuPDF 在创建 FreeText 时可能对
        rect 做微小调整，精确比较会导致撤销时删不掉、重做时叠加。
        移动/缩放后 rect 已变，因此可再传一个备选矩形（rect_old 或
        rect_new），任一命中即返回——否则移动类撤销永远匹配不到。
        """
        cands = [rect]
        if rect2 is not None:
            cands.append(rect2)
        for n in self._get_notes(page):
            if n.get("text") != text:
                continue
            r = n["rect"]
            for c in cands:
                if c is None:
                    continue
                if all(abs(r[i] - c[i]) < 1.5 for i in range(4)):
                    return n
        return None

    def _apply_note_geometry(self, page, rect, text, fs=None, rect2=None):
        """撤销/重做时把注释移到指定矩形（可带字号），找不到/失败返回 False。

        查找时同时用 rect 与备选 rect2：移动/缩放会改 rect，
        旧栈里的 rect_old 与新 rect 只要任一命中就能定位。
        """
        if rect is None:
            return False
        n = self._find_note(page, rect, text, rect2=rect2)
        if n is None:
            self._notes.pop(page, None)
            n = self._find_note(page, rect, text, rect2=rect2)
        if n is None:
            return False
        ok = self._update_note(page, n["annot"], tuple(rect), None,
                               fontsize=fs)
        self._notes.pop(page, None)
        self._rerender_now(page)
        self._sync_selected_note(page, text)
        return ok

    def _apply(self, op):
        page = op["page"]
        t = op["type"]
        if t == "add":
            self.doc.annotations.setdefault(page, []).append(op["stroke"])
        elif t == "erase":
            lst = self.doc.annotations.get(page, [])
            for s in op["strokes"]:
                if s in lst:
                    lst.remove(s)
        elif t == "clear":
            self.doc.annotations[page] = []
        elif t == "add_note":
            fs = op.get("fontsize")
            try:
                if fs is not None and self._doc_supports_fontsize():
                    self.doc.add_text_note(page, op["rect"], op["text"],
                                           fontsize=fs)
                else:
                    self.doc.add_text_note(page, op["rect"], op["text"])
            except Exception:
                pass
            self._notes.pop(page, None)
            self._rerender_now(page)
        elif t == "del_note":
            n = self._find_note(page, op["rect"], op["text"])
            if n is not None:
                self.doc.delete_text_note(page, n["annot"])
            self._notes.pop(page, None)
            self._rerender_now(page)
        elif t == "move_note":
            self._apply_note_geometry(page, op.get("rect_new"),
                                      op.get("text", ""),
                                      rect2=op.get("rect_old"))
        elif t == "resize_note":
            self._apply_note_geometry(page, op.get("rect_new"),
                                      op.get("text", ""),
                                      rect2=op.get("rect_old"))
        elif t == "font_note":
            n = self._find_note(page, op["rect"], op.get("text", ""))
            if n is not None:
                self._update_note(page, n["annot"], None, None,
                                  fontsize=op.get("fs_new"))
            self._notes.pop(page, None)
            self._rerender_now(page)
            self._sync_selected_note(page, op.get("text"))

    def _apply_inverse(self, op):
        page = op["page"]
        t = op["type"]
        if t == "add":
            lst = self.doc.annotations.get(page, [])
            if op["stroke"] in lst:
                lst.remove(op["stroke"])
        elif t == "erase":
            lst = self.doc.annotations.setdefault(page, [])
            for s in op["strokes"]:
                if s not in lst:
                    lst.append(s)
        elif t == "clear":
            self.doc.annotations[page] = list(op["strokes"])
        elif t == "add_note":
            n = self._find_note(page, op["rect"], op["text"])
            if n is not None:
                self.doc.delete_text_note(page, n["annot"])
            self._notes.pop(page, None)
            self._rerender_now(page)
        elif t == "del_note":
            fs = op.get("fontsize")
            try:
                if fs is not None and self._doc_supports_fontsize():
                    self.doc.add_text_note(page, op["rect"], op["text"],
                                           fontsize=fs)
                else:
                    self.doc.add_text_note(page, op["rect"], op["text"])
            except Exception:
                pass
            self._notes.pop(page, None)
            self._rerender_now(page)
        elif t == "move_note":
            self._apply_note_geometry(page, op.get("rect_old"),
                                      op.get("text", ""),
                                      rect2=op.get("rect_new"))
        elif t == "resize_note":
            self._apply_note_geometry(page, op.get("rect_old"),
                                      op.get("text", ""),
                                      rect2=op.get("rect_new"))
        elif t == "font_note":
            n = self._find_note(page, op["rect"], op.get("text", ""))
            if n is not None:
                self._update_note(page, n["annot"], None, None,
                                  fontsize=op.get("fs_old"))
            self._notes.pop(page, None)
            self._rerender_now(page)
            self._sync_selected_note(page, op.get("text"))

    def clear_page_annotations(self, index):
        strokes = self.doc.annotations.get(index)
        if strokes:
            self._push({"type": "clear", "page": index,
                        "strokes": list(strokes)})
            self.doc.annotations[index] = []
            self.viewport().update()

    def reset_history(self):
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.annotations_changed.emit()

    def current_center_page(self):
        """返回视口中心所在的页索引。

        直接由滚动位置推算，不依赖 _visible_pages——后者要等重绘才更新，
        滚动过程中读到的仍是旧值，会让页码框滞后一页。
        """
        if not self.page_offsets:
            return 0
        y = self.verticalScrollBar().value() + self.viewport().height() / 2.0
        idx = bisect.bisect_right(self.page_offsets, y) - 1
        return max(0, min(idx, len(self.page_offsets) - 1))
