"""列表数据模型、卡片绘制代理、图标/缩略图缓存与常用格式化工具。"""
from __future__ import annotations

import math
import os
import time
from datetime import datetime

from PySide6.QtCore import (QAbstractListModel, QFileInfo, QModelIndex, QRect, QRectF,
                            QSize, Qt)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QIcon, QImage,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QFileIconProvider, QListView,
                               QStyle, QStyledItemDelegate)

from theme import FONT_FAMILY


# ------------------------------------------------------------------ 格式化
def fmt_size(n: int) -> str:
    if not n or n <= 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def fmt_time(ts: int) -> str:
    now = time.time()
    dt = datetime.fromtimestamp(ts)
    today = datetime.now().date()
    delta = now - ts
    if dt.date() == today:
        if delta < 60:
            return "刚刚"
        if delta < 3600:
            return f"{int(delta // 60)} 分钟前"
        return dt.strftime("%H:%M")
    if (today - dt.date()).days == 1:
        return "昨天 " + dt.strftime("%H:%M")
    if (today - dt.date()).days < 7:
        return f"{(today - dt.date()).days} 天前"
    if dt.year == today.year:
        return dt.strftime("%m-%d")
    return dt.strftime("%Y-%m-%d")


# ------------------------------------------------------------------ 图标
_provider: QFileIconProvider | None = None
_ext_cache: dict[str, QPixmap] = {}
_icon_cache: dict[str, QPixmap] = {}
THUMB_CACHE_MAX = 120


def _provider_get() -> QFileIconProvider:
    global _provider
    if _provider is None:
        _provider = QFileIconProvider()
    return _provider


def file_icon(path: str, size: int = 44) -> QPixmap:
    ext = os.path.splitext(path or "")[1].lower() or ".file"
    key = f"{ext}@{size}"
    if key in _ext_cache:
        return _ext_cache[key]
    try:
        if path and os.path.exists(path):
            icon: QIcon = _provider_get().icon(QFileInfo(path))
        else:
            icon = _provider_get().icon(QFileIconProvider.IconType.File)
        pix = icon.pixmap(QSize(size, size))
    except Exception:
        pix = QPixmap()
    _ext_cache[key] = pix
    return pix


def image_thumb(path: str, size: int) -> QPixmap:
    key = f"{path}@{size}"
    if key in _icon_cache:
        return _icon_cache[key]
    pix = QPixmap()
    try:
        if path and os.path.exists(path):
            pix = QPixmap(path)
    except Exception:
        pass
    if len(_icon_cache) > THUMB_CACHE_MAX:
        _icon_cache.clear()
    _icon_cache[key] = pix
    return pix


# ------------------------------------------------------------------ 文本工具
def wrap_elide(text: str, fm: QFontMetrics, width: int, max_lines: int = 2) -> list[str]:
    """按像素宽度手动折行，最后一行加省略号。"""
    if width <= 0:
        return []
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > 400:
        text = text[:400]
    lines: list[str] = []
    for para in text.split("\n"):
        if len(lines) >= max_lines:
            break
        if not para:
            lines.append("")
            continue
        cur = ""
        for ch in para:
            if fm.horizontalAdvance(cur + ch) <= width:
                cur += ch
            else:
                if cur:
                    lines.append(cur)
                cur = ch
                if len(lines) >= max_lines:
                    break
        if len(lines) >= max_lines:
            break
        if cur:
            lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    # 判断是否还有剩余内容
    consumed = sum(len(x) for x in lines)
    if consumed < len(text) and lines:
        last = lines[-1]
        while last and fm.horizontalAdvance(last + "…") > width:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


# ------------------------------------------------------------------ 模型
class ClipItemModel(QAbstractListModel):
    def __init__(self, items: list[dict] | None = None) -> None:
        super().__init__()
        self.items: list[dict] = items or []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.items)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.items):
            return None
        item = self.items[index.row()]
        if role == Qt.UserRole:
            return item
        if role == Qt.ToolTipRole:
            meta = item.get("meta") or {}
            src = meta.get("source") or ""
            ts = datetime.fromtimestamp(item["updated_at"]).strftime("%Y-%m-%d %H:%M:%S")
            body = item.get("text") or ""
            if item["kind"] == "files":
                body = "\n".join(meta.get("orig", []) or [])
            if item["kind"] == "image":
                body = f"图片 {meta.get('w', 0)}×{meta.get('h', 0)}"
            if len(body) > 600:
                body = body[:600] + " …"
            return f"{body}\n\n来源：{src or '未知'}    时间：{ts}"
        return None

    def set_items(self, items: list[dict]) -> None:
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def item_at(self, row: int) -> dict | None:
        if 0 <= row < len(self.items):
            return self.items[row]
        return None

    def row_of(self, item_id: int) -> int:
        for i, it in enumerate(self.items):
            if it["id"] == item_id:
                return i
        return -1


