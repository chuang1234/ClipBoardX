"""剪贴板文本转换：JSON、编码、时间戳、文本整理。

对外只暴露三样东西：
    CONVERSIONS   全部转换（含分组、标签、提示）
    apply(key, s) 执行一次转换，失败抛 ValueError（中文说明）
    identify(s)   根据内容推荐 1~3 个转换
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable


@dataclass(frozen=True)
class Conv:
    key: str
    label: str
    group: str
    tip: str
    fn: Callable[[str], str]


# ------------------------------------------------------------------ JSON
def _json_load(s: str):
    try:
        return json.loads(s)
    except json.JSONDecodeError as e:
        raise ValueError(f"不是合法 JSON：{e.msg}（第 {e.lineno} 行第 {e.colno} 列）") from None


def json_pretty(s: str) -> str:
    return json.dumps(_json_load(s), ensure_ascii=False, indent=2)


def json_minify(s: str) -> str:
    return json.dumps(_json_load(s), ensure_ascii=False, separators=(",", ":"))


def json_sort_keys(s: str) -> str:
    return json.dumps(_json_load(s), ensure_ascii=False, indent=2, sort_keys=True)


def json_escape(s: str) -> str:
    """转成可直接粘进代码的 JSON 字符串字面量（带双引号）。"""
    return json.dumps(s, ensure_ascii=False)


_ESC = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
        '"': '"', "\\": "\\", "/": "/", "'": "'"}


def _unescape_basic(s: str) -> str:
    def rep(m: re.Match) -> str:
        body = m.group(1)
        if body[0] in "uU":
            try:
                return chr(int(body[1:], 16))
            except ValueError:
                return m.group(0)
        return _ESC.get(body, m.group(0))

    return re.sub(r"\\(u[0-9a-fA-F]{4}|U[0-9a-fA-F]{6}|.)", rep, s)


def json_unescape(s: str) -> str:
    """把 JSON 字符串字面量还原成普通文本（带不带外层引号都行）。"""
    txt = s.strip()
    if len(txt) >= 2 and txt[0] == '"' and txt[-1] == '"':
        try:
            return json.loads(txt)
        except json.JSONDecodeError:
            pass
    return _unescape_basic(txt)


def java_escape(s: str) -> str:
    """Java / C# / JS 里的普通转义（不动中文）。"""
    out = s.replace("\\", "\\\\").replace('"', '\\"')
    out = out.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    return f'"{out}"'


