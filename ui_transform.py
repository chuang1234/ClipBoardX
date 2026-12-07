"""文本转换对话框：对当前选中/剪贴板文本做 JSON、编码、时间、整理类转换。"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPlainTextEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

import theme
import transform

MAX_PREVIEW = 120_000


class TransformDialog(QDialog):
    def __init__(self, text: str, tokens: dict,
                 on_copy: Callable[[str], None] | None = None,
                 on_save: Callable[[str], None] | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        self._src = text or ""
        self._last = ""
        self.t = tokens
        self.on_copy = on_copy
        self.on_save = on_save
        self._btns: dict[str, QPushButton] = {}

        self.setWindowTitle("文本转换")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setStyleSheet(theme.stylesheet(tokens))
        self._build()
        self._fill()
        geo = QApplication.primaryScreen().availableGeometry()
        self.resize(800, max(560, min(780, int(geo.height() * 0.80))))
        self.setMinimumSize(720, 520)

    # ---------------------------------------------------------------- 构建
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("文本转换")
        f = QFont(theme.FONT_FAMILY, 12)
        f.setWeight(QFont.Weight.DemiBold)
        title.setFont(f)
        self.lbl_reco = QLabel("")
        self.lbl_reco.setObjectName("Hint")
        head.addWidget(title)
        head.addWidget(self.lbl_reco, 1)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)

        # 左：分组按钮（内容比窗口高时可滚动）
        left = QWidget()
        lg = QVBoxLayout(left)
        lg.setContentsMargins(0, 0, 6, 0)
        lg.setSpacing(8)
        for group in transform.GROUPS:
            cap = QLabel(group)
            cap.setObjectName("SectionTitle")
            lg.addWidget(cap)
            grid = QGridLayout()
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(6)
            items = [c for c in transform.CONVERSIONS if c.group == group]
            for i, conv in enumerate(items):
                btn = QPushButton(conv.label)
                btn.setObjectName("ConvBtn")
                btn.setToolTip(conv.tip)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setMinimumHeight(30)
                btn.clicked.connect(lambda _=False, k=conv.key: self.run(k))
                grid.addWidget(btn, i // 2, i % 2)
                self._btns[conv.key] = btn
            lg.addLayout(grid)
        lg.addStretch(1)

        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFixedWidth(302)
        scroller.setFrameShape(QFrame.Shape.NoFrame)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroller.setWidget(left)
        body.addWidget(scroller)

        # 右：原文 + 结果
        right = QWidget()
        rg = QVBoxLayout(right)
        rg.setContentsMargins(0, 0, 0, 0)
        rg.setSpacing(5)

        self.lbl_src = QLabel("原文")
        self.lbl_src.setObjectName("Hint")
        self.src = QPlainTextEdit()
        self.src.setReadOnly(True)
        self.src.setFont(QFont("Consolas", 9))
        self.src.setMinimumHeight(120)
        self.src.setMaximumHeight(260)

        self.lbl_out = QLabel("结果")
        self.lbl_out.setObjectName("Hint")
        self.out = QPlainTextEdit()
        self.out.setFont(QFont("Consolas", 9))
        self.out.setMinimumHeight(150)
        self.out.setPlaceholderText("在上面选一个转换，结果会出现在这里，也可以直接改")

        rg.addWidget(self.lbl_src)
        rg.addWidget(self.src, 5)
        rg.addWidget(self.lbl_out)
        rg.addWidget(self.out, 6)
        body.addWidget(right, 1)
        root.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("Hint")
        foot.addWidget(self.lbl_status, 1)

        self.btn_save = QPushButton("存为新记录")
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self._save)
        self.btn_copy = QPushButton("复制结果")
        self.btn_copy.setObjectName("Primary")
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.clicked.connect(self._copy)
        btn_close = QPushButton("关闭")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.reject)

        foot.addWidget(self.btn_save)
        foot.addWidget(self.btn_copy)
        foot.addWidget(btn_close)
        root.addLayout(foot)

        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._copy)

    # ---------------------------------------------------------------- 数据
    def _fill(self) -> None:
        shown = self._src
        note = ""
        if len(shown) > MAX_PREVIEW:
            shown = shown[:MAX_PREVIEW]
            note = f"（原文过长，界面只显示前 {MAX_PREVIEW} 字符，转换仍按全文进行）"
        self.src.setPlainText(shown)
        self.lbl_src.setText(f"原文 · {len(self._src)} 字符{note}")

        hints = transform.identify(self._src)
        for key, btn in self._btns.items():
            hint = key in hints
            btn.setObjectName("ConvBtnHint" if hint else "ConvBtn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if hints:
            names = "、".join(transform.BY_KEY[k].label for k in hints)
            self.lbl_reco.setText(f"已根据内容推荐：{names}（描边按钮）")
        else:
            self.lbl_reco.setText("未识别到明显结构，可手动选择左侧任一转换")

        self.lbl_status.setText("选一个转换试试，支持连续改结果后再复制")

    def current_text(self) -> str:
        return self.out.toPlainText()

    # ---------------------------------------------------------------- 动作
    def run(self, key: str) -> None:
        if not self._src.strip():
            self._warn("原文是空的，没有可转换的内容")
            return
        try:
            res = transform.apply(key, self._src)
        except ValueError as e:
            self._warn(str(e))
            return
        except Exception as e:  # 兜底，避免对话框直接崩
            self._warn(f"转换失败：{e}")
            return
        self.out.setPlainText(res)
        self._last = res
        conv = transform.BY_KEY[key]
        delta = len(res) - len(self._src)
        sign = "+" if delta > 0 else ""
        self.lbl_status.setStyleSheet(f"color: {self.t['text3']};")
        self.lbl_status.setText(
            f"{conv.label}：{len(self._src)} → {len(res)} 字符（{sign}{delta}）")

    def _warn(self, msg: str) -> None:
        self.lbl_status.setStyleSheet(f"color: {self.t['danger']};")
        self.lbl_status.setText(f"✗ {msg}")

    def _copy(self) -> None:
        txt = self.current_text()
        if not txt.strip():
            self._warn("结果为空，先选一个转换")
            return
        if self.on_copy:
            self.on_copy(txt)
        else:
            QGuiApplication.clipboard().setText(txt)
        self.lbl_status.setStyleSheet(f"color: {self.t['ok']};")
        self.lbl_status.setText("✓ 已复制到剪贴板，并记入历史")

    def _save(self) -> None:
        txt = self.current_text()
        if not txt.strip():
            self._warn("结果为空，先选一个转换")
            return
        if self.on_save:
            self.on_save(txt)
            self.lbl_status.setStyleSheet(f"color: {self.t['ok']};")
            self.lbl_status.setText("✓ 已存为新记录（未改动剪贴板）")
        else:
            self._warn("当前环境不支持保存")
