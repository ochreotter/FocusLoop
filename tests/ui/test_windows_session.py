"""Offscreen checks for event routing and safe recovery of the live overlay."""

import ctypes
from ctypes import wintypes
from dataclasses import replace
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from focusloop.app import FocusLoopApp
from focusloop.windows_session import (
    WindowsSessionRecovery, raise_topmost, WM_WTSSESSION_CHANGE,
    WTS_SESSION_LOCK, WTS_SESSION_UNLOCK, WM_POWERBROADCAST,
    PBT_APMSUSPEND, PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND,
    HWND_TOPMOST, SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE,
)


class SessionRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_unlock_resume_coalesce_and_cancel(self):
        callback = Mock()
        recovery = WindowsSessionRecovery(self.app, callback)
        try:
            self.assertEqual([t.interval() for t in recovery.timers], [500, 2000])
            self.assertTrue(all(t.isSingleShot() for t in recovery.timers))
            recovery.handle_message(WM_WTSSESSION_CHANGE, WTS_SESSION_LOCK)
            recovery.handle_message(WM_POWERBROADCAST, PBT_APMRESUMEAUTOMATIC)
            self.assertFalse(any(t.isActive() for t in recovery.timers))
            recovery.handle_message(WM_WTSSESSION_CHANGE, WTS_SESSION_UNLOCK)
            self.assertTrue(all(t.isActive() for t in recovery.timers))
            for timer in recovery.timers:
                timer.stop()
                timer.timeout.emit()
            self.assertEqual(callback.call_count, 2)
            recovery.handle_message(WM_POWERBROADCAST, PBT_APMRESUMESUSPEND)
            self.assertTrue(all(t.isActive() for t in recovery.timers))
            recovery.handle_message(WM_POWERBROADCAST, PBT_APMSUSPEND)
            self.assertFalse(any(t.isActive() for t in recovery.timers))
            recovery.handle_message(WM_POWERBROADCAST, PBT_APMRESUMEAUTOMATIC)
            self.assertTrue(all(t.isActive() for t in recovery.timers))
            recovery.close()
            self.assertFalse(any(t.isActive() for t in recovery.timers))
        finally:
            recovery.close()

    def test_native_filter_routes_only_stable_listener_hwnd(self):
        recovery = WindowsSessionRecovery(self.app, Mock())
        try:
            recovery.hwnd = 123
            msg = wintypes.MSG()
            msg.hwnd = 456
            msg.message = WM_WTSSESSION_CHANGE
            msg.wParam = WTS_SESSION_UNLOCK
            self.assertEqual(recovery.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg)), (False, 0))
            self.assertFalse(any(t.isActive() for t in recovery.timers))
            msg.hwnd = 123
            recovery.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg))
            self.assertTrue(all(t.isActive() for t in recovery.timers))
        finally:
            recovery.close()

    def test_set_window_pos_uses_nonactivating_flags(self):
        api = Mock()
        api.SetWindowPos.return_value = 1
        with patch("focusloop.windows_session.sys.platform", "win32"), patch(
            "focusloop.windows_session.ctypes.WinDLL", return_value=api, create=True
        ):
            self.assertTrue(raise_topmost(123))
            api.SetWindowPos.assert_called_once_with(
                123, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )

    def test_recovery_uses_current_overlay_and_preserves_state(self):
        with tempfile.TemporaryDirectory() as directory, patch(
            "focusloop.app.QSettings",
            side_effect=lambda *_: QSettings(str(Path(directory) / "test.ini"),
                                             QSettings.Format.IniFormat),
        ):
            controller = FocusLoopApp(self.app)
            try:
                with patch("focusloop.app.raise_topmost") as raise_window:
                    controller._recover_topmost()
                    raise_window.assert_not_called()
                    controller._overlay_started = True
                    controller.update()
                    controller.timer_model.pause()
                    before = controller.timer_model.remaining_seconds()
                    geometry = controller.overlay.geometry()
                    controller._recover_topmost()
                    raise_window.assert_called_once_with(int(controller.overlay.winId()))
                    self.assertEqual(controller.overlay.geometry(), geometry)
                    self.assertTrue(controller.timer_model.paused)
                    self.assertEqual(controller.timer_model.remaining_seconds(), before)
                    old = controller.overlay
                    controller.skip()
                    self.assertIsNot(old, controller.overlay)
                    raise_window.reset_mock()
                    controller._recover_topmost()
                    raise_window.assert_called_once_with(int(controller.overlay.winId()))
                    phases = controller.timer_model.phases
                    index = controller.timer_model.phase_index
                    for changes in (dict(topmost=False), dict(hidden=True)):
                        modified = list(phases)
                        modified[index] = replace(phases[index], **changes)
                        controller.timer_model.configure(tuple(modified))
                        controller.update()
                        raise_window.reset_mock()
                        controller._recover_topmost()
                        raise_window.assert_not_called()
            finally:
                controller.close()
                self.app.processEvents()
