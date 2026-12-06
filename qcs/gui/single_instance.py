"""只允許開一個：同一個 data\\ 資料夾同時只能有一個 Qircuit Studio。

兩個視窗共用同一個 data\\ 時，設定、版面、最近檔案會互相覆蓋（後關的蓋掉先關的）。
所以第二次啟動時，不開新視窗，而是把已經開著的那個視窗叫到最前面，然後自己結束。

- 互斥用 QLockFile（data\\qcs.lock）：程式當掉留下的鎖，Qt 會依記錄的行程編號判斷已經失效，
  下次啟動照樣拿得到，不會「再也開不了」。
- 叫醒用 QLocalServer／QLocalSocket（Windows 上是具名管道），名稱由 data\\ 的路徑決定：
  複製到別處的另一份程式（另一個 data\\）互不影響，可以同時開。
"""

from __future__ import annotations

import hashlib
import logging
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

log = logging.getLogger("qcs")

LOCK_NAME = "qcs.lock"
ACTIVATE = b"activate\n"
CONNECT_TIMEOUT_MS = 1000
# 先啟動的那個可能還在載入、還沒開始聽：重試這麼多次（每次等 CONNECT_TIMEOUT_MS）
CONNECT_ATTEMPTS = 5
# 寫出去要等對方真的讀走才算送到；先開的那個可能還在載入（沒在處理事件），所以等久一點。
# 送不到就結束的話，訊息會跟著這個行程一起消失
DELIVER_TIMEOUT_MS = 10_000
ASFW_ANY = -1  # AllowSetForegroundWindow：允許任何行程


def server_name(data_dir: Path) -> str:
    """依 data\\ 的完整路徑算出管道名稱（Windows 路徑不分大小寫）。"""
    key = str(data_dir.resolve()).lower().encode("utf-8")
    return "QircuitStudio-" + hashlib.sha1(key).hexdigest()[:16]


def _allow_other_process_to_come_forward() -> None:
    """Windows 不讓背景行程自己搶到最前面；剛被使用者啟動的這個行程有權限，先讓給對方。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
    except (AttributeError, OSError):  # 拿不到權限就只會在工作列閃爍，不影響功能
        pass


class SingleInstance(QObject):
    """acquire() 拿到鎖＝第一個執行個體；拿不到就用 notify_running() 叫醒已經開著的那個。"""

    def __init__(self, data_dir: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.data_dir = data_dir
        self.name = server_name(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = QLockFile(str(data_dir / LOCK_NAME))
        self._lock.setStaleLockTime(0)  # 只依行程是否還活著判斷失效，不依時間（程式可能開好幾天）
        self._server: QLocalServer | None = None
        self._on_activate: Callable[[], None] | None = None

    def acquire(self) -> bool:
        return self._lock.tryLock(0)

    def notify_running(self) -> bool:
        """請已經開著的那個把視窗叫到最前面。送出成功回傳 True。"""
        _allow_other_process_to_come_forward()
        for _ in range(CONNECT_ATTEMPTS):
            socket = QLocalSocket()
            socket.connectToServer(self.name)
            if socket.waitForConnected(CONNECT_TIMEOUT_MS):
                socket.write(ACTIVATE)
                sent = socket.waitForBytesWritten(DELIVER_TIMEOUT_MS)
                socket.disconnectFromServer()
                return sent
        return False

    def listen(self, on_activate: Callable[[], None]) -> bool:
        """開始等第二次啟動的通知。名稱被前一次當掉的殘留占住時，先清掉再聽。"""
        self._on_activate = on_activate
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(self.name):
            QLocalServer.removeServer(self.name)
            if not server.listen(self.name):
                log.warning("無法接收第二次啟動的通知：%s", server.errorString())
                return False
        server.newConnection.connect(self._on_new_connection)
        self._server = server
        return True

    def _on_new_connection(self) -> None:
        assert self._server is not None
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():
                self._read(socket)

    def _read(self, socket: QLocalSocket) -> None:
        if bytes(socket.readAll().data()).startswith(ACTIVATE.strip()):
            log.info("又啟動了一次：把已經開著的視窗叫到前面")
            if self._on_activate is not None:
                self._on_activate()

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        self._lock.unlock()


def bring_to_front(window) -> None:
    """還原（如果縮到最小）並叫到最前面；原本是最大化就維持最大化。"""
    from PySide6.QtCore import Qt

    state = window.windowState()
    if state & Qt.WindowState.WindowMinimized:
        window.setWindowState(
            (state & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
        )
    window.show()
    window.raise_()
    window.activateWindow()
