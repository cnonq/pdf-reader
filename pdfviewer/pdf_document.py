import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pymupdf as fitz
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage


# ---------- 文本批注（FreeText）常量 ----------

DEFAULT_NOTE_FONTSIZE = 12.0
NOTE_FONTSIZE_MIN = 6.0
NOTE_FONTSIZE_MAX = 96.0

# /RC 外壳（XHTML 富文本）。必须逐字保持下面这个格式：
#   - `<?xml ...?>` 与 `<body>` 之间**只有一个换行**，否则 MuPDF 会多排一个空行，
#     文字整体下移约 15pt（上对齐失效）；
#   - `<body>` 后**紧贴正文、不能有任何空白**，否则前导空格被当成正文，
#     12 个空格约 43pt（左对齐失效）。
# MuPDF 自己的 add_freetext_annot(richtext=True) 写出的 /RC 恰好两处都违规，
# 所以必须创建后立刻用本外壳覆盖。
_FREETEXT_RC_SHELL = (
    '<?xml version="1.0"?>\n'
    '<body xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/" '
    'xfa:contentType="text/html" xfa:APIVersion="Acrobat:8.0.0" '
    'xfa:spec="2.4">%s</body>'
)

# /DS 默认样式。richtext 排版以 XHTML 样式为准，/Q 对 richtext 不起作用
# （实测 align=0/1/2 结果完全一致），因此对齐必须写进 /DS。
NOTE_DS = "text-align:left;vertical-align:top;"

# 从 /RC 里还原正文用的"本模块外壳"前缀（用于识别自己的注释）。
_FREETEXT_RC_PREFIX = _FREETEXT_RC_SHELL.split("%s")[0]

# 从 /DA 里解析字号：`/china-s 12 Tf`、`/F1 8.5 Tf`
_NOTE_DA_FS_RE = re.compile(r"/([^/\s\"]+)\s+([0-9]+(?:\.[0-9]+)?)\s+Tf")

# 从 /RC 里还原正文用：
#   - 只取 <body ...> 与 </body> 之间的部分（容忍官方/他人写的带缩进版本）；
#   - <br/>、<br> 都当换行（保住空行）；
#   - 剥掉富文本标签（<span>/<div>/<p> 等）。
_NOTE_RC_BODY_RE = re.compile(r"<body[^>]*>(.*)</body>", re.S | re.I)
_NOTE_BR_RE = re.compile(r"<br\s*/?>", re.I)
_NOTE_TAG_RE = re.compile(r"<[^>]*>")


class _Signals(QObject):
    page_ready = Signal(int, float, QImage)
    thumb_ready = Signal(int, QImage)


