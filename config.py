"""配置与数据目录管理。

数据目录默认：%LOCALAPPDATA%\\ClipBoardX
便携模式：若程序(exe 或项目根)目录下存在 portable.txt，则数据目录改为该目录下的 data\\
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_NAME = "ClipBoardX"
APP_TITLE = "ClipBoardX 剪贴板"
APP_VERSION = "1.0.4"

DEFAULTS: dict = {
    "hotkey": "win+shift+v",      # 呼出热键
    "retention_days": 30,          # 保留天数（0 = 不按天清理）
    "max_items": 1000,             # 最大条数（0 = 不限）
    "auto_paste": True,            # 选中后自动粘贴到原窗口
    "hide_on_blur": True,          # 失焦自动隐藏
    "auto_start": False,           # 开机自启
    "theme": "dark",               # dark / light
    "pause": False,                # 暂停记录
    "max_text_kb": 4096,           # 单条文本上限(KB)
    "copy_temp_file": True,        # 临时目录中的文件也另存一份
    "window_w": 680,
    "window_h": 620,
    "window_x": None,              # 上次手动拖动的位置（None = 自动居中）
    "window_y": None,
    "last_start_source": "",       # manual / autostart（上次启动来源）
    "last_start_boot_seconds": -1,  # 上次启动距开机多少秒
    "last_start_at": "",           # 上次启动时间
}


def app_root() -> Path:
    """程序自身所在目录（打包后为 exe 目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    portable_flag = app_root() / "portable.txt"
    if portable_flag.exists():
        p = app_root() / "data"
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        p = Path(base) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def images_dir() -> Path:
    p = data_dir() / "images"
    p.mkdir(parents=True, exist_ok=True)
    return p


class Config:
    def __init__(self) -> None:
        self.path = data_dir() / "config.json"
        self.data = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            if self.path.exists():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                for k, v in raw.items():
                    if k in DEFAULTS:
                        self.data[k] = v
        except Exception:
            pass

    def save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except Exception:
            pass

    def get(self, key: str, default=None):
        return self.data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value) -> None:
        self.data[key] = value
        self.save()
