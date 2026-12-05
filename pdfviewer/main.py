import ctypes
import os
import sys

import PySide6
from PySide6.QtCore import QTranslator, QTimer, Qt
from PySide6.QtGui import QIcon, QSurfaceFormat
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from main_window import MainWindow

SERVER_NAME = "CuckooPDF.Reader.SingleInstance"
APP_ID = "CuckooPDF.Reader"
RECONNECT_MS = 1000


def set_app_id():
    """设置 AppUserModelID，让任务栏正确显示本程序图标而非 Python 图标。"""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def install_translations(app):
    """加载 Qt 内置中文翻译，让标准对话框显示中文。"""
    tr_dir = os.path.join(os.path.dirname(PySide6.__file__), "translations")
    translators = []
    for name in ("qtbase_zh_CN.qm", "qt_zh_CN.qm"):
        path = os.path.join(tr_dir, name)
        if not os.path.exists(path):
            continue
        tr = QTranslator(app)
        if tr.load(path):
            app.installTranslator(tr)
            translators.append(tr)
    app._translators = translators   # 保活


def try_notify_existing(paths):
    """尝试把要打开的文件发给已运行的实例。成功返回 True。"""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(RECONNECT_MS):
        return False
    sock.write("\n".join(paths).encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(1500)
    sock.disconnectFromServer()
    return True


class SingleInstance:
    """本地套接字服务：接收来自其他实例的文件路径，转交主窗口打开。"""

    def __init__(self, window):
        self.window = window
        QLocalServer.removeServer(SERVER_NAME)
        self.server = QLocalServer()
        self.server.newConnection.connect(self._on_connection)
        if not self.server.listen(SERVER_NAME):
            QLocalServer.removeServer(SERVER_NAME)
            self.server.listen(SERVER_NAME)

    def _on_connection(self):
        sock = self.server.nextPendingConnection()
        if sock is None:
            return
        state = {"done": False, "tries": 0}

        def _consume():
            if state["done"]:
                return
            data = bytes(sock.readAll()).decode("utf-8", "ignore")
            if not data:
                state["tries"] += 1
                if state["tries"] > 40:
                    state["done"] = True
                return
            state["done"] = True
            opened = False
            for line in data.split("\n"):
                line = line.strip()
                if line and os.path.exists(line):
                    self.window.open_path(line)
                    opened = True
            sock.disconnectFromServer()
            if opened:
                self._activate()

        def _retry():
            if state["done"]:
                timer.stop()
                return
            _consume()
            if state["done"]:
                timer.stop()

        sock.readyRead.connect(_consume)
        timer = QTimer(self.window)
        timer.setInterval(50)
        timer.timeout.connect(_retry)
        timer.start()
        _consume()

    def _activate(self):
        w = self.window
        if w.isMinimized():
            w.showNormal()
        w.raise_()
        w.activateWindow()


def _setup_opengl():
    """在创建 QApplication 之前配置 OpenGL，让 Qt 优先使用 GPU 合成。

    必须早于 QApplication 构造，否则设置不生效。
    若驱动不支持，Qt 会自行回退到软件渲染，不会崩溃。
    """
    try:
        fmt = QSurfaceFormat()
        fmt.setVersion(4, 6)
        fmt.setProfile(QSurfaceFormat.CompatibilityProfile)
        fmt.setSwapInterval(1)          # 垂直同步，避免撕裂
        fmt.setSamples(0)               # 关闭多重采样，滚动更快
        QSurfaceFormat.setDefaultFormat(fmt)
        # 多个 QOpenGLWidget 共享上下文，减少显存重复分配
        QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
        # 启用高 DPI 图像，让缩放后的页面更清晰
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    except Exception:
        pass


def main():
    set_app_id()
    _setup_opengl()

    app = QApplication(sys.argv)
    app.setApplicationName("PDF Reader")
    app.setQuitOnLastWindowClosed(True)

    paths = [p for p in sys.argv[1:] if os.path.exists(p)]

    # 已有实例在运行：把文件交给它，然后本进程退出
    if paths and try_notify_existing(paths):
        return 0

    install_translations(app)

    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "app.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    w = MainWindow()
    if os.path.exists(icon_path):
        w.setWindowIcon(QIcon(icon_path))
    w.show()
    # 必须保存引用，否则对象被 GC，服务端随之关闭，
    # 第二个进程连不上就会另开新窗口。
    app._single_instance = SingleInstance(w)

    for p in paths:
        w.open_path(p)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