# ------------------------------------------------------------------ 代理
class ClipDelegate(QStyledItemDelegate):
    ROW_H = 80
    ROW_H_IMG = 112

    def __init__(self, tokens: dict, parent=None) -> None:
        super().__init__(parent)
        self.t = tokens

    def sizeHint(self, option, index) -> QSize:
        item = index.data(Qt.UserRole)
        if item and item.get("kind") == "image":
            return QSize(0, self.ROW_H_IMG)
        return QSize(0, self.ROW_H)

    def paint(self, painter: QPainter, option, index) -> None:
        item = index.data(Qt.UserRole)
        if not item:
            return
        t = self.t
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = option.rect.adjusted(8, 4, -8, -4)
        rr = QRectF(r)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        path = QPainterPath()
        path.addRoundedRect(rr, 9, 9)
        if selected:
            painter.fillPath(path, QColor(t["accent_dim"]))
            painter.setPen(Qt.PenStyle.NoPen)
        elif hover:
            painter.fillPath(path, QColor(t["hover"]))
            painter.setPen(Qt.PenStyle.NoPen)
        else:
            painter.fillPath(path, QColor(t["surface"]))
            painter.setPen(QPen(QColor(t["border"]), 1))
            painter.drawPath(path)

        if selected:
            painter.setBrush(QColor(t["accent"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(r.left() + 0.5, r.top() + 10, 3, r.height() - 20), 1.5, 1.5)

        painter.setPen(Qt.PenStyle.NoPen)

        # ---- 左侧图标 ----
        is_img = item["kind"] == "image"
        box_h = 88 if is_img else 44
        irect = QRectF(r.left() + 14, r.center().y() - box_h / 2 + 0.5, box_h, box_h)

        if is_img:
            self._draw_image(painter, irect, item)
        elif item["kind"] == "files":
            paths = item.get("paths") or self._paths(item)
            pix = file_icon(paths[0] if paths else "", 44)
            if not pix.isNull():
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                scaled = pix.scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
                painter.drawPixmap(QRectF(irect.center().x() - scaled.width() / 2,
                                          irect.center().y() - scaled.height() / 2,
                                          scaled.width(), scaled.height()).toRect(), scaled)
            else:
                self._draw_letter(painter, irect, "F")
        else:
            self._draw_letter(painter, irect, "T")

        # ---- 右侧文字 ----
        x = int(irect.right()) + 14
        right_pad = 16
        # 顶部右侧：时间
        time_font = QFont(FONT_FAMILY, 8)
        painter.setFont(time_font)
        painter.setPen(QColor(t["text3"]))
        time_txt = fmt_time(item["updated_at"])
        fm_t = QFontMetrics(time_font)
        tw = fm_t.horizontalAdvance(time_txt)
        painter.drawText(QRect(r.right() - right_pad - tw - 2, r.top() + 10, tw + 4, 16),
                         int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), time_txt)

        text_right = r.right() - right_pad - tw - 8
        if item.get("pinned"):
            star_font = QFont(FONT_FAMILY, 9)
            fm_s = QFontMetrics(star_font)
            painter.setFont(star_font)
            painter.setPen(QColor(t["star"]))
            sw = fm_s.horizontalAdvance("★")
            painter.drawText(QRect(int(text_right) - sw - 6, r.top() + 9, sw + 2, 16),
                             int(Qt.AlignmentFlag.AlignCenter), "★")
            text_right -= (sw + 10)

        width = int(text_right - x)
        title_font = QFont(FONT_FAMILY, 10)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(t["text"]))
        fm = QFontMetrics(title_font)

        lines = self._title_lines(item, fm, width, is_img)
        line_h = fm.lineSpacing()
        y = r.top() + (16 if is_img else 10)
        clip = QRect(x, y, width, line_h * len(lines) + 2)
        painter.setClipRect(clip)
        for ln in lines:
            painter.drawText(QRect(x, y, width, line_h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), ln)
            y += line_h
        painter.setClipping(False)

        sub_font = QFont(FONT_FAMILY, 8)
        painter.setFont(sub_font)
        painter.setPen(QColor(t["text3"]))
        fm2 = QFontMetrics(sub_font)
        sub = self._subtitle(item)
        sub = fm2.elidedText(sub, Qt.TextElideMode.ElideRight, max(10, width))
        sub_y = y + 1
        if sub_y + 16 > r.bottom() - 4:
            sub_y = int(r.bottom()) - 20
        painter.drawText(QRect(x, sub_y, width, 16),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), sub)

        painter.restore()

    # ---- 子绘制 ----
    def _draw_letter(self, painter: QPainter, rect: QRectF, letter: str) -> None:
        t = self.t
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t["surface2"]))
        painter.drawRoundedRect(rect, 9, 9)
        f = QFont(FONT_FAMILY, 13)
        f.setWeight(QFont.Weight.Bold)
        painter.setFont(f)
        painter.setPen(QColor(t["accent"]))
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), letter)

    def _draw_image(self, painter: QPainter, rect: QRectF, item: dict) -> None:
        pix = image_thumb(item.get("thumb") or item.get("image") or "", 200)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.t["surface2"]))
        painter.drawRoundedRect(rect, 7, 7)
        if pix.isNull():
            painter.setPen(QColor(self.t["text3"]))
            painter.setFont(QFont(FONT_FAMILY, 8))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "图片")
            return
        path = QPainterPath()
        path.addRoundedRect(rect, 7, 7)
        painter.save()
        painter.setClipPath(path)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # 完整显示不裁切，长截图也能看到全貌
        inner = rect.adjusted(2, 2, -2, -2)
        scaled = pix.scaled(int(inner.width()), int(inner.height()),
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        target = QRectF(inner.center().x() - scaled.width() / 2,
                        inner.center().y() - scaled.height() / 2,
                        scaled.width(), scaled.height())
        painter.drawPixmap(target.toRect(), scaled)
        painter.restore()
        painter.setPen(QPen(QColor(self.t["border"]), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    def _paths(self, item: dict) -> list[str]:
        try:
            import json
            return json.loads(item.get("text") or "[]")
        except Exception:
            return []

    def _title_lines(self, item: dict, fm: QFontMetrics, width: int, is_img: bool) -> list[str]:
        if item["kind"] == "text":
            return wrap_elide(item.get("text") or "", fm, width, 2) or [""]
        if item["kind"] == "files":
            paths = item.get("paths") or self._paths(item)
            if len(paths) == 1:
                return [os.path.basename(paths[0]) or paths[0]]
            first = os.path.basename(paths[0]) if paths else "文件"
            return [f"{first} 等 {len(paths)} 个文件"]
        meta = item.get("meta") or {}
        w, h = meta.get("w", 0), meta.get("h", 0)
        return [f"图片  {w}×{h}" if w else "图片"]

    def _subtitle(self, item: dict) -> str:
        meta = item.get("meta") or {}
        src = meta.get("source") or ""
        parts = []
        if item["kind"] == "text":
            chars = meta.get("chars") or len(item.get("text") or "")
            parts.append(f"{chars} 字符")
            lines = meta.get("lines") or 0
            if lines > 1:
                parts.append(f"{lines} 行")
        elif item["kind"] == "image":
            parts.append(fmt_size(item.get("size") or 0))
        else:
            paths = item.get("paths") or self._paths(item)
            if len(paths) > 1:
                parts.append(f"{len(paths)} 个项目")
            ext = os.path.splitext(paths[0])[1].lstrip(".").upper() if paths else ""
            if ext:
                parts.append(ext)
            parts.append(fmt_size(item.get("size") or 0))
            folder = os.path.dirname(paths[0]) if paths else ""
            if folder:
                tail = "\\".join([p for p in folder.split(os.sep) if p][-2:])
                parts.append(tail)
        if src:
            parts.append(src)
        return "  ·  ".join([p for p in parts if p])


def fm_short_path(p: str, max_len: int = 42) -> str:
    if len(p) <= max_len:
        return p
    return p[: max_len // 2 - 2] + "…" + p[-(max_len // 2 - 1):]


def make_list_view(tokens: dict) -> tuple[QListView, ClipItemModel, ClipDelegate]:
    view = QListView()
    view.setFrameShape(QListView.Shape.NoFrame)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setUniformItemSizes(False)
    view.setSpacing(0)
    view.setMouseTracking(True)
    view.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
    view.setResizeMode(QListView.ResizeMode.Adjust)
    model = ClipItemModel()
    view.setModel(model)
    delegate = ClipDelegate(tokens, view)
    view.setItemDelegate(delegate)
    return view, model, delegate
