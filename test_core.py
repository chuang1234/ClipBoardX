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

# ------------------------------------------------------- DIB 行序（防上下翻转）
# 构造 3x2：第 0 行红、第 1 行蓝，分别以 bottom-up（biHeight=+2）和 top-down（-2）编码，
# 解码后左上角都必须是红，否则说明 orientation 参数传反了（曾经就是这里把截图翻了个面）。
import io  # noqa: E402
import struct  # noqa: E402

from PIL import Image  # noqa: E402


def _make_dib(top_down: bool) -> bytes:
    w, h = 3, 2
    red, blue = (255, 0, 0), (0, 0, 255)
    rows = [red, red, red, blue, blue, blue]
    if not top_down:
        rows = [blue, blue, blue, red, red, red]
    hdr = struct.pack("<IiiHHIIiiII", 40, w, -h if top_down else h, 1, 24, 0, w * h * 3, 0, 0, 0, 0)
    body = b""
    for y in range(h):
        line = b"".join(bytes((b, g, r)) for r, g, b in rows[y * 3:(y + 1) * 3])
        body += line + b"\x00" * ((4 - len(line) % 4) % 4)
    return hdr + body


for label, td in (("bottom-up", False), ("top-down", True)):
    im = Image.open(io.BytesIO(clip_win._dib_to_png(_make_dib(td)))).convert("RGB")
    check(f"DIB {label} 不翻转", im.getpixel((0, 0)) == (255, 0, 0)
          and im.getpixel((0, 1)) == (0, 0, 255), str(im.getpixel((0, 0))))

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