class PdfDocument(QObject):
    """MuPDF 封装：多线程渲染、并行读页面尺寸、增量保存 Ink 批注。

    MuPDF 的 Document 实例不是线程安全的，因此每个工作线程各自打开
    一份独立的 Document（共享同一文件句柄，互不干扰），实现真正的并行渲染。
    """

    page_ready = Signal(int, float, QImage)
    thumb_ready = Signal(int, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc = None          # 主文档：负责保存、检索、打印
        self.path = None
        self.page_rects = []     # [(w, h)]，单位 point
        self.annotations = {}
        self._signals = _Signals()
        self._signals.page_ready.connect(self.page_ready)
        self._signals.thumb_ready.connect(self.thumb_ready)
        self._local = threading.local()
        self._pages = {}         # 缓存 load_page 结果，避免 annot 因 page 被 GC 而失效
        # 文本层是否被修改（OCR 写回不可见文字）。
        # 这类改动不在 self.annotations 里，必须单独标记，
        # 否则"只做了 OCR 写回、没画笔迹"的文档会被判定为无改动而不保存。
        self._text_layer_dirty = False
        # FreeText 注释是否被修改。
        # 这类注释由 add_freetext_annot 直接写进 PDF 对象，
        # 不在 self.annotations（那是画笔笔迹的临时存储）里，
        # 因此同样需要单独标记，否则保存按钮会判定"无改动"直接返回。
        self._notes_dirty = False
        # 有未保存注释的页码集合。
        # 这些页不能用工作线程渲染（它们读的是文件，看不到内存中的注释），
        # 必须走 render_sync 由主文档渲染——这样渲染结果与保存后完全一致，
        # 不会出现"叠加层文字比保存后大一号"的视觉跳变。
        self.pending_pages = set()
        # 文件版本号：保存后递增，工作线程发现版本不符会重开文档。
        # 否则它们缓存的 Document 仍是保存前的内容，滚动重渲染时
        # 刚保存的注释又会消失。
        self._epoch = 0
        # 有注释改动的页码，保存后用于立即用主文档重渲染
        self._dirty_pages = set()
        cpu = os.cpu_count() or 4
        # 实测（100 页文档读取页面尺寸）：16 worker 反而是最慢的并行配置
        # （1.05ms），串行主文档只要 0.84ms——因为每个 worker 都要各自
        # fitz.open 一份独立 Document（16 份约 6ms），成本 90% 在"开文档"
        # 而不是"读尺寸"。4 worker 是甜点（0.62ms @100页，0.69ms @300页）。
        # 页面渲染单页只要 2–7ms，4 线程也绰绰有余。
        self._max_workers = max(2, min(4, cpu))
        self._executor = ThreadPoolExecutor(
            max_workers=self._max_workers, thread_name_prefix="pdf-render")
        # 缩略图用独立线程池，避免与页面渲染争抢导致闪烁
        self._thumb_executor = ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="pdf-thumb")
        self._closed = False

    # ---------- 工作线程私有的文档 ----------
    def _worker_doc(self):
        d = getattr(self._local, "doc", None)
        epoch = getattr(self._local, "epoch", -1)
        if d is None or epoch != self._epoch:
            if d is not None:
                try:
                    d.close()
                except Exception:
                    pass
            d = fitz.open(self.path)
            self._local.doc = d
            self._local.epoch = self._epoch
        return d

    # ---------- 打开 ----------
    def open(self, path):
        self.doc = fitz.open(path)
        self.path = path
        n = len(self.doc)
        self.annotations = {}
        self._text_layer_dirty = False
        self._notes_dirty = False
        self._pages.clear()
        self.page_rects = [(595.0, 842.0)] * n   # A4 兜底尺寸
        if n:
            self._load_page_rects(n)
        return n

    def _load_page_rects(self, n):
        """分块并行读取每页尺寸，超大文档也能快速完成。"""
        workers = self._max_workers
        chunk = max(1, (n + workers - 1) // workers)
        futs = []
        for s in range(0, n, chunk):
            e = min(n, s + chunk)
            futs.append(self._executor.submit(self._read_rects, s, e))
        for f in futs:
            try:
                start, rects = f.result()
            except Exception:
                continue
            self.page_rects[start:start + len(rects)] = rects

    def _read_rects(self, start, end):
        d = self._worker_doc()
        out = []
        for i in range(start, end):
            try:
                r = d.load_page(i).rect
                out.append((float(r.width), float(r.height)))
            except Exception:
                out.append((595.0, 842.0))
        return start, out

    # ---------- 关闭 ----------
    def close(self):
        self._closed = True
        for ex in (self._executor, self._thumb_executor):
            try:
                ex.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
        if self.doc is not None:
            try:
                self.doc.close()
            except Exception:
                pass
        self.doc = None

    def page_count(self):
        return len(self.doc) if self.doc is not None else 0

    # ---------- 渲染 ----------
    def render(self, index, zoom):
        if self._closed or self.doc is None:
            return
        self._executor.submit(self._render_job, index, zoom, None)

    def render_thumbnail(self, index, width):
        if self._closed or self.doc is None:
            return
        self._thumb_executor.submit(self._render_job, index, 1.0, width)

    def render_sync(self, index, zoom):
        """在主线程用主文档同步渲染一页。

        工作线程各自持有独立的 MuPDF 文档实例，它们只能读到文件里
        已保存的内容，看不到主文档内存中刚添加/移动/删除的注释。
        因此批注改动后必须用主文档渲染，否则页面看起来毫无变化
        （实测：主文档渲染出 392 个深色像素，工作线程渲染 0）。
        """
        if self._closed or self.doc is None:
            return None
        try:
            page = self.load_page_cached(index)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            return QImage(pix.samples, pix.width, pix.height,
                          pix.stride, QImage.Format_RGB888).copy()
        except Exception:
            return None

    def _render_job(self, index, zoom, thumb_width):
        if self._closed:
            return
        img = None
        try:
            d = self._worker_doc()
            page = d.load_page(index)
            if thumb_width:
                pw = page.rect.width or 1.0
                z = float(thumb_width) / pw
                mat = fitz.Matrix(z, z)
            else:
                mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img = QImage(pix.samples, pix.width, pix.height,
                         pix.stride, QImage.Format_RGB888).copy()
        except Exception:
            img = None
        if self._closed:
            return
        try:
            if thumb_width:
                self._signals.thumb_ready.emit(index, img)
            else:
                self._signals.page_ready.emit(index, zoom, img)
        except RuntimeError:
            pass

    # ---------- 文本检索 ----------
    def search(self, text, max_hits=500):
        if self.doc is None or not text:
            return []
        results = []
        try:
            for i in range(self.page_count()):
                page = self.doc.load_page(i)
                for r in page.search_for(text):
                    results.append((i, (float(r.x0), float(r.y0),
                                        float(r.x1), float(r.y1))))
                    if len(results) >= max_hits:
                        return results
        except Exception:
            pass
        return results

    def load_page_cached(self, index):
        """返回缓存的 page 对象。

        PyMuPDF 的 annot 对象依赖其所属 page 存活；若 page 被 GC，
        annot.update()/delete 等操作会抛异常。因此这里缓存 page。
        """
        p = self._pages.get(index)
        if p is None:
            p = self.doc.load_page(index)
            # 限制缓存规模，避免大文档占用过多内存
            if len(self._pages) > 32:
                self._pages.pop(next(iter(self._pages)))
            self._pages[index] = p
        return p

    def invalidate_page(self, index):
        self._pages.pop(index, None)

    # ---------- 文字提取（字符级） ----------
    def page_text_data(self, index):
        """提取某一页的字符级文本数据，按阅读顺序扁平化。

        返回 [{"c", "bbox", "line", "span", "dir"}]，用于字符级选择与复制。
        扫描件等没有文字层的页面返回空列表。
        """
        if self.doc is None:
            return []
        try:
            page = self.doc.load_page(index)
            data = page.get_text("rawdict")
        except Exception:
            return []
        chars = []
        line_id = 0
        for bi, block in enumerate(data.get("blocks", [])):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                d = line.get("dir", (1.0, 0.0))
                for si, span in enumerate(line.get("spans", [])):
                    for ch in span.get("chars", []):
                        c = ch.get("c", "")
                        bbox = ch.get("bbox")
                        if not c or not bbox:
                            continue
                        chars.append({
                            "c": c,
                            "bbox": (float(bbox[0]), float(bbox[1]),
                                     float(bbox[2]), float(bbox[3])),
                            "line": line_id,
                            "span": (bi, si),
                            "dir": (float(d[0]), float(d[1])),
                        })
                line_id += 1
        return chars

    # ---------- OCR ----------
    @staticmethod
    def _pix_to_qimage(pix):
        from PySide6.QtGui import QImage
        return QImage(pix.samples, pix.width, pix.height,
                      pix.stride, QImage.Format_RGB888).copy()

    def ocr_region(self, index, clip_rect, dpi=300):
        """识别页面上一块区域。clip_rect 为页面坐标 (x0,y0,x1,y1)。

        返回 [(text, (x0,y0,x1,y1), score)]，坐标已换算回页面 pt。

        实现要点：先渲染整页，再按比例裁剪出选区送 OCR。
        这样坐标映射只需"像素 × 每像素对应多少 pt"，天然同时正确处理
        页面旋转（/Rotate）、cropbox 偏移与缩放——这些正是之前手算
        72/dpi 时整体错位的原因。
        """
        if self._closed or self.doc is None:
            return []
        try:
            d = self._worker_doc()
            page = d.load_page(index)
            pr = page.rect          # 视觉矩形（已应用 /Rotate）
            zoom = dpi / 72.0
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom),
                                  colorspace=fitz.csRGB, alpha=False)
        except Exception:
            return []

        clip = fitz.Rect(*clip_rect) & pr
        if clip.is_empty or pix.width <= 0 or pix.height <= 0:
            return []

        # 页面 pt → 像素
        sx = pix.width / pr.width
        sy = pix.height / pr.height
        px0 = max(0, int((clip.x0 - pr.x0) * sx))
        py0 = max(0, int((clip.y0 - pr.y0) * sy))
        px1 = min(pix.width, int((clip.x1 - pr.x0) * sx))
        py1 = min(pix.height, int((clip.y1 - pr.y0) * sy))
        if px1 - px0 < 2 or py1 - py0 < 2:
            return []

        full = self._pix_to_qimage(pix)
        sub = full.copy(px0, py0, px1 - px0, py1 - py0)

        import ocr_engine
        items = ocr_engine.recognize(sub)

        # 像素 → 页面 pt；加上裁剪偏移
        out = []
        for text, (x0, y0, x1, y1), score in items:
            out.append((text,
                        (pr.x0 + (px0 + x0) / sx,
                         pr.y0 + (py0 + y0) / sy,
                         pr.x0 + (px0 + x1) / sx,
                         pr.y0 + (py0 + y1) / sy),
                        score))
        return out

    def write_invisible_text(self, index, items, dpi=300):
        """把 OCR 结果以不可见文字写回页面，形成可搜索文本层。

        使用 render_mode=3（不可见）的 insert_text，视觉上不改变页面，
        但文字可被选择、复制、搜索。
        """
        if self.doc is None or not items:
            return 0
        try:
            page = self.load_page_cached(index)
            written = 0
            scale = 72.0 / float(dpi)
            for text, rect, _score in items:
                if not text.strip():
                    continue
                x0, y0, x1, y1 = rect
                h = max(1.0, y1 - y0)
                size = max(4.0, min(h * 0.85, 72.0))
                # insert_text 的 point 是基线起点
                try:
                    page.insert_text(
                        (x0, y1 - h * 0.15), text,
                        fontsize=size,
                        fontname="china-s",
                        render_mode=3,
                        color=(0, 0, 0),
                    )
                    written += 1
                except Exception:
                    continue
            if written:
                self._text_layer_dirty = True
                self._pages.pop(index, None)
            return written
        except Exception:
            return 0

    # ---------- 批注 ----------
    @staticmethod
    def _densify(points, max_step=1.5):
        """按 Catmull-Rom 样条对折线插值加密，使保存后的 Ink 注释同样平滑。"""
        n = len(points)
        if n < 3:
            return [(float(p[0]), float(p[1])) for p in points]
        out = [(float(points[0][0]), float(points[0][1]))]
        for i in range(n - 1):
            p0 = points[i - 1] if i > 0 else points[i]
            p1 = points[i]
            p2 = points[i + 1]
            p3 = points[i + 2] if i + 2 < n else p2
            c1x = p1[0] + (p2[0] - p0[0]) / 6.0
            c1y = p1[1] + (p2[1] - p0[1]) / 6.0
            c2x = p2[0] - (p3[0] - p1[0]) / 6.0
            c2y = p2[1] - (p3[1] - p1[1]) / 6.0
            seg = ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2) ** 0.5
            steps = max(2, int(seg / max_step))
            for s in range(1, steps + 1):
                t = s / float(steps)
                mt = 1.0 - t
                x = (mt ** 3 * p1[0] + 3 * mt * mt * t * c1x
                     + 3 * mt * t * t * c2x + t ** 3 * p2[0])
                y = (mt ** 3 * p1[1] + 3 * mt * mt * t * c1y
                     + 3 * mt * t * t * c2y + t ** 3 * p2[1])
                out.append((x, y))
        return out

    # ---------- 文本批注（FreeText） ----------
    @staticmethod
    def _clamp_note_fontsize(fontsize):
        """把字号夹到 [NOTE_FONTSIZE_MIN, NOTE_FONTSIZE_MAX]（None → 默认 12）。"""
        try:
            v = float(DEFAULT_NOTE_FONTSIZE if fontsize is None else fontsize)
        except (TypeError, ValueError):
            v = DEFAULT_NOTE_FONTSIZE
        if v != v or v in (float("inf"), float("-inf")):   # NaN / inf
            v = DEFAULT_NOTE_FONTSIZE
        return max(NOTE_FONTSIZE_MIN, min(NOTE_FONTSIZE_MAX, v))

    @staticmethod
    def _note_html(text):
        """把纯文本转成可安全嵌入 /RC 的 XHTML 正文。

        转义 & < >（元素文本里的引号无需转义），换行转 <br/>。
        制表符原样保留在 /RC 里（XPdf 会按 PDF 转义写出）：MuPDF 排版时把它
        折成空格，但 text_notes() 从 /RC 读回的是原始 `\\t`，用户内容不会
        因一次编辑而改变。
        注意：返回的字符串会被**紧贴**拼进 `_FREETEXT_RC_SHELL` 的 `%s`，
        `<body>` 之后绝不能有空白，否则前导空格被当正文，又会出现左内缩。
        """
        s = "" if text is None else str(text)
        s = s.replace("\r\n", "\n").replace("\r", "\n")
        s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return s.replace("\n", "<br/>")

    @staticmethod
    def _note_da_string(fontsize):
        """构造带显式字号的 /DA（richtext=True 时 MuPDF 自己不写，必须我们来写）。"""
        return "0 0 0 rg /china-s %s Tf" % ("%g" % float(fontsize))

    @staticmethod
    def _parse_note_fontsize(da):
        """从 /DA 的 `/<font> <size> Tf` 解析字号；失败回落默认值。

        实测：我们写入 /china-s 后，annot.update() 会把字体名改回 /Helv，
        但字号被保留，所以这里不能限定字体名。
        """
        if not da or not isinstance(da, str):
            return DEFAULT_NOTE_FONTSIZE
        m = _NOTE_DA_FS_RE.search(da)
        if m is None:
            return DEFAULT_NOTE_FONTSIZE
        try:
            return float(m.group(2))
        except (TypeError, ValueError):
            return DEFAULT_NOTE_FONTSIZE

    def _annot_fontsize(self, annot):
        """读取注释当前字号（走 /DA；异常一律回落默认值）。"""
        try:
            return self._parse_note_fontsize(
                self.doc.xref_get_key(annot.xref, "DA")[1])
        except Exception:
            return DEFAULT_NOTE_FONTSIZE

    def _annot_rich_text(self, annot):
        """从 /RC 还原纯文本（失败返回 None）。

        为什么不能只依赖 annot.get_text()：
        1. MuPDF 会把连续的 <br/>（空行）折叠成一个换行，
           `第一行\\n第二行\\n\\n第四行` 读回来变成
           `第一行\\n第二行\\n第四行`，空行被悄悄吃掉；
        2. 单个制表符/连续空格也会被排版归一成空格。
        用户再编辑一次，这些内容就永久丢失了。这里按 /RC 结构原样还原。
        非本模块写出的外部注释（认不出本模块的 /RC 外壳）返回 None，
        由调用方回落 get_text()。
        """
        try:
            rc = self.doc.xref_get_key(annot.xref, "RC")[1]
        except Exception:
            return None
        if not rc or not isinstance(rc, str):
            return None
        # 只认本模块写的外壳（逐字前缀匹配）：外部工具写的 /RC 结构未知，
        # 不做猜测性解析，交给 get_text()，避免把别人的富文本误读成纯文本。
        if not rc.startswith(_FREETEXT_RC_PREFIX):
            return None
        m = _NOTE_RC_BODY_RE.search(rc)
        if m is not None:
            rc = m.group(1)
        else:
            rc = rc[len(_FREETEXT_RC_PREFIX):]
            end = rc.rfind("</body>")
            if end >= 0:
                rc = rc[:end]
        # <br/> → \n，再还原实体，最后剥掉残留标签（如 <span>）
        # 注意顺序：必须先剥标签、后还原实体。反过来会把用户输入的转义文本
        # （&lt;div&gt; → <div>）当成真标签删掉。
        s = _NOTE_BR_RE.sub("\n", rc)
        s = _NOTE_TAG_RE.sub("", s)
        s = s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
        s = s.replace("&#39;", "'").replace("&apos;", "'")
        s = s.replace("&nbsp;", " ").replace("&amp;", "&")
        # 不做 strip：保留用户的首行缩进与行尾空格，且与撤销栈里存的原文逐字
        # 相同，_find_note 才能按"内容完全相等"匹配上。纯空白视为无内容。
        return s if s.strip() else None

    def _write_note_layout(self, annot, text, fontsize):
        """用自己的 /RC + /DS + /DA + /Q 覆盖 MuPDF 的默认值（不负责 update）。

        MuPDF 的 add_freetext_annot(richtext=True) 写出的 /RC 在 XML 声明与
        <body> 之间、<body> 与正文之间各插了换行 + 12 个空格，排版时被当成
        正文：左侧内缩 43pt、上侧内缩 15pt；同时 richtext 路径跳过 /DA 写入，
        传入的 fontsize 完全失效（实测 8/12/18/24 渲染高度全是 11px）。
        因此创建/改字后必须立刻用本函数覆盖这两个键。
        """
        xref = annot.xref
        self.doc.xref_set_key(
            xref, "RC",
            fitz.get_pdf_str(_FREETEXT_RC_SHELL % self._note_html(text)))
        self.doc.xref_set_key(xref, "DS", fitz.get_pdf_str(NOTE_DS))
        self.doc.xref_set_key(xref, "Q", "0")
        self.doc.xref_set_key(
            xref, "DA", fitz.get_pdf_str(self._note_da_string(fontsize)))

    def _create_note_annot(self, page, rect, text, fontsize):
        """创建一条左上对齐、字号生效的 FreeText 注释并返回 annot。"""
        annot = page.add_freetext_annot(
            fitz.Rect(*rect), "" if text is None else str(text),
            fontsize=float(fontsize),
            fontname="china-s",
            text_color=(0, 0, 0),
            richtext=True,
        )
        self._write_note_layout(annot, text, fontsize)
        annot.set_border(width=0)
        annot.set_opacity(1.0)
        annot.update()
        return annot

    def _mark_note_dirty(self, index):
        """统一维护三个状态标记（漏一个就会出现"添加后看不见/缩放后消失"）。"""
        self._notes_dirty = True
        self.pending_pages.add(index)
        self._dirty_pages.add(index)

    def text_notes(self, index):
        """读取某页已有的 FreeText 注释，返回 [{annot, rect, text, fontsize}]。

        richtext 模式下文字不在 info['content'] 里，必须用 annot.get_text()。
        但 get_text() 会吃掉空行，所以优先从 /RC 还原（见 _annot_rich_text），
        失败再回落 get_text()/info['content']。
        返回的 annot 依赖缓存中的 page 存活；本模块的 add/update/delete 都
        不销毁 annot 对象，因此这里拿到的一定是当前有效的 annot。
        """
        if self.doc is None:
            return []
        out = []
        try:
            page = self.load_page_cached(index)
            for annot in page.annots():
                try:
                    if annot.type[0] != fitz.PDF_ANNOT_FREE_TEXT:
                        continue
                    r = annot.rect
                except Exception:
                    continue
                content = self._annot_rich_text(annot)
                if content is None:
                    try:
                        content = annot.get_text().strip()
                    except Exception:
                        content = ""
                if not content:
                    try:
                        content = annot.info.get("content", "") or ""
                    except Exception:
                        content = ""
                try:
                    da = self.doc.xref_get_key(annot.xref, "DA")[1]
                except Exception:
                    da = None
                out.append({
                    "annot": annot,
                    "rect": (float(r.x0), float(r.y0),
                             float(r.x1), float(r.y1)),
                    "text": content,
                    "fontsize": self._parse_note_fontsize(da),
                })
        except Exception:
            pass
        return out

    def add_text_note(self, index, rect, text, fontsize=None):
        """在指定页添加 FreeText 注释（视觉可见、可编辑、跨阅读器兼容）。"""
        if self.doc is None:
            return False
        fs = self._clamp_note_fontsize(fontsize)
        r = fitz.Rect(*rect) if rect is not None else fitz.Rect(40, 40, 240, 80)
        page = None
        annot = None
        try:
            page = self.load_page_cached(index)
            annot = self._create_note_annot(page, r, text, fs)
            self._mark_note_dirty(index)
            return True
        except Exception:
            # 半成品注释（已写进页面但 update 失败）要清掉，避免留下坏注释
            if annot is not None and page is not None:
                try:
                    page.delete_annot(annot)
                except Exception:
                    pass
            return False

    def update_text_note(self, index, annot, rect, text, fontsize=None):
        """修改已有 FreeText 注释的位置、内容与字号。

        - `text is None`：只改矩形与（可选）字号，**不碰 /RC**。
        - `text` 非 None：按目标矩形重写 /RC（内容与字号都保住）。

        改文字**不采用"删除后重建"**：PyMuPDF 1.28.2 里 delete_annot 之后，
        调用方手里的旧 annot 对象再访问 `.rect` 会直接段错误（实测
        0xC0000005，且 `annot.this` 仍为真、无 `is_alive` 接口可判活）。
        就地重写 /RC 保持同一 annot/xref，渲染、保存、跨阅读器结果与重建
        完全一致，同时不会让 page_view 持有的 annot 变成悬空指针。
        """
        if self.doc is None or annot is None:
            return False
        try:
            fs_cur = self._annot_fontsize(annot)
            fs_target = (fs_cur if fontsize is None
                         else self._clamp_note_fontsize(fontsize))

            if text is None:
                # 仅移动/缩放，或仅改字号：richtext 内容原样保留
                if rect is not None:
                    annot.set_rect(fitz.Rect(*rect))
                if fontsize is not None:
                    self.doc.xref_set_key(
                        annot.xref, "DA",
                        fitz.get_pdf_str(self._note_da_string(fs_target)))
                annot.update()
            else:
                target = fitz.Rect(*rect) if rect is not None else annot.rect
                annot.set_rect(target)
                self._write_note_layout(annot, text, fs_target)
                annot.update()

            self._mark_note_dirty(index)
            return True
        except Exception:
            return False

    def delete_text_note(self, index, annot):
        """删除 FreeText 注释。"""
        if self.doc is None or annot is None:
            return False
        try:
            page = self.load_page_cached(index)
            page.delete_annot(annot)
            self._mark_note_dirty(index)
            return True
        except Exception:
            return False

    def has_unsaved(self):
        return (bool(self.annotations) or self._text_layer_dirty
                or self._notes_dirty)

    # ---------- 导出 PDF ----------
    def export_pages_pdf(self, pages, out_path, keep_links=True):
        """把指定页导出为新的 PDF 文件。

        pages: 1-based 页号列表（可乱序、可重复出现，输出顺序与传入顺序一致）。
        keep_links: 保留页内链接与目录（书签）结构。

        走 PyMuPDF 的 select()：只保留选中页，其余丢弃，体积随页数线性下降。
        用独立文档操作，绝不改动内存中的主文档，也不触碰原文件。

        返回 (成功, 错误信息)。成功时错误信息为 None。
        """
        if self.doc is None:
            return False, "文档未打开"
        if not pages:
            return False, "没有选中任何页"
        total = self.page_count()
        norm = []
        for p in pages:
            try:
                p = int(p)
            except (TypeError, ValueError):
                continue
            if 1 <= p <= total:
                norm.append(p - 1)          # 转为 0-based
        if not norm:
            return False, "页码超出文档范围（共 %d 页）" % total
        if os.path.abspath(out_path) == os.path.abspath(self.path or ""):
            return False, "不能覆盖正在打开的原文件"
        try:
            out = fitz.open(self.path)
        except Exception as ex:
            return False, "无法打开源文档：%s" % ex
        try:
            out.select(norm)
            out.set_metadata({
                "title": os.path.splitext(
                    os.path.basename(out_path))[0],
                "producer": "PDF 阅读器",
            })
            out.save(out_path, garbage=3, deflate=True)
        except Exception as ex:
            out.close()
            return False, "写入失败：%s" % ex
        finally:
            try:
                out.close()
            except Exception:
                pass
        return True, None

    def save_annotations(self):
        if self.doc is None:
            return False
        if not (self.annotations or self._text_layer_dirty
                or self._notes_dirty):
            return False
        for idx, strokes in self.annotations.items():
            if idx < 0 or idx >= self.page_count():
                continue
            page = self.doc.load_page(idx)
            for st in strokes:
                pts = self._densify(st["points"])
                if len(pts) < 2:
                    continue
                annot = page.add_ink_annot([pts])
                annot.set_colors(stroke=tuple(st["color"]))
                annot.set_border(width=float(st["width"]))
                annot.set_opacity(float(st.get("opacity", 1.0)))
                annot.update()
        self.doc.save(self.path, incremental=True,
                      encryption=fitz.PDF_ENCRYPT_KEEP)
        self.annotations = {}
        self._text_layer_dirty = False
        self._notes_dirty = False
        # 注释已写入文件，这些页可以重新交给工作线程渲染
        self.pending_pages.clear()
        # 文件内容已变，通知工作线程下次重开文档
        self._epoch += 1
        dirty = set(self._dirty_pages)
        self._dirty_pages.clear()
        # 返回有改动的页码，调用方需用主文档重渲染这些页，
        # 否则缓存里仍是保存前的图像，画面会"退回"到没有注释的状态
        return True, dirty
