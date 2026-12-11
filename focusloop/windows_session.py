"""Windows session recovery without polling or activating the overlay."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer
from PySide6.QtWidgets import QWidget

WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x4
PBT_APMRESUMESUSPEND = 0x7
PBT_APMRESUMEAUTOMATIC = 0x12
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010

log = logging.getLogger(__name__)


def raise_topmost(hwnd: int) -> bool:
    """Change only Z-order, without moving, resizing or activating a window."""
    if sys.platform != "win32":
        return False
    try:
        call = ctypes.WinDLL("user32", use_last_error=True).SetWindowPos
        call.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                         ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        call.restype = wintypes.BOOL
        ok = call(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                  SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        if not ok:
            log.debug("SetWindowPos failed: %s", ctypes.get_last_error())
        return bool(ok)
    except (OSError, AttributeError):
        log.exception("Could not reapply topmost")
        return False


class WindowsSessionRecovery(QAbstractNativeEventFilter):
    """A stable hidden HWND survives replacement of the timer overlay.

    Only the current session is registered. Two restartable single-shot
    timers coalesce duplicate resume notifications and are cancelled at
    lock/suspend/shutdown. No native message is consumed.
    """

    def __init__(self, app, callback):
        super().__init__()
        self.app = app
        self.callback = callback
        self.window = None
        self.hwnd = None
        self.registered = False
        self.installed = False
        self.wts = None
        self.locked = False
        self.timers = []
        for delay in (500, 2000):
            timer = QTimer()
            timer.setSingleShot(True)
            timer.setInterval(delay)
            timer.timeout.connect(self._recover)
            self.timers.append(timer)

    def start(self):
        if (sys.platform != "win32" or self.installed
                or self.app.platformName() != "windows"):
            return
        try:
            # A real top-level HWND (not HWND_MESSAGE) receives power broadcasts.
            self.window = QWidget()
            self.hwnd = int(self.window.winId())
            self.app.installNativeEventFilter(self)
            self.installed = True
            self.wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
            register = self.wts.WTSRegisterSessionNotification
            register.argtypes = [wintypes.HWND, wintypes.DWORD]
            register.restype = wintypes.BOOL
            self.registered = bool(register(self.hwnd, 0))  # NOTIFY_FOR_THIS_SESSION
            if not self.registered:
                log.warning("Session notification registration failed: %s",
                            ctypes.get_last_error())
        except (OSError, RuntimeError, AttributeError):
            # The timer remains usable even when native notifications are unavailable.
            log.exception("Could not register Windows session notifications")

    def _cancel(self):
        for timer in self.timers:
            timer.stop()

    def _recover(self):
        if not self.locked:
            self.callback()

    def handle_message(self, message, wparam):
        """Process the notification independently of native pointer decoding."""
        if message == WM_WTSSESSION_CHANGE:
            if wparam == WTS_SESSION_LOCK:
                self.locked = True
                self._cancel()
            elif wparam == WTS_SESSION_UNLOCK:
                self.locked = False
                self._schedule()
        elif message == WM_POWERBROADCAST:
            if wparam == PBT_APMSUSPEND:
                self._cancel()
            elif wparam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                if not self.locked:
                    self._schedule()

    def _schedule(self):
        for timer in self.timers:
            timer.start()

    def nativeEventFilter(self, event_type, message):  # noqa: N802 - Qt API
        if bytes(event_type) == b"windows_generic_MSG" and self.hwnd is not None:
            msg = wintypes.MSG.from_address(int(message))
            if msg.hwnd == self.hwnd:
                self.handle_message(msg.message, msg.wParam)
        return False, 0

    def close(self):
        self._cancel()
        if self.installed:
            self.app.removeNativeEventFilter(self)
            self.installed = False
        if self.registered:
            try:
                unregister = self.wts.WTSUnRegisterSessionNotification
                unregister.argtypes = [wintypes.HWND]
                unregister.restype = wintypes.BOOL
                unregister(self.hwnd)
            except (OSError, AttributeError):
                log.exception("Could not unregister session notifications")
            self.registered = False
        self.hwnd = None
        if self.window is not None:
            self.window.close()
            self.window.deleteLater()
            self.window = None
