"""核心功能自检：剪贴板读取（文本/图片/文件）+ 存储/去重/清理。

运行：python test_core.py
"""
import os
import sys
import tempfile
import time

tmp = tempfile.mkdtemp(prefix="cbx_test_")
os.environ["LOCALAPPDATA"] = tmp

from PySide6.QtCore import QMimeData, QUrl, Qt
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication

app = QApplication([])

import clip_win
import config
import store as store_mod

fail = 0


def check(name, cond, extra=""):
    global fail
    print(("PASS " if cond else "FAIL ") + name + ("  " + extra if extra else ""))
    if not cond:
        fail += 1


def pump(ms=400):
    """替代 sleep：真实程序里是事件循环在跑，剪贴板延迟渲染依赖消息处理。"""
    t0 = time.time()
    while (time.time() - t0) * 1000 < ms:
        app.processEvents()
        time.sleep(0.02)


print("数据目录:", config.data_dir())

# ---------------------------------------------------------------- 文本
cb = app.clipboard()
cb.setText("ClipBoardX 中文测试 #1234")
pump(500)
c = clip_win.read_clipboard()
check("读取文本", c.kind == "text" and "中文测试" in c.text, repr(c))

# ---------------------------------------------------------------- 文件
mime = QMimeData()
mime.setUrls([QUrl.fromLocalFile(r"C:\Windows\notepad.exe"),
              QUrl.fromLocalFile(r"C:\Windows\system32\calc.exe")])
cb.setMimeData(mime)
pump(500)
c = clip_win.read_clipboard()
check("读取文件", c.kind == "files" and len(c.paths) == 2, repr(c.paths))

# ---------------------------------------------------------------- 图片
img = QImage(320, 180, QImage.Format.Format_ARGB32)
img.fill(QColor("#4CC2FF"))
cb.setImage(img)
pump(500)
c = clip_win.read_clipboard()
check("读取图片", c.kind == "image" and len(c.image_bytes) > 100, f"{len(c.image_bytes)} bytes")

# ---------------------------------------------------------------- 存储
st = store_mod.Store(config.Config())

st.add_text("第一段文本 hello", "test")
st.add_text("https://example.com/page?id=42", "test")
st.add_text("第一段文本 hello", "test")  # 重复
n = len(st.list_items("text"))
check("文本去重", n == 2, f"共 {n} 条")

st.add_image(c.image_bytes, "test")
items = st.list_items("image")
check("图片落盘", len(items) == 1 and os.path.exists(items[0]["image"])
      and os.path.exists(items[0]["thumb"]), items[0]["image"] if items else "")

st.add_files([r"C:\Windows\notepad.exe"], "test")
check("文件引用", len(st.list_items("files")) == 1)

check("关键词搜索", len(st.list_items("all", "example.com")) == 1)

it = st.list_items("text")[0]
st.set_pinned(it["id"], True)
rows = st.list_items("all")
check("置顶排序", rows[0]["pinned"] is True)

stats = st.stats()
check("统计", stats["total"] == 4, str(stats))

# ---------------------------------------------------------------- 清理
import sqlite3
st.conn.execute("UPDATE items SET updated_at=? WHERE pinned=0", (int(time.time()) - 400 * 86400,))
st.conn.commit()
cfg = config.Config()
cfg.set("retention_days", 365)
removed = st.cleanup()
check("按天清理(保留置顶)", removed == 3, f"removed={removed}")
check("清理后仅剩置顶", len(st.list_items("all")) == 1)

st.clear(keep_pinned=False)
check("清空", len(st.list_items("all")) == 0)

# ---------------------------------------------------------------- 热键解析
from clip_win import parse_hotkey
check("热键解析 win+shift+v", parse_hotkey("win+shift+v") == (0x8 | 0x4, 0x56))
check("热键解析 Ctrl+Alt+P", parse_hotkey("ctrl+alt+p") == (0x2 | 0x1, 0x50))

print("\n失败项:", fail)
sys.exit(1 if fail else 0)

