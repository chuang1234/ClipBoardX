"""设置窗口。"""
from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QKeySequence
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout,
                               QKeySequenceEdit, QLabel, QMessageBox, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

import clip_win
import config
import theme
from theme import FONT_FAMILY


def seq_from_spec(spec: str) -> QKeySequence:
    mods = {"win": "Meta", "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt"}
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    out = []
    for p in parts[:-1]:
        if p.lower() in mods:
            out.append(mods[p.lower()])
    if parts:
        key = parts[-1]
        out.append(key.upper() if len(key) == 1 else key.capitalize())
    return QKeySequence("+".join(out))


def spec_from_seq(seq: QKeySequence) -> str:
    s = seq.toString(QKeySequence.SequenceFormat.PortableText)
    if not s:
        return ""
    mods = {"meta": "win", "win": "win", "ctrl": "ctrl", "shift": "shift", "alt": "alt"}
    parts = [p.strip() for p in s.split("+") if p.strip()]
    out = []
    for p in parts[:-1]:
        out.append(mods.get(p.lower(), p.lower()))
    if parts:
        out.append(parts[-1].lower())
    return "+".join(out)


class SettingsDialog(QDialog):
    saved = Signal()

    def __init__(self, cfg: config.Config, store=None, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.store = store
        self.t = theme.get(cfg.get("theme", "dark"))
        self.setWindowTitle("ClipBoardX 设置")
        self.setStyleSheet(theme.stylesheet(self.t))
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(480)
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(12)

        title = QLabel("设置")
        title.setFont(QFont(FONT_FAMILY, 13, QFont.Weight.Bold))
        lay.addWidget(title)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        # 热键
        hot_box = QWidget()
        hb = QHBoxLayout(hot_box)
        hb.setContentsMargins(0, 0, 0, 0)
        hb.setSpacing(8)
        self.hotkey_edit = QKeySequenceEdit(seq_from_spec(self.cfg.get("hotkey")))
        self.hotkey_edit.setClearButtonEnabled(False)
        hb.addWidget(self.hotkey_edit, 1)
        self.btn_probe = QPushButton("测试")
        self.btn_probe.clicked.connect(self._probe)
        hb.addWidget(self.btn_probe)
        form.addRow("呼出快捷键", hot_box)

        self.lbl_probe = QLabel("组合键需包含至少一个修饰键；建议 Win+Shift+V")
        self.lbl_probe.setObjectName("Hint")
        form.addRow("", self.lbl_probe)

        self.sp_days = QSpinBox()
        self.sp_days.setRange(0, 3650)
        self.sp_days.setSuffix(" 天")
        self.sp_days.setSpecialValueText("不按天清理")
        self.sp_days.setValue(int(self.cfg.get("retention_days", 30)))
        form.addRow("保留天数", self.sp_days)

        self.sp_max = QSpinBox()
        self.sp_max.setRange(0, 200000)
        self.sp_max.setSuffix(" 条")
        self.sp_max.setSingleStep(100)
        self.sp_max.setSpecialValueText("不限条数")
        self.sp_max.setValue(int(self.cfg.get("max_items", 1000)))
        form.addRow("最多保留", self.sp_max)

        self.sp_text = QSpinBox()
        self.sp_text.setRange(64, 10240)
        self.sp_text.setSuffix(" KB")
        self.sp_text.setSingleStep(256)
        self.sp_text.setValue(int(self.cfg.get("max_text_kb", 4096)))
        form.addRow("单条文本上限", self.sp_text)

        self.cb_paste = QCheckBox("选中后自动粘贴到原窗口")
        self.cb_paste.setChecked(bool(self.cfg.get("auto_paste", True)))
        form.addRow("", self.cb_paste)

        self.cb_blur = QCheckBox("窗口失去焦点时自动隐藏")
        self.cb_blur.setChecked(bool(self.cfg.get("hide_on_blur", True)))
        form.addRow("", self.cb_blur)

        self.cb_temp = QCheckBox("临时目录中的文件额外复制一份（防止重启后失效）")
        self.cb_temp.setChecked(bool(self.cfg.get("copy_temp_file", True)))
        form.addRow("", self.cb_temp)

        self.cb_start = QCheckBox("开机自动启动（写注册表，免管理员）")
        self.cb_start.setChecked(clip_win.is_auto_start())
        form.addRow("", self.cb_start)

        task_row = QHBoxLayout()
        task_row.setSpacing(8)
        self.btn_task = QPushButton("安装")
        self.btn_task.clicked.connect(self._toggle_task)
        self.lbl_task = QLabel("")
        self.lbl_task.setObjectName("Hint")
        self.lbl_task.setWordWrap(True)
        task_row.addWidget(self.btn_task, 0)
        task_row.addWidget(self.lbl_task, 1)
        form.addRow("登录优先启动", task_row)

        self.cmb_theme = QComboBox()
        self.cmb_theme.addItems(["深色", "浅色"])
        self.cmb_theme.setCurrentIndex(1 if str(self.cfg.get("theme")) == "light" else 0)
        form.addRow("界面主题", self.cmb_theme)

        lay.addLayout(form)

        info_text = f"数据目录：{config.data_dir()}"
        try:
            last_at = str(self.cfg.get("last_start_at") or "")
            if last_at:
                secs = float(self.cfg.get("last_start_boot_seconds") or -1)
                src = "开机自启" if str(self.cfg.get("last_start_source")) == "autostart" else "手动启动"
                info_text += (f"\n上次启动：{last_at}，开机后 {max(secs, 0):.0f} 秒（{src}）")
        except Exception:
            pass
        info = QLabel(info_text)
        info.setObjectName("Hint")
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(info)

        row = QHBoxLayout()
        row.setSpacing(8)
        b_open = QPushButton("打开数据目录")
        b_open.clicked.connect(lambda: subprocess.run(["explorer", str(config.data_dir())]))
        b_clean = QPushButton("立即清理旧记录")
        b_clean.clicked.connect(self._clean_now)
        row.addWidget(b_open)
        row.addWidget(b_clean)
        row.addStretch(1)
        lay.addLayout(row)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)
        lay.addStretch(1)
        self.adjustSize()
        self._refresh_task_state()

    # ------------------------------------------------------------ 登录计划任务
    def _refresh_task_state(self) -> None:
        try:
            installed = clip_win.task_installed()
        except Exception:
            installed = False
        if installed:
            self.btn_task.setText("移除")
            self.lbl_task.setText("已启用：登录后约 8 秒启动；注册表 Run 保留作兜底")
            self.lbl_task.setStyleSheet(f"color:{self.t['ok']}")
            self.cb_start.setChecked(True)
        else:
            self.btn_task.setText("安装")
            self.lbl_task.setText("未启用。仅用注册表 Run 时，本机实测要等登录后约 3 分钟才起来")
            self.lbl_task.setStyleSheet("")

    def _toggle_task(self) -> None:
        if clip_win.task_installed():
            ok, msg = clip_win.remove_logon_task()
            if not ok and clip_win.run_elevated("--remove-task"):
                msg = "已请求管理员权限，请在弹出窗口确认后生效"
        else:
            ok, msg = clip_win.install_logon_task()
            if ok:
                clip_win.set_auto_start(True)
            elif clip_win.run_elevated("--install-task"):
                msg = "直接创建被拒绝，已请求管理员权限，请确认后生效"
        self.lbl_task.setText(msg)
        self.lbl_task.setStyleSheet("")
        QTimer.singleShot(2500, self._refresh_task_state)
        QTimer.singleShot(6000, self._refresh_task_state)

    def _probe(self) -> None:
        spec = spec_from_seq(self.hotkey_edit.keySequence())
        if not spec or "+" not in spec:
            self.lbl_probe.setText("请录制一个带修饰键的组合")
            self.lbl_probe.setStyleSheet(f"color:{self.t['danger']}")
            return
        mgr = clip_win.HotkeyManager()
        if mgr.probe(spec):
            self.lbl_probe.setText(f"{spec} 可用")
            self.lbl_probe.setStyleSheet(f"color:{self.t['ok']}")
        else:
            self.lbl_probe.setText(f"{spec} 已被其他程序占用")
            self.lbl_probe.setStyleSheet(f"color:{self.t['danger']}")

    def _clean_now(self) -> None:
        self.cfg.set("retention_days", self.sp_days.value())
        self.cfg.set("max_items", self.sp_max.value())
        removed = self._store_cleanup()
        self.lbl_probe.setText(f"已清理 {removed} 条记录")
        self.lbl_probe.setStyleSheet(f"color:{self.t['ok']}")

    def _store_cleanup(self) -> int:
        if self.store is not None:
            return self.store.cleanup()
        import store as store_mod
        return store_mod.Store(self.cfg).cleanup()

    def _save(self) -> None:
        spec = spec_from_seq(self.hotkey_edit.keySequence())
        if spec and "+" in spec:
            self.cfg.set("hotkey", spec)
        self.cfg.set("retention_days", self.sp_days.value())
        self.cfg.set("max_items", self.sp_max.value())
        self.cfg.set("max_text_kb", self.sp_text.value())
        self.cfg.set("auto_paste", self.cb_paste.isChecked())
        self.cfg.set("hide_on_blur", self.cb_blur.isChecked())
        self.cfg.set("copy_temp_file", self.cb_temp.isChecked())
        self.cfg.set("theme", "light" if self.cmb_theme.currentIndex() == 1 else "dark")
        ok, msg = clip_win.set_auto_start(self.cb_start.isChecked())
        if not ok:
            QMessageBox.warning(self, "开机自启", msg)
            return
        self.cfg.set("auto_start", self.cb_start.isChecked())
        self.saved.emit()
        self.accept()
