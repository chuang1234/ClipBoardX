"""程序入口：托盘、全局热键、剪贴板监听、定时清理、单实例。"""
from __future__ import annotations

import ctypes
import logging
import os
import signal
import sys
import threading
import time
import traceback
from ctypes import POINTER, Structure, byref, wintypes
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QThread, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

import clip_win
import config
import store as store_mod
import theme
from ui_main import ClipWindow, app_icon
from ui_settings import SettingsDialog
from ui_transform import TransformDialog


# ------------------------------------------------------------------ 日志
def setup_log() -> None:
    try:
        h = RotatingFileHandler(config.data_dir() / "app.log", maxBytes=512 * 1024,
                                backupCount=1, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        root.addHandler(h)
    except Exception:
        pass


class _MSG(Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("message", wintypes.UINT),
                ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_size_t),
                ("time", wintypes.DWORD), ("pt", wintypes.POINT)]


class HotkeyThread(QThread):
    """独立线程做全局热键消息循环：比 Qt 的事件过滤器更可靠。"""
    triggered = Signal()

    def __init__(self, spec: str, parent=None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.ok = False
        self._ready = threading.Event()
        self._stopping = False

    def run(self) -> None:
        mods, vk = clip_win.parse_hotkey(self.spec)
        if not (mods and vk):
            self._ready.set()
            return
        try:
            self.ok = bool(clip_win.user32.RegisterHotKey(
                None, clip_win.HOTKEY_ID, mods | clip_win.MOD_NOREPEAT, vk))
        except Exception:
            self.ok = False
        self._ready.set()
        if not self.ok:
            return
        msg = _MSG()
        pm_remove = 0x0001
        while not self._stopping:
            try:
                if clip_win.user32.PeekMessageW(byref(msg), None, 0, 0, pm_remove):
                    if msg.message == clip_win.WM_HOTKEY and int(msg.wParam) == clip_win.HOTKEY_ID:
                        self.triggered.emit()
                else:
                    time.sleep(0.02)
            except Exception:
                time.sleep(0.05)
        try:
            clip_win.user32.UnregisterHotKey(None, clip_win.HOTKEY_ID)
        except Exception:
            pass

    def stop(self) -> None:
        self._stopping = True
        try:
            self.wait(1500)
        except Exception:
            pass


# ------------------------------------------------------------------ 应用
class ClipApp:
    def __init__(self, app: QApplication, autostart: bool = False,
                 boot_seconds: float = -1.0) -> None:
        self.app = app
        self.autostart = autostart
        self.boot_seconds = boot_seconds
        self.cfg = config.Config()
        self.store = store_mod.Store(self.cfg)
        self.window = ClipWindow(self.store, self.cfg)
        self.window.on_self_write = self._sync_seq
        self.window.settings_requested.connect(self.open_settings)
        self.window.transform_requested.connect(self.open_transform)
        self.last_seq = clip_win.clipboard_seq()
        self.hotkey_thread: HotkeyThread | None = None
        self.tray: QSystemTrayIcon | None = None
        self.hotkey = clip_win.HotkeyManager()   # 仅用于"是否被占用"探测

        # 全局热键：独立消息循环线程
        ok = self._install_hotkey(str(self.cfg.get("hotkey")))
        if not ok:
            for fb in ("win+alt+v", "ctrl+alt+v", "ctrl+shift+v", "alt+shift+v",
                       "ctrl+alt+shift+v", "ctrl+f8"):
                if self._install_hotkey(fb):
                    self.cfg.set("hotkey", fb)
                    logging.warning("原热键不可用，回退到 %s", fb)
                    ok = True
                    break
        if not ok:
            logging.error("没有任何可用全局热键，请在设置中更换")
            QTimer.singleShot(1500, lambda: self._notify(
                "全局热键注册失败，请右键托盘图标进入设置更换快捷键", warning=True, ms=4000))

        self._build_tray()

        # 剪贴板轮询
        self.poll = QTimer()
        self.poll.setInterval(280)
        self.poll.timeout.connect(self._on_poll)
        self.poll.start()

        # 定时清理
        self.clean_timer = QTimer()
        self.clean_timer.setInterval(60 * 60 * 1000)
        self.clean_timer.timeout.connect(self._hourly)
        self.clean_timer.start()

        QTimer.singleShot(500, self._startup_jobs)

    # ---------------------------------------------------------------- 热键
    def _install_hotkey(self, spec: str) -> bool:
        self._stop_hotkey()
        th = HotkeyThread(str(spec))
        th.triggered.connect(self.toggle_window)
        th.start()
        th._ready.wait(1.5)
        if th.ok:
            self.hotkey_thread = th
            return True
        th.stop()
        return False

    def _stop_hotkey(self) -> None:
        if self.hotkey_thread is not None:
            try:
                self.hotkey_thread.triggered.disconnect()
            except Exception:
                pass
            self.hotkey_thread.stop()
            self.hotkey_thread = None

    # ---------------------------------------------------------------- 托盘
    def _notify(self, text: str, warning: bool = False, ms: int = 2500) -> None:
        if self.tray is None:
            return
        icon = (QSystemTrayIcon.MessageIcon.Warning if warning
                else QSystemTrayIcon.MessageIcon.Information)
        self.tray.showMessage(config.APP_TITLE, text, icon, ms)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            # 登录早期任务栏/托盘还没建好，此时硬建会导致"进程在跑但没有图标"
            logging.warning("系统托盘尚未就绪，1 秒后重试")
            QTimer.singleShot(1000, self._build_tray)
            return
        self.tray = QSystemTrayIcon(app_icon(), self.app)
        self.tray.setToolTip(f"{config.APP_TITLE} — {self.cfg.get('hotkey')}")
        menu = QMenu()
        menu.setStyleSheet(theme.stylesheet(theme.get(self.cfg.get("theme", "dark"))))
        menu.addAction("打开剪贴板", self.show_window)
        self.act_pause = menu.addAction("暂停记录")
        self.act_pause.setCheckable(True)
        self.act_pause.setChecked(bool(self.cfg.get("pause")))
        self.act_pause.triggered.connect(self._toggle_pause_tray)
        self.act_clean = menu.addAction("清理旧记录")
        self.act_clean.triggered.connect(self._clean_now)
        menu.addSeparator()
        menu.addAction("设置…", self.open_settings)
        menu.addAction("清空历史（保留固定项）", self._clear_history)
        menu.addSeparator()
        menu.addAction("退出", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def _toggle_pause_tray(self, checked: bool) -> None:
        self.cfg.set("pause", checked)
        self.window.btn_pause.setChecked(checked)
        self.window.btn_pause.setText("已暂停" if checked else "暂停记录")
        self._notify("已暂停记录剪贴板" if checked else "已恢复记录", ms=1500)

    # ---------------------------------------------------------------- 窗口
    def show_window(self) -> None:
        self.window.refresh(select_first=True)
        self.window.show_window()

    def toggle_window(self) -> None:
        if self.window.isVisible() and self.window.isActiveWindow():
            self.window.hide_window()
        else:
            self.show_window()

    def open_settings(self) -> None:
        # 主面板是无边框 + 置顶的工具窗口，模态子对话框很容易被它盖住，
        # 这里改用独立顶层窗口并同样置顶，居中显示在主面板上方。
        dlg = SettingsDialog(self.cfg, self.store, None)
        dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        dlg.adjustSize()
        try:
            g = self.window.frameGeometry()
            dlg.move(g.center().x() - dlg.width() // 2, max(60, g.top() + 40))
        except Exception:
            pass
        dlg.saved.connect(self._apply_settings)
        self.window._suppress_hide = True
        try:
            dlg.exec()
        finally:
            self.window._suppress_hide = False
            dlg.deleteLater()
            self.window.refresh()
            QTimer.singleShot(80, self.window._ensure_front)

    def _apply_settings(self) -> None:
        theme_name = self.cfg.get("theme", "dark")
        self.window.apply_theme(theme.get(theme_name))
        if self.tray is not None:
            self.tray.setToolTip(f"{config.APP_TITLE} — {self.cfg.get('hotkey')}")
        hwnd = int(self.window.winId())
        if not self._install_hotkey(str(self.cfg.get("hotkey"))):
            self._notify(f"热键 {self.cfg.get('hotkey')} 被占用，请在设置中更换",
                         warning=True, ms=3000)
        self.window.refresh()
        self.store.cleanup()

    def _shutdown(self) -> None:
        """退出前的清理：任何路径走 app.quit() 都要先停线程，避免进程崩溃。"""
        try:
            self.poll.stop()
        except Exception:
            pass
        try:
            self._stop_hotkey()
        except Exception:
            pass
        try:
            self.tray.hide()
        except Exception:
            pass
        try:
            self.store.close()
        except Exception:
            pass

    def open_transform(self, text: str) -> None:
        dlg = TransformDialog(text, self.window.t, on_copy=self._transform_copy,
                              on_save=self._transform_save, parent=None)
        dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        try:
            g = self.window.frameGeometry()
            dlg.adjustSize()
            dlg.move(g.center().x() - dlg.width() // 2, max(40, g.top() + 30))
        except Exception:
            pass
        self.window._suppress_hide = True
        try:
            dlg.exec()
        finally:
            self.window._suppress_hide = False
            dlg.deleteLater()
            try:
                self.window.refresh()
                QTimer.singleShot(80, self.window._ensure_front)
            except Exception:
                pass

    def _transform_copy(self, text: str) -> None:
        """转换结果写回剪贴板并记入历史，同时同步序号避免被轮询重复入库。"""
        QApplication.clipboard().setText(text)
        self._sync_seq()
        self.store.add_text(text, "转换")
        if self.window.isVisible():
            self.window.refresh()

    def _transform_save(self, text: str) -> None:
        self.store.add_text(text, "转换")
        if self.window.isVisible():
            self.window.refresh()

    def quit(self) -> None:
        self._shutdown()
        self.app.quit()

    # ---------------------------------------------------------------- 剪贴板
    def _sync_seq(self) -> None:
        self.last_seq = clip_win.clipboard_seq()

    def _on_poll(self) -> None:
        try:
            if self.cfg.get("pause"):
                self.last_seq = clip_win.clipboard_seq()
                return
            seq = clip_win.clipboard_seq()
            if seq == self.last_seq:
                return
            self.last_seq = seq
            self._capture()
        except Exception:
            logging.exception("poll failed")

    def _capture(self) -> None:
        content = clip_win.read_clipboard()
        if content.error or not content.kind:
            return
        source = clip_win.clipboard_owner_name()
        if content.kind == "text":
            if not content.text.strip() and len(content.text) < 2:
                return
            self.store.add_text(content.text, source)
        elif content.kind == "image":
            if not content.image_bytes:
                return
            self.store.add_image(content.image_bytes, source)
        elif content.kind == "files":
            self.store.add_files(content.paths, source)
        if self.window.isVisible() and not self.window.search.text().strip():
            self.window.refresh()
            self.window._update_stats()

    # ---------------------------------------------------------------- 维护
    def _startup_jobs(self) -> None:
        try:
            if self.cfg.get("auto_start"):
                ok, msg = clip_win.set_auto_start(True)   # 修正路径/参数
                if not ok:
                    logging.warning("自启修正失败：%s", msg)
            # 留痕：供设置页显示"上次是怎么起来的、开机后多久"
            self.cfg.set("last_start_source", "autostart" if self.autostart else "manual")
            self.cfg.set("last_start_boot_seconds", round(self.boot_seconds, 1))
            self.cfg.set("last_start_at", time.strftime("%Y-%m-%d %H:%M:%S"))
            removed = self.store.cleanup()
            if removed:
                logging.info("启动清理：%s 条", removed)
            self.window.refresh()
        except Exception:
            logging.exception("startup jobs")
        QTimer.singleShot(900, self._prewarm_window)

    def _prewarm_window(self) -> None:
        """预热窗口：提前创建原生窗口与渲染管线，避免首次呼出慢半拍。"""
        try:
            w = self.window
            if w.isVisible():
                return
            w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            w.move(-32000, -32000)
            w.show()
            w.hide()
            w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        except Exception:
            logging.exception("prewarm")

    def _hourly(self) -> None:
        try:
            self.store.cleanup()
            self.window._update_stats()
        except Exception:
            logging.exception("hourly cleanup")

    def _clean_now(self) -> None:
        n = self.store.cleanup()
        self.window.refresh()
        self._notify(f"已清理 {n} 条旧记录")

    def _clear_history(self) -> None:
        self.window._clear_history()


# ------------------------------------------------------------------ 单实例
def acquire_single_instance(name: str, msg: bytes = b"show"):
    """首个实例返回 server；已有实例时把 msg 发给它并返回 None。

    自启实例发 ping（不弹窗），手动启动/热键发 show（唤起面板）。
    """
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        try:
            sock.write(msg)
            sock.flush()
            sock.waitForBytesWritten(300)
        except Exception:
            pass
        return None
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)
    return server


def _elevated_helper(flag: str) -> int:
    """提权后的入口：--install-task / --remove-task，只做一件事然后退出。"""
    if flag == "--install-task":
        ok, msg = clip_win.install_logon_task()
        if ok:
            clip_win.set_auto_start(True)      # 让注册表与配置文件与之一致
    else:
        ok, msg = clip_win.remove_logon_task()
    try:
        ctypes.windll.user32.MessageBoxW(
            0, msg, "ClipBoardX 登录计划任务" if ok else "ClipBoardX 操作失败",
            0x40 if ok else 0x10)
    except Exception:
        pass
    return 0 if ok else 1


def main() -> int:
    setup_log()
    if "--install-task" in sys.argv:
        return _elevated_helper("--install-task")
    if "--remove-task" in sys.argv:
        return _elevated_helper("--remove-task")
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationDisplayName(config.APP_TITLE)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    app.setFont(QFont(theme.FONT_FAMILY, 9))

    autostart = "--autostart" in sys.argv
    server = acquire_single_instance(
        f"ClipBoardX_{os.environ.get('USERNAME', 'user')}",
        b"ping" if autostart else b"show")
    if server is None:
        logging.info("已有实例在运行，本次启动请求已转交（%s）",
                     "自启 ping" if autostart else "手动 show")
        return 0

    boot = clip_win.boot_seconds()
    logging.info("启动 v%s pid=%d 来源=%s 开机后=%.1f 秒 自启方式=%s",
                 config.APP_VERSION, os.getpid(),
                 "开机自启" if autostart else "手动", boot, clip_win.autostart_mode())

    ctx = ClipApp(app, autostart=autostart, boot_seconds=boot)
    app.aboutToQuit.connect(ctx._shutdown)

    def _on_new_conn() -> None:
        while server.hasPendingConnections():
            s = server.nextPendingConnection()
            try:
                s.waitForReadyRead(200)
                payload = bytes(s.readAll()).strip()
                if payload == b"ping":
                    logging.info("IPC ping（自启实例遇已有进程，保持静默）")
                    continue
                logging.info("IPC 唤起请求")
                ctx.show_window()   # 唯一用途就是"唤起面板"
            except Exception:
                logging.exception("local conn")
            finally:
                s.disconnectFromServer()

    server.newConnection.connect(_on_new_conn)

    if "--show" in sys.argv:
        QTimer.singleShot(1500, ctx.show_window)
    elif not autostart:
        # 手动双击启动：以前只留托盘、窗口不出来，容易被当成"没启动"——直接亮出来
        QTimer.singleShot(1200, ctx.show_window)

    def _bye(*_a):
        ctx.quit()

    signal.signal(signal.SIGINT, lambda *_: _bye())
    # 让 Python 能响应 Ctrl+C 与系统关闭
    timer = QTimer()
    timer.start(500)
    timer.timeout.connect(lambda: None)

    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        logging.exception("fatal")
        try:
            ctypes.windll.user32.MessageBoxW(0, traceback.format_exc(), "ClipBoardX 启动失败", 0x10)
        except Exception:
            pass
        sys.exit(1)
