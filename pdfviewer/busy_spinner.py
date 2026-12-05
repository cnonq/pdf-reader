"""轻量忙碌指示器：显示在视图右上角的小转圈。

设计目标（对应需求「识别时不要弹出窗口挡住屏幕」）：
- **非模态**：不是 QDialog、不抢焦点、不阻塞任何交互，识别期间用户可以继续
  滚动、缩放、翻页。
- **不挡鼠标**：设置 WA_TransparentForMouseEvents，点击直接穿透到页面，
  不会误吸附用户接下来的拖框。
- **不显眼**：30×30 的圆角小圆，半透明白底 + 淡蓝转圈，压在页面右上角。
"""

import math

from PySide6.QtCore import Qt, QTimer, QEvent, QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


class BusySpinner(QWidget):
    """右上角小转圈。

    父控件必须是页面视口（PageView.viewport()）：它自己通过 installEventFilter
    监听父控件的 Resize，始终贴着右上角，不需要调用方去接管 resizeEvent。
    """

    SIZE = 30          # 控件边长（逻辑像素）
    MARGIN = 14        # 距右上角的留白
    SEGMENTS = 8       # 转圈的段数
    INTERVAL_MS = 70   # 每帧旋转角度步进的间隔
    DOT = 3.4          # 每段的圆点直径

    def __init__(self, parent=None):
        super().__init__(parent)
        # 让点击穿透，避免这个"大的小圆"抢走页面上的鼠标操作
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(self.SIZE, self.SIZE)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(self.INTERVAL_MS)
        self._timer.timeout.connect(self._advance)
        if parent is not None:
            parent.installEventFilter(self)
        self._reposition()
        self.hide()

    # ---------- 位置 ----------
    def eventFilter(self, obj, event):
        """父控件尺寸变化时跟着贴右上角（滚动条出现/消失也会触发）。"""
        if obj is self.parentWidget() and event.type() == QEvent.Resize:
            self._reposition()
        return False

    def _reposition(self):
        p = self.parentWidget()
        if p is None:
            return
        x = p.width() - self.SIZE - self.MARGIN
        y = self.MARGIN
        self.move(max(0, x), max(0, y))

    # ---------- 显示 / 停止 ----------
    def start(self):
        self._angle = 0
        self._reposition()
        self.show()
        self.raise_()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self):
        self._timer.stop()
        self.hide()

    def _advance(self):
        self._angle = (self._angle + 45) % 360
        self.update()

    # ---------- 绘制 ----------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 半透明白底：浅色页面上不刺眼，深色/图片页面上也看得清
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 205))
        painter.drawRoundedRect(QRectF(self.rect()), 7.0, 7.0)

        rect = QRectF(self.rect())
        cx = rect.center().x()
        cy = rect.center().y()
        radius = self.SIZE / 2.0 - 8.5

        # 8 个圆点绕中心旋转，头部最亮、尾部渐隐，形成转圈拖影
        painter.setPen(Qt.NoPen)
        for i in range(self.SEGMENTS):
            ang = math.radians(self._angle + i * (360.0 / self.SEGMENTS))
            x = cx + radius * math.cos(ang)
            y = cy + radius * math.sin(ang)
            alpha = 235 - i * 26
            painter.setBrush(QColor(74, 108, 247, max(35, alpha)))
            d = self.DOT
            painter.drawEllipse(QRectF(x - d / 2.0, y - d / 2.0, d, d))
        painter.end()
