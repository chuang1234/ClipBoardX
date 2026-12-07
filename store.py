"""数据存储：SQLite 索引 + 图片/临时文件落盘 + 定期清理。

设计要点
- 文本：全文入库
- 图片：一律另存为本地 PNG（含缩略图），保证重启/源程序退出后仍可用
- 文件：默认只存路径引用；但位于临时目录（截图、下载缓存等易失路径）的文件会额外复制一份
- 去重：按内容 hash，同一条再次出现只更新时间并浮到顶部
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import time
from pathlib import Path

from PIL import Image

import config

THUMB_MAX = 360


def _now() -> int:
    return int(time.time())


def _is_temp_path(p: str) -> bool:
    """判断路径是否位于容易失效的临时目录（截图、下载缓存、WPS 云缓存等）。"""
    try:
        cand = str(Path(p).resolve()).replace("/", "\\").lower()
    except Exception:
        cand = p.replace("/", "\\").lower()
    roots = []
    for env in ("TEMP", "TMP"):
        v = os.environ.get(env)
        if v:
            roots.append(v.replace("/", "\\").lower().rstrip("\\"))
    for r in roots:
        if r and cand.startswith(r + "\\"):
            return True
    for kw in ("\\temp\\", "\\tmp\\", "\\cache\\", "appdata\\local\\temp", "wps cloud files", "\\$recycle"):
        if kw in cand:
            return True
    return False


class Store:
    def __init__(self, cfg: config.Config | None = None) -> None:
        self.cfg = cfg or config.Config()
        self.dir = config.data_dir()
        self.db_path = self.dir / "clipboard.db"
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    # ---------------------------------------------------------------- schema
    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS items (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                kind       TEXT    NOT NULL,
                hash       TEXT    NOT NULL,
                text       TEXT,
                image      TEXT,
                thumb      TEXT,
                meta       TEXT,
                size       INTEGER NOT NULL DEFAULT 0,
                pinned     INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_items_hash ON items(hash);
            CREATE INDEX IF NOT EXISTS idx_items_updated ON items(updated_at DESC);
            """
        )
        self.conn.commit()

    # ------------------------------------------------------------- 路径工具
    def abs_path(self, rel: str | None) -> str:
        if not rel:
            return ""
        return str(self.dir / rel)

    def _rel(self, p: Path) -> str:
        return str(p.relative_to(self.dir)).replace("\\", "/")

    # ----------------------------------------------------------------- 写入
    def _hash(self, *parts: str) -> str:
        h = hashlib.sha1()
        for p in parts:
            h.update(p.encode("utf-8", "ignore"))
        return h.hexdigest()

    def _upsert(self, kind: str, h: str, text: str | None, image: str | None,
                thumb: str | None, meta: dict, size: int) -> int:
        now = _now()
        row = self.conn.execute("SELECT id FROM items WHERE hash=?", (h,)).fetchone()
        if row:
            self.conn.execute(
                "UPDATE items SET updated_at=?, size=?, meta=? WHERE id=?",
                (now, size, json.dumps(meta, ensure_ascii=False), row["id"]),
            )
            self.conn.commit()
            return row["id"]
        cur = self.conn.execute(
            "INSERT INTO items(kind,hash,text,image,thumb,meta,size,pinned,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,0,?,?)",
            (kind, h, text, image, thumb, json.dumps(meta, ensure_ascii=False), size, now, now),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def add_text(self, text: str, source: str = "") -> int:
        if not text or text.strip() == "":
            # 纯空白也保留，但避免大量 \n
            if len(text) > 2000:
                text = text[:2000]
        limit = int(self.cfg.get("max_text_kb", 4096)) * 1024
        if len(text.encode("utf-8", "ignore")) > limit:
            text = text[: limit // 2] + "\n…（内容过长，已截断）"
        h = self._hash("text", text.strip())
        meta = {"source": source, "chars": len(text), "lines": text.count("\n") + 1}
        return self._upsert("text", h, text, None, None, meta, len(text.encode("utf-8", "ignore")))

    def _normalize_image(self, png_bytes: bytes) -> bytes:
        """防止超巨幅图片撑爆磁盘/内存。"""
        try:
            im = Image.open(io.BytesIO(png_bytes))
            if max(im.size) > 6000 or len(png_bytes) > 16 * 1024 * 1024:
                im.thumbnail((3840, 3840), Image.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, "PNG", optimize=True)
                return buf.getvalue()
        except Exception:
            pass
        return png_bytes

    def add_image(self, png_bytes: bytes, source: str = "", note: str = "") -> int:
        """保存图片：原图 PNG 落盘 + 生成缩略图。超大图先等比缩到 3840 内。"""
        png_bytes = self._normalize_image(png_bytes)
        h = self._hash("image", hashlib.sha1(png_bytes).hexdigest())
        sub = config.images_dir() / h[:2]
        sub.mkdir(parents=True, exist_ok=True)
        full = sub / f"{h}.png"
        thumb = sub / f"{h}_t.png"
        if not full.exists():
            full.write_bytes(png_bytes)
        w = hgt = 0
        try:
            im = Image.open(io.BytesIO(png_bytes))
            w, hgt = im.size
            if not thumb.exists():
                im2 = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                im2.thumbnail((THUMB_MAX, THUMB_MAX), Image.LANCZOS)
                im2.save(thumb, "PNG", optimize=True)
        except Exception:
            pass
        meta = {"source": source, "w": w, "h": hgt, "note": note}
        return self._upsert("image", h, None, self._rel(full), self._rel(thumb), meta, full.stat().st_size if full.exists() else len(png_bytes))

    def add_files(self, paths: list[str], source: str = "") -> int:
        paths = [p for p in paths if p]
        if not paths:
            raise ValueError("empty paths")
        h = self._hash("files", "\x1f".join(sorted(paths)))
        stored: list[str] = []
        if self.cfg.get("copy_temp_file", True):
            for p in paths:
                if _is_temp_path(p) and os.path.isfile(p):
                    try:
                        d = self.dir / "files" / h[:2] / h
                        d.mkdir(parents=True, exist_ok=True)
                        dst = d / Path(p).name
                        if not dst.exists():
                            shutil.copy2(p, dst)
                        stored.append(str(dst))
                    except Exception:
                        stored.append(p)
                else:
                    stored.append(p)
        size = 0
        for p in paths:
            try:
                size += os.path.getsize(p) if os.path.isfile(p) else 0
            except Exception:
                pass
        meta = {"source": source, "count": len(paths), "stored": stored}
        return self._upsert("files", h, json.dumps(paths, ensure_ascii=False), None, None, meta, size)

    # ----------------------------------------------------------------- 查询
    def _row(self, r: sqlite3.Row) -> dict:
        try:
            meta = json.loads(r["meta"] or "{}")
        except Exception:
            meta = {}
        return {
            "id": r["id"],
            "kind": r["kind"],
            "text": r["text"] or "",
            "image": self.abs_path(r["image"]),
            "thumb": self.abs_path(r["thumb"]),
            "meta": meta,
            "size": r["size"],
            "pinned": bool(r["pinned"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }

    def list_items(self, kind: str = "all", keyword: str = "", limit: int = 2000) -> list[dict]:
        where, args = [], []
        if kind and kind != "all":
            where.append("kind=?")
            args.append(kind)
        if keyword.strip():
            kw = keyword.strip().lower()
            where.append("(lower(COALESCE(text,'')) LIKE ? OR lower(COALESCE(meta,'')) LIKE ?)")
            args.extend([f"%{kw}%", f"%{kw}%"])
        sql = "SELECT * FROM items"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY pinned DESC, updated_at DESC LIMIT ?"
        args.append(limit)
        return [self._row(r) for r in self.conn.execute(sql, args).fetchall()]

    def get(self, item_id: int) -> dict | None:
        r = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        return self._row(r) if r else None

    def set_pinned(self, item_id: int, pinned: bool) -> None:
        self.conn.execute("UPDATE items SET pinned=? WHERE id=?", (1 if pinned else 0, item_id))
        self.conn.commit()

    def touch(self, item_id: int) -> None:
        self.conn.execute("UPDATE items SET updated_at=? WHERE id=?", (_now(), item_id))
        self.conn.commit()

    # ----------------------------------------------------------------- 删除
    def delete(self, item_id: int) -> None:
        r = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        if not r:
            return
        for rel in (r["image"], r["thumb"]):
            if rel:
                try:
                    Path(self.abs_path(rel)).unlink(missing_ok=True)
                except Exception:
                    pass
        try:
            meta = json.loads(r["meta"] or "{}")
            for p in meta.get("stored", []):
                if str(self.dir) in p:
                    Path(p).unlink(missing_ok=True)
        except Exception:
            pass
        self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
        self.conn.commit()

    def clear(self, keep_pinned: bool = True) -> int:
        rows = self.conn.execute(
            "SELECT id FROM items" + (" WHERE pinned=0" if keep_pinned else "")
        ).fetchall()
        for r in rows:
            self.delete(r["id"])
        return len(rows)

    # ----------------------------------------------------------------- 清理
    def cleanup(self, verbose: bool = False) -> int:
        days = int(self.cfg.get("retention_days", 30) or 0)
        max_items = int(self.cfg.get("max_items", 1000) or 0)
        removed = 0
        if days > 0:
            cutoff = _now() - days * 86400
            rows = self.conn.execute(
                "SELECT id FROM items WHERE pinned=0 AND updated_at<?", (cutoff,)
            ).fetchall()
            for r in rows:
                self.delete(r["id"])
                removed += 1
        if max_items > 0:
            keep = self.conn.execute(
                "SELECT id FROM items WHERE pinned=0 ORDER BY updated_at DESC LIMIT ?",
                (max_items,),
            ).fetchall()
            keep_ids = {r["id"] for r in keep}
            rows = self.conn.execute("SELECT id FROM items WHERE pinned=0").fetchall()
            for r in rows:
                if r["id"] not in keep_ids:
                    self.delete(r["id"])
                    removed += 1
        self._cleanup_orphans()
        if verbose:
            print(f"[cleanup] removed {removed}")
        return removed

    def _cleanup_orphans(self) -> None:
        """清理磁盘上已无索引引用的图片/副本文件。"""
        try:
            known = set()
            for r in self.conn.execute("SELECT image, thumb, meta FROM items").fetchall():
                if r["image"]:
                    known.add(Path(self.abs_path(r["image"])).name.lower())
                if r["thumb"]:
                    known.add(Path(self.abs_path(r["thumb"])).name.lower())
                try:
                    meta = json.loads(r["meta"] or "{}")
                    for p in meta.get("stored", []):
                        known.add(str(Path(p).resolve()).lower())
                except Exception:
                    pass
            imgdir = config.images_dir()
            if not imgdir.exists():
                return
            for sub in imgdir.iterdir():
                if not sub.is_dir():
                    continue
                for f in sub.iterdir():
                    if f.name.lower() not in known:
                        try:
                            f.unlink()
                        except Exception:
                            pass
        except Exception:
            pass

    # ----------------------------------------------------------------- 统计
    def stats(self) -> dict:
        c = self.conn.execute(
            "SELECT kind, COUNT(*) n, SUM(size) s FROM items GROUP BY kind"
        ).fetchall()
        out = {"total": 0, "bytes": 0, "text": 0, "image": 0, "files": 0, "pinned": 0}
        for r in c:
            out["total"] += r["n"]
            out["bytes"] += r["s"] or 0
            out[r["kind"]] = r["n"]
        out["pinned"] = self.conn.execute("SELECT COUNT(*) n FROM items WHERE pinned=1").fetchone()["n"]
        return out

    def close(self) -> None:
        try:
            self.conn.commit()
            self.conn.close()
        except Exception:
            pass