# ------------------------------------------------------------------ 编码
def b64_encode(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


def b64_decode(s: str) -> str:
    raw = re.sub(r"\s+", "", s).replace("-", "+").replace("_", "/")
    if not raw or not re.fullmatch(r"[A-Za-z0-9+/=]+", raw):
        raise ValueError("不是合法 Base64：含有非法字符")
    pad = (-len(raw)) % 4
    try:
        data = base64.b64decode(raw + "=" * pad, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ValueError(f"不是合法 Base64：{e}") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Base64 解出来不是 UTF-8 文本，可能是二进制内容") from None


def url_encode(s: str) -> str:
    return urllib.parse.quote(s, safe="")


def url_decode(s: str) -> str:
    return urllib.parse.unquote(s, errors="replace")


def unicode_escape(s: str) -> str:
    return "".join(c if ord(c) < 128 else f"\\u{ord(c):04x}" for c in s)


def unicode_unescape(s: str) -> str:
    return _unescape_basic(s)


# ------------------------------------------------------------------ 时间
_TS_RE = re.compile(r"^\s*(\d{10}|\d{13})\s*$")
_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d",
    "%Y%m%d%H%M%S", "%Y%m%d",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z",
)


def ts_to_date(s: str) -> str:
    m = _TS_RE.match(s)
    if not m:
        raise ValueError("需要 10 位（秒）或 13 位（毫秒）纯数字时间戳")
    v = int(m.group(1))
    sec = v / 1000 if len(m.group(1)) == 13 else v
    try:
        local = datetime.fromtimestamp(sec).astimezone()
        utc = datetime.fromtimestamp(sec, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise ValueError("时间戳超出可表示范围") from None
    rel = f"本地  {local.strftime('%Y-%m-%d %H:%M:%S')}"
    rel += f"\nUTC   {utc.strftime('%Y-%m-%d %H:%M:%S')}"
    rel += f"\nISO   {local.isoformat(timespec='seconds')}"
    rel += f"\n周几  {'一二三四五六日'[local.weekday()]}"
    return rel


def date_to_ts(s: str) -> str:
    txt = s.strip().replace("/", "-") if re.match(r"^\d{4}/\d{1,2}/\d{1,2}", s) else s.strip()
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(txt, fmt)
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=None)
        return f"秒    {int(dt.timestamp())}\n毫秒  {int(dt.timestamp() * 1000)}"
    raise ValueError("认不出这个日期，支持 2026-11-25、2026-11-25 16:40、2026-11-25 16:40:12 等写法")


def now_ts(_s: str = "") -> str:
    now = datetime.now()
    return (f"秒    {int(now.timestamp())}\n毫秒  {int(now.timestamp() * 1000)}"
            f"\n本地  {now.strftime('%Y-%m-%d %H:%M:%S')}\nISO   {now.astimezone().isoformat(timespec='seconds')}")


# ------------------------------------------------------------------ 文本整理
def trim_lines(s: str) -> str:
    return "\n".join(line.strip() for line in s.splitlines())


def drop_empty(s: str) -> str:
    return "\n".join(line for line in s.splitlines() if line.strip())


def dedupe_lines(s: str) -> str:
    seen: set[str] = set()
    out: list[str] = []
    for line in s.splitlines():
        k = line.strip()
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(line)
    return "\n".join(out)


def sort_lines(s: str) -> str:
    return "\n".join(sorted(drop_empty(s).splitlines(), key=lambda x: x.lower()))


def join_space(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def join_comma(s: str) -> str:
    return ", ".join(x.strip() for x in s.splitlines() if x.strip())


def quote_list(s: str) -> str:
    """每行加双引号并用逗号连成一行：'a', 'b' → "a", "b"。"""
    return ", ".join('"' + x.strip().replace('"', '\\"') + '"'
                     for x in s.splitlines() if x.strip())


def sql_in(s: str) -> str:
    """每行加单引号，直接拼成 SQL 的 IN 列表。"""
    return ", ".join("'" + x.strip().replace("'", "''") + "'"
                     for x in s.splitlines() if x.strip())


def stats(s: str) -> str:
    lines = s.splitlines() or [""]
    words = len(re.findall(r"[\w\u4e00-\u9fff]+", s))
    return (f"字符  {len(s)}\n可见  {len(re.sub(r'\s', '', s))}"
            f"\n行数  {len(lines)}\n词数  {words}"
            f"\n字节  {len(s.encode('utf-8'))} B（UTF-8）")


_SQL_KEYS = (
    "SELECT", "FROM", "WHERE", "GROUP BY", "ORDER BY", "HAVING", "LIMIT",
    "INSERT INTO", "VALUES", "UPDATE", "SET", "DELETE FROM", "JOIN",
    "LEFT JOIN", "RIGHT JOIN", "INNER JOIN", "ON", "UNION", "AND", "OR",
)


def sql_format(s: str) -> str:
    """轻量 SQL 美化：关键字大写、主要子句换行、逗号后跟空格。"""
    txt = re.sub(r"\s+", " ", s).strip()
    if not txt:
        raise ValueError("没有内容")
    for kw in sorted(_SQL_KEYS, key=len, reverse=True):
        pat = kw.replace(" ", r"\s+")
        repl = kw if kw in ("AND", "OR", "ON") else "\n" + kw
        txt = re.sub(r"(?i)\b" + pat + r"\b", repl, txt)
    txt = re.sub(r",\s*", ", ", txt)
    txt = re.sub(r"\n\s*", "\n", txt).strip()
    return txt


CONVERSIONS: list[Conv] = [
    Conv("json_pretty", "JSON 格式化", "JSON", "缩进 2 空格，中文不转义", json_pretty),
    Conv("json_minify", "JSON 压缩", "JSON", "压成一行，便于传参", json_minify),
    Conv("json_sort", "JSON 键排序", "JSON", "按键名排序，方便比对", json_sort_keys),
    Conv("json_escape", "转义成字符串", "JSON", "加双引号，可直接写进代码", json_escape),
    Conv("json_unescape", "反转义", "JSON", "去掉 \\n \\\" \\u 等转义", json_unescape),

    Conv("b64_encode", "Base64 编码", "编码", "UTF-8 文本 → Base64", b64_encode),
    Conv("b64_decode", "Base64 解码", "编码", "Base64 → UTF-8 文本", b64_decode),
    Conv("url_encode", "URL 编码", "编码", "整串转成 %XX 安全形式", url_encode),
    Conv("url_decode", "URL 解码", "编码", "%XX 还原成字符", url_decode),
    Conv("uni_escape", "中文转 \\u", "编码", "非 ASCII 变 \\uXXXX", unicode_escape),
    Conv("uni_unescape", "\\u 转中文", "编码", "\\uXXXX 还原成字符", unicode_unescape),
    Conv("java_escape", "Java 字符串转义", "编码", "\\ \" \\n 转义并加引号", java_escape),

    Conv("ts_to_date", "时间戳 → 时间", "时间", "10 位秒 / 13 位毫秒", ts_to_date),
    Conv("date_to_ts", "时间 → 时间戳", "时间", "多种日期写法都认", date_to_ts),
    Conv("now_ts", "当前时间戳", "时间", "忽略原文，直接算现在", now_ts),

    Conv("trim_lines", "去每行首尾空白", "整理", "复制来的缩进一次清掉", trim_lines),
    Conv("drop_empty", "删空行", "整理", "去掉空白行与多余空行", drop_empty),
    Conv("dedupe", "行去重", "整理", "保留首次出现，顺序不变", dedupe_lines),
    Conv("sort_lines", "行排序", "整理", "按字典序排列，忽略大小写", sort_lines),
    Conv("join_space", "合并成一行", "整理", "换行与连续空白压成单个空格", join_space),
    Conv("join_comma", "逗号连接", "整理", "每行拼成 a, b, c", join_comma),
    Conv("quote_list", "加双引号列表", "整理", '"a", "b", "c"', quote_list),
    Conv("sql_in", "SQL IN 列表", "整理", "'a', 'b', 'c'", sql_in),
    Conv("sql_format", "SQL 美化", "整理", "关键字大写 + 子句换行", sql_format),
    Conv("stats", "字数统计", "整理", "字符/行/词/字节", stats),
]

BY_KEY: dict[str, Conv] = {c.key: c for c in CONVERSIONS}
GROUPS: list[str] = ["JSON", "编码", "时间", "整理"]


def apply(key: str, text: str) -> str:
    conv = BY_KEY.get(key)
    if conv is None:
        raise ValueError(f"未知转换：{key}")
    out = conv.fn(text)
    if out is None:
        raise ValueError("这个转换没有产出")
    return out


# ------------------------------------------------------------------ 智能推荐
_B64_RE = re.compile(r"^[A-Za-z0-9+/=_\-\s]{8,}$")


def identify(text: str) -> list[str]:
    s = (text or "").strip()
    if not s:
        return []
    tips: list[str] = []

    if _TS_RE.match(s):
        tips.append("ts_to_date")

    if s[:1] in "{[":
        try:
            json.loads(s)
            tips.append("json_pretty")
        except Exception:
            pass

    if re.search(r"(?:^|[^%])%[0-9A-Fa-f]{2}", s) and not s.startswith("%"):
        tips.append("url_decode")
    elif re.search(r"%[0-9A-Fa-f]{2}", s):
        tips.append("url_decode")

    if _B64_RE.match(s) and len(re.sub(r"\s+", "", s)) >= 8:
        try:
            plain = b64_decode(s)
            if sum(ch.isprintable() for ch in plain) / max(1, len(plain)) > 0.85:
                tips.append("b64_decode")
        except ValueError:
            pass

    if "\\n" in s or "\\u" in s or '\\"' in s:
        tips.append("json_unescape")

    if s.count("\n") >= 2:
        lines = s.splitlines()
        if any(not ln.strip() for ln in lines):
            tips.append("drop_empty")
        stripped = {ln.strip() for ln in lines if ln.strip()}
        if len(stripped) < len([ln for ln in lines if ln.strip()]):
            tips.append("dedupe")

    if re.match(r"(?i)^\s*(select|insert|update|delete)\b", s):
        tips.append("sql_format")

    return tips[:3]
