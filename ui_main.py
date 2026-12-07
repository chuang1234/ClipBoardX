"""主窗口：无边框 Fluent 风格面板，搜索/筛选/列表/右键菜单/键盘操作。"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time

from PySide6.QtCore import (QEvent, QEasingCurve, QPoint, QPropertyAnimation, QSize,
                            Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import (QAction, QColor, QFont, QGuiApplication, QIcon, QImage,
                           QKeyEvent, QKeySequence, QPainter, QPen, QPixmap, QCursor)
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QGraphicsDropShadowEffect,
                               QHBoxLayout, QLabel, QLineEdit, QListView, QMenu,
                               QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

import clip_win
import config
import theme
from theme import FONT_FAMILY
from ui_widgets import ClipDelegate, ClipItemModel, fmt_size, fmt_time, make_list_view


def _glyph_icon(char: str, color: str, size: int = 16, pt: int = 10) -> QIcon:
    pix = QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QColor(color))
    p.setFont(QFont(FONT_FAMILY, pt))
    p.drawText(pix.rect(), int(Qt.AlignmentFlag.AlignCenter), char)
    p.end()
    return QIcon(pix)


def _search_icon(color: str, size: int = 16) -> QIcon:
    """自绘放大镜，避免字体缺字形。"""
    dpr = 2
    pix = QPixmap(size * dpr, size * dpr)
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(1.5)
    p.setPen(pen)
    p.drawEllipse(QRectF(2.6, 2.6, size - 7.4, size - 7.4))
    p.drawLine(QPoint(int(size - 5.2), int(size - 5.2)), QPoint(int(size - 2.2), int(size - 2.2)))
    p.end()
    return QIcon(pix)


def app_icon() -> QIcon:
    """程序图标：自绘剪贴板。"""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = size / 32.0
        p.setBrush(QColor("#4CC2FF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(int(7 * s), int(6 * s), int(18 * s), int(24 * s), 3 * s, 3 * s)
        p.setBrush(QColor("#0B2430"))
        p.drawRoundedRect(int(11 * s), int(3 * s), int(10 * s), int(5 * s), 2 * s, 2 * s)
        p.setBrush(QColor("#FFFFFF"))
        for i in range(3):
            p.drawRoundedRect(int(11 * s), int(13 * s + i * 5 * s), int(10 * s), int(2 * s), 1 * s, 1 * s)
        p.end()
        icon.addPixmap(pix)
    return icon


class DragBar(QWidget):
    """顶部拖动带：按住后由 16ms 定时器跟随光标移动窗口，不依赖鼠标移动事件。"""

    def __init__(self, target: QWidget) -> None:
        super().__init__(target)
        self.target = target
        self.t = theme.DARK
        self._pos: QPoint | None = None
        self._hover = False
        self._timer: QTimer | None = None
        self.setFixedHeight(20)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("按住这里可以拖动窗口")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        c = QColor(self.t.get("text2", "#888"))
        c.setAlpha(210 if self._hover else 90)
        p.setBrush(c)
        cx = self.width() / 2
        cy = self.height() / 2
        for i in range(4):
            p.drawEllipse(QRectF(cx - 15 + i * 9, cy - 1.5, 3, 3))
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self._start_drag()

    def _start_drag(self) -> None:
        """开始拖动：记录偏移并用定时器跟随光标，不依赖 MouseMove 事件。"""
        self._pos = QCursor.pos() - self.target.pos()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.setInterval(16)
            self._timer.timeout.connect(self._follow)
        self._timer.start()

    def _follow(self) -> None:
        if self._pos is None:
            return
        want = QCursor.pos() - self._pos
        if want != self.target.pos():
            self.target.move(want)

    def _end_drag(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        self._pos = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.target.on_user_moved()

    def mouseMoveEvent(self, e) -> None:
        self._follow()

    def mouseReleaseEvent(self, e) -> None:
        self._end_drag()


class ClipWindow(QWidget):
    settings_requested = Signal()
    transform_requested = Signal(str)

    def __init__(self, store, cfg: config.Config) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.store = store
        self.cfg = cfg
        self.t = theme.get(cfg.get("theme", "dark"))
        self.before_hwnd = 0
        self._filter = "all"
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(180)
        self._search_timer.timeout.connect(self.refresh)
        self._anim: QPropertyAnimation | None = None
        self._drag_off: QPoint | None = None
        self._drag_timer: QTimer | None = None
        self.on_self_write = None  # 由 app 注入：写入剪贴板后同步序列号

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle(config.APP_TITLE)
        self.setWindowIcon(app_icon())
        self.resize(int(cfg.get("window_w", 680)), int(cfg.get("window_h", 620)))

        self._build_ui()
        self.apply_theme(self.t)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 24)
        outer.setSpacing(0)

        self.panel = QFrame()
        self.panel.setObjectName("Panel")
        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(34)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 150))
        self.panel.setGraphicsEffect(shadow)
        outer.addWidget(self.panel)

        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(12, 6, 12, 10)
        lay.setSpacing(8)

        # 拖动条
        self.drag_bar = DragBar(self)
        lay.addWidget(self.drag_bar)

        # 搜索行
        head = QHBoxLayout()
        head.setContentsMargins(2, 0, 2, 0)
        head.setSpacing(6)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("搜索剪贴板历史…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(34)
        self.search.setFont(QFont(FONT_FAMILY, 10))
        self.search.textChanged.connect(lambda: self._search_timer.start())
        self.search.returnPressed.connect(lambda: self.activate_current(paste=True))
        self.search.installEventFilter(self)
        lead = QAction(_search_icon(self.t["text3"]), "", self.search)
        self.search.addAction(lead, QLineEdit.ActionPosition.LeadingPosition)
        head.addWidget(self.search, 1)

        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("GhostIcon")
        self.btn_close.setFixedSize(30, 30)
        self.btn_close.setToolTip("隐藏窗口 (Esc)")
        self.btn_close.clicked.connect(self.hide_window)
        head.addWidget(self.btn_close)
        lay.addLayout(head)

        # 筛选标签
        tabs = QHBoxLayout()
        tabs.setContentsMargins(2, 0, 2, 2)
        tabs.setSpacing(4)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self._tabs: dict[str, QPushButton] = {}
        for key, text in (("all", "全部"), ("text", "文本"), ("image", "图片"), ("files", "文件")):
            b = QPushButton(text)
            b.setObjectName("TabBtn")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.set_filter(k))
            self.tab_group.addButton(b)
            tabs.addWidget(b)
            self._tabs[key] = b
        self._tabs["all"].setChecked(True)
        tabs.addStretch(1)

        self.btn_pause = QPushButton()
        self.btn_pause.setObjectName("TabBtn")
        self.btn_pause.setCheckable(True)
        self.btn_pause.setText("已暂停" if self.cfg.get("pause") else "暂停记录")
        self.btn_pause.setChecked(bool(self.cfg.get("pause")))
        self.btn_pause.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pause.clicked.connect(self.toggle_pause)
        tabs.addWidget(self.btn_pause)
        lay.addLayout(tabs)

        # 列表
        self.view, self.model, self.delegate = make_list_view(self.t)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._show_menu)
        self.view.activated.connect(lambda _idx: self.activate_current(paste=True))
        self.view.clicked.connect(lambda _idx: None)
        lay.addWidget(self.view, 1)

        # 空态
        self.empty = QLabel("剪贴板还是空的\n复制点什么，或者按 Ctrl+C 试试", self.view)
        self.empty.setObjectName("Empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.empty.hide()

        # 底部
        foot = QHBoxLayout()
        foot.setContentsMargins(4, 0, 4, 0)
        foot.setSpacing(6)
        self.lbl_stats = QLabel("")
        self.lbl_stats.setObjectName("Hint")
        foot.addWidget(self.lbl_stats, 1)
        self.lbl_kbd = QLabel("Enter 粘贴 · Del 删除 · Ctrl+P 固定")
        self.lbl_kbd.setObjectName("Hint")
        foot.addWidget(self.lbl_kbd)
        self.btn_more = QPushButton("⋯")
        self.btn_more.setObjectName("GhostIcon")
        self.btn_more.setFixedSize(26, 26)
        self.btn_more.setToolTip("更多操作")
        self.btn_more.clicked.connect(lambda: self._show_menu(self.view.rect().center()))
        foot.addWidget(self.btn_more)
        lay.addLayout(foot)

    # ---------------------------------------------------------------- 主题
    def apply_theme(self, t: dict) -> None:
        self.t = t
        self.delegate.t = t
        self.setStyleSheet(theme.stylesheet(t))
        self.view.viewport().update()
        if getattr(self, "drag_bar", None):
            self.drag_bar.t = t
            self.drag_bar.update()
        # 搜索图标颜色
        acts = self.search.actions()
        if acts:
            acts[0].setIcon(_search_icon(t["text3"]))

    # ------------------------------------------------------------- 事件过滤
    def eventFilter(self, obj, e) -> bool:
        if obj is self.search and e.type() == QEvent.Type.KeyPress:
            if e.key() == Qt.Key.Key_Down:
                if self.model.rowCount():
                    if not self.view.currentIndex().isValid():
                        self.view.setCurrentIndex(self.model.index(0, 0))
                    self.view.setFocus(Qt.FocusReason.OtherFocusReason)
                return True
            if e.key() == Qt.Key.Key_Up:
                return True
        return super().eventFilter(obj, e)

    # ---------------------------------------------------------------- 数据
    def set_filter(self, kind: str) -> None:
        self._filter = kind
        self._tabs[kind].setChecked(True)
        self.refresh()

    def refresh(self, select_first: bool = False) -> None:
        items = self.store.list_items(self._filter, self.search.text())
        self.model.set_items(items)
        self._update_empty()
        self._update_stats()
        if select_first and items:
            self.view.setCurrentIndex(self.model.index(0, 0))
            self.view.scrollToTop()
        elif items:
            row = min(self.view.currentIndex().row(), len(items) - 1)
            self.view.setCurrentIndex(self.model.index(max(0, row), 0))

    def _update_empty(self) -> None:
        if self.model.rowCount() == 0:
            kw = self.search.text().strip()
            self.empty.setText("没有匹配的记录" if kw else
                               "剪贴板还是空的\n\n复制文本、图片或文件，都会自动出现在这里")
            self.empty.setGeometry(0, 0, self.view.width(), self.view.height())
            self.empty.raise_()
            self.empty.show()
        else:
            self.empty.hide()

    def _update_stats(self) -> None:
        s = self.store.stats()
        days = int(self.cfg.get("retention_days", 0) or 0)
        parts = [f"共 {s['total']} 条", f"占用 {fmt_size(s['bytes'])}"]
        if days:
            parts.append(f"保留 {days} 天")
        self.lbl_stats.setText("  ·  ".join(parts))

    def toggle_pause(self) -> None:
        paused = not bool(self.cfg.get("pause"))
        self.cfg.set("pause", paused)
        self.btn_pause.setChecked(paused)
        self.btn_pause.setText("已暂停" if paused else "暂停记录")

    # ---------------------------------------------------------------- 窗口
    def show_window(self) -> None:
        fg = clip_win.get_foreground()
        if fg and fg != int(self.winId()):
            self.before_hwnd = fg
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.refresh(select_first=True)
        self._place()
        self.show()
        self.raise_()
        self._shown_at = time.monotonic()
        self._was_active = False
        for d in (0, 120, 300, 600, 900, 1400):
            QTimer.singleShot(d, self._ensure_front)
        self.search.setFocus(Qt.FocusReason.OtherFocusReason)
        # 轻微的由下向上浮入，避免使用窗口透明度（layered 窗口易导致焦点丢失）
        if self._anim:
            self._anim.stop()
        end_pos = self.pos()
        self._anim = QPropertyAnimation(self, b"pos", self)
        self._anim.setDuration(140)
        self._anim.setStartValue(end_pos + QPoint(0, 12))
        self._anim.setEndValue(end_pos)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.move(end_pos + QPoint(0, 12))
        self._anim.start()

    def _ensure_front(self) -> None:
        """从后台呼出时 Windows 不一定给前台权限，这里强制拉到最前。"""
        if not self.isVisible():
            return
        try:
            clip_win.force_foreground(int(self.winId()))
            self.activateWindow()
            self.raise_()
        except Exception:
            pass
        if self.isActiveWindow():
            self._was_active = True
            if not self.search.hasFocus():
                self.search.setFocus(Qt.FocusReason.OtherFocusReason)

    def hide_window(self) -> None:
        if not self.isVisible():
            return
        if self._anim:
            self._anim.stop()
        self.hide()

    def _place(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        w = self.width()
        h = self.height()
        px, py = self.cfg.get("window_x"), self.cfg.get("window_y")
        if isinstance(px, int) and isinstance(py, int):
            # 记住上次手动拖动的位置，但要保证窗口仍落在可见区域
            if (geo.left() - w // 3 < px < geo.right() - w // 3
                    and geo.top() - 40 < py < geo.bottom() - 60):
                self.move(px, py)
                return
        x = geo.center().x() - w // 2
        y = geo.top() + int(geo.height() * 0.10)
        self.move(max(geo.left(), x), max(geo.top(), y))

    def on_user_moved(self) -> None:
        """用户手动拖动后记住位置。"""
        try:
            self.cfg.set("window_x", self.pos().x())
            self.cfg.set("window_y", self.pos().y())
        except Exception:
            pass

    def mousePressEvent(self, e) -> None:
        """点在外层阴影留白也能拖窗口。"""
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_off = QCursor.pos() - self.pos()
            if self._drag_timer is None:
                self._drag_timer = QTimer(self)
                self._drag_timer.setInterval(16)
                self._drag_timer.timeout.connect(self._drag_follow)
            self._drag_timer.start()
        super().mousePressEvent(e)

    def _drag_follow(self) -> None:
        if self._drag_off is None:
            return
        want = QCursor.pos() - self._drag_off
        if want != self.pos():
            self.move(want)

    def mouseMoveEvent(self, e) -> None:
        self._drag_follow()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self._drag_off is not None:
            if self._drag_timer is not None:
                self._drag_timer.stop()
            self._drag_off = None
            self.on_user_moved()
        super().mouseReleaseEvent(e)

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        if not self.cfg.get("hide_on_blur", True):
            return
        QTimer.singleShot(150, self._maybe_hide_on_blur)

    def _maybe_hide_on_blur(self) -> None:
        if not self.isVisible():
            return
        if getattr(self, "_suppress_hide", False):
            return
        # 刚弹出的 1.2 秒内不隐藏，避免首次显示时的焦点抖动导致闪隐
        if time.monotonic() - getattr(self, "_shown_at", 0) < 1.2:
            QTimer.singleShot(300, self._maybe_hide_on_blur)
            return
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return
        if self.isActiveWindow():
            self._was_active = True
            return
        if not getattr(self, "_was_active", False):
            # 还没真正拿到过前台，别因为一次未激活就闪退
            return
        logging.info("失焦自动隐藏")
        self.hide_window()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if hasattr(self, "empty"):
            self.empty.setGeometry(0, 0, self.view.width(), self.view.height())

    # ---------------------------------------------------------------- 键盘
    def keyPressEvent(self, e) -> None:
        key = e.key()
        mods = e.modifiers()
        if key == Qt.Key.Key_Escape:
            if self.search.text():
                self.search.clear()
            else:
                self.hide_window()
            return
        if key == Qt.Key.Key_Delete:
            self.delete_current()
            return
        if key == Qt.Key.Key_P and mods & Qt.KeyboardModifier.ControlModifier:
            self.toggle_pin_current()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.activate_current(paste=not (mods & Qt.KeyboardModifier.ControlModifier))
            return
        super().keyPressEvent(e)

    # ---------------------------------------------------------------- 操作
    def current_item(self) -> dict | None:
        idx = self.view.currentIndex()
        return idx.data(Qt.ItemDataRole.UserRole) if idx.isValid() else None

    def activate_current(self, paste: bool = True) -> None:
        # 回车可能同时经 QLineEdit::returnPressed 与按键事件进来，做防抖
        now = time.monotonic()
        if now - getattr(self, "_last_activate", 0) < 0.3:
            return
        self._last_activate = now
        item = self.current_item()
        logging.info("activate: item=%s paste=%s before_hwnd=%s",
                     (item or {}).get("id"), paste, self.before_hwnd)
        if not item:
            return
        self.copy_to_clipboard(item)
        self.hide_window()
        if paste and self.cfg.get("auto_paste", True) and self.before_hwnd:
            QTimer.singleShot(120, self._do_paste)

    def _do_paste(self) -> None:
        if self.before_hwnd and clip_win.force_foreground(self.before_hwnd):
            def fire():
                logging.info("SendInput=%s", clip_win.send_paste())
            QTimer.singleShot(60, fire)

    def copy_to_clipboard(self, item: dict) -> bool:
        cb = QApplication.clipboard()
        try:
            if item["kind"] == "text":
                cb.setText(item.get("text") or "")
            elif item["kind"] == "image":
                img = QImage(item.get("image") or "")
                if img.isNull():
                    return False
                cb.setImage(img)
            else:
                meta = item.get("meta") or {}
                stored = meta.get("stored") or []
                paths = item.get("paths") or json.loads(item.get("text") or "[]")
                use = [p for p in stored if os.path.exists(p)] if stored else []
                if not use:
                    use = [p for p in paths if os.path.exists(p)]
                if not use:
                    use = paths
                from PySide6.QtCore import QMimeData
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(p) for p in use])
                cb.setMimeData(mime)
            if callable(self.on_self_write):
                self.on_self_write()
            self.lbl_kbd.setText("✓ 已复制")
            QTimer.singleShot(900, lambda: self.lbl_kbd.setText("Enter 粘贴 · Del 删除 · Ctrl+P 固定"))
            return True
        except Exception:
            return False

    def delete_current(self) -> None:
        item = self.current_item()
        if not item:
            return
        row = self.view.currentIndex().row()
        self.store.delete(item["id"])
        self.refresh()
        if self.model.rowCount():
            self.view.setCurrentIndex(self.model.index(min(row, self.model.rowCount() - 1), 0))
        self._update_empty()

    def toggle_pin_current(self) -> None:
        item = self.current_item()
        if not item:
            return
        self.store.set_pinned(item["id"], not item["pinned"])
        keep = item["id"]
        self.refresh()
        r = self.model.row_of(keep)
        if r >= 0:
            self.view.setCurrentIndex(self.model.index(r, 0))

    # ---------------------------------------------------------------- 菜单
    def _show_menu(self, pos: QPoint) -> None:
        idx = self.view.indexAt(pos)
        if idx.isValid():
            self.view.setCurrentIndex(idx)
        item = self.current_item()
        t = self.t
        menu = QMenu(self)
        menu.setStyleSheet(theme.stylesheet(t))

        if item:
            menu.addAction("粘贴到当前窗口", lambda: self.activate_current(paste=True))
            menu.addAction("仅复制到剪贴板", lambda: self.activate_current(paste=False))
            menu.addSeparator()
            menu.addAction("取消固定" if item["pinned"] else "固定到顶部", self.toggle_pin_current)
            menu.addAction("删除", self.delete_current)
            if item["kind"] == "image":
                menu.addAction("用默认看图工具打开",
                               lambda: os.startfile(item.get("image") or ""))
                menu.addAction("在资源管理器中显示",
                               lambda: subprocess.run(["explorer", "/select,", os.path.normpath(item.get("image") or "")]))
            elif item["kind"] == "files":
                paths = item.get("paths") or json.loads(item.get("text") or "[]")
                if paths:
                    menu.addAction("在资源管理器中显示",
                                   lambda: subprocess.run(["explorer", "/select,", os.path.normpath(paths[0])]))
                    menu.addAction("复制文件路径", lambda: QApplication.clipboard().setText("\n".join(paths)))
            else:
                menu.addAction("复制纯文本", lambda: QApplication.clipboard().setText(item.get("text") or ""))
                menu.addAction("转换…", lambda: self.transform_requested.emit(item.get("text") or ""))
            menu.addSeparator()

        menu.addAction("设置…", self.settings_requested.emit)
        menu.addAction("清空历史（保留固定项）", self._clear_history)
        menu.exec(self.view.mapToGlobal(pos))

    def _clear_history(self) -> None:
        s = self.store.stats()
        box = QMessageBox(self)
        box.setWindowTitle("清空历史")
        box.setText(f"将删除 {s['total'] - s['pinned']} 条未固定的记录，确定吗？")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setStyleSheet(theme.stylesheet(self.t))
        if box.exec() == QMessageBox.StandardButton.Yes:
            self.store.clear(keep_pinned=True)
            self.refresh()
