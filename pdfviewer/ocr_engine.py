"""RapidOCR 封装。

单例懒加载：模型加载约 1.7 秒，不能每次识别都重新加载。
ONNX Runtime 的 session 可跨线程使用，但为稳妥起见仍加锁串行化调用。
"""

import threading

import numpy as np

_lock = threading.Lock()
_engine = None
_failed = False


def _get_engine():
    global _engine, _failed
    if _failed:
        return None
    if _engine is not None:
        return _engine
    with _lock:
        if _engine is not None:
            return _engine
        try:
            from rapidocr import RapidOCR
            _engine = RapidOCR()
        except Exception:
            _failed = True
            return None
    return _engine


def available():
    """OCR 是否可用（依赖已安装且模型能加载）。"""
    return _get_engine() is not None


def recognize(image):
    """识别一张图像。

    image: QImage 或 numpy 数组（H×W×3, uint8, RGB）
    返回 [(text, (x0, y0, x1, y1), score)]，坐标为图像像素坐标。
    """
    engine = _get_engine()
    if engine is None:
        return []
    arr = _to_array(image)
    if arr is None:
        return []
    try:
        with _lock:
            result = engine(arr)
    except Exception:
        return []
    return _parse(result)


def _to_array(image):
    if image is None:
        return None
    if isinstance(image, np.ndarray):
        return image
    # QImage → numpy
    try:
        from PySide6.QtGui import QImage
        if not isinstance(image, QImage):
            return None
        img = image.convertToFormat(QImage.Format_RGB888)
        w, h = img.width(), img.height()
        if w <= 0 or h <= 0:
            return None
        stride = img.bytesPerLine()
        buf = bytes(img.constBits())
        arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, stride)
        arr = arr[:, :w * 3].reshape(h, w, 3)
        return np.ascontiguousarray(arr)
    except Exception:
        return None


def _parse(result):
    if result is None:
        return []
    txts = getattr(result, "txts", None)
    boxes = getattr(result, "boxes", None)
    scores = getattr(result, "scores", None)
    if txts is None or boxes is None:
        return []
    out = []
    for i, text in enumerate(txts):
        if not text:
            continue
        try:
            box = boxes[i]
        except Exception:
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        rect = (min(xs), min(ys), max(xs), max(ys))
        score = float(scores[i]) if scores is not None and i < len(scores) else 0.0
        out.append((str(text), rect, score))
    return out


def to_text(items):
    """把识别结果拼成纯文本，按纵坐标分行。"""
    if not items:
        return ""
    rows = {}
    for text, rect, _ in items:
        y = round((rect[1] + rect[3]) / 2.0)
        rows.setdefault(y, []).append((rect[0], text))
    lines = []
    for y in sorted(rows.keys()):
        parts = sorted(rows[y], key=lambda p: p[0])
        lines.append(" ".join(p[1] for p in parts))
    return "\n".join(lines)
