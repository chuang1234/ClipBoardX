"""transform.py 单元测试：每个转换都跑一遍，重点验证边界与报错。"""
import transform as T

ok = fail = 0


def chk(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def expect_error(name, key, text):
    try:
        T.apply(key, text)
    except ValueError as e:
        chk(name, True)
        return
    chk(name, False, "没有抛 ValueError")
    print(f"  FAIL {name}: 应报错却成功了")


raw_json = '{"b":1,"a":[1,2,{"c":"中文"}]}'
pretty = T.apply("json_pretty", raw_json)
chk("json_pretty", pretty.startswith("{\n  \"b\": 1") and "中文" in pretty)
chk("json_minify", T.apply("json_minify", pretty) == raw_json.replace(" ", ""))
chk("json_sort", T.apply("json_sort", raw_json).index('"a"') < T.apply("json_sort", raw_json).index('"b"'))
expect_error("json_pretty 坏输入", "json_pretty", "{oops")

esc = T.apply("json_escape", 'a "b" c\n第二行')
chk("json_escape", esc.startswith('"') and esc.endswith('"') and '\\n' in esc)
chk("json_unescape 往返", T.apply("json_unescape", esc) == 'a "b" c\n第二行')
chk("json_unescape 无引号", T.apply("json_unescape", "a\\nb\\tc") == "a\nb\tc")
chk("java_escape", T.apply("java_escape", 'x"y\nz') == '"x\\"y\\nz"')

b64 = T.apply("b64_encode", "中文测试 123")
chk("b64_encode", b64 == "5Lit5paH5rWL6K+VIDEyMw==")
chk("b64_decode", T.apply("b64_decode", b64) == "中文测试 123")
chk("b64_decode 带换行", T.apply("b64_decode", "5Lit5paH\n5rWL6K+V") == "中文测试")
expect_error("b64_decode 非法", "b64_decode", "@@@@")

chk("url_encode", T.apply("url_encode", "a b/中文") == "a%20b%2F%E4%B8%AD%E6%96%87")
chk("url_decode", T.apply("url_decode", "a%20b%2F%E4%B8%AD%E6%96%87") == "a b/中文")

uni = T.apply("uni_escape", "a中b")
chk("uni_escape", uni == "a\\u4e2db")
chk("uni_unescape", T.apply("uni_unescape", uni) == "a中b")

ts = 1764000000
out = T.apply("ts_to_date", str(ts))
chk("ts_to_date", "2025-" in out and "本地" in out and "UTC" in out, out)
chk("ts_to_date 毫秒", "本地" in T.apply("ts_to_date", str(ts * 1000)))
expect_error("ts_to_date 位数不对", "ts_to_date", "1764000")

d2t = T.apply("date_to_ts", "2026-11-25 16:40:12")
chk("date_to_ts", d2t.startswith("秒"), d2t)
chk("date_to_ts 仅日期", "秒" in T.apply("date_to_ts", "2026-11-25"))
chk("date_to_ts 斜杠", "秒" in T.apply("date_to_ts", "2026/11/25 08:00"))
expect_error("date_to_ts 乱写", "date_to_ts", "昨天下午")
chk("now_ts", "毫秒" in T.apply("now_ts", ""))

chk("trim_lines", T.apply("trim_lines", "  a  \n\tb\t") == "a\nb")
chk("drop_empty", T.apply("drop_empty", "a\n\n\nb\n  \n") == "a\nb")
chk("dedupe", T.apply("dedupe", "a\nb\na\nc\nb") == "a\nb\nc")
chk("sort_lines", T.apply("sort_lines", "b\nA\nc") == "A\nb\nc")
chk("join_space", T.apply("join_space", " a \n\n b  c ") == "a b c")
chk("join_comma", T.apply("join_comma", "a\n\nb") == "a, b")
chk("quote_list", T.apply("quote_list", 'a\nb"c') == '"a", "b\\"c"')
chk("sql_in", T.apply("sql_in", "a\nit's") == "'a', 'it''s'")

st = T.apply("stats", "你好 world\n第二行")
chk("stats", "字符  14" in st or "字符" in st, st)

sq = T.apply("sql_format", "select id,name from users where id=1 and name like 'x' order by id desc")
chk("sql_format 大写", "SELECT" in sq and "FROM" in sq, sq)
chk("sql_format 换行", sq.count("\n") >= 3, sq)

for c in T.CONVERSIONS:
    try:
        T.apply(c.key, "abc")
    except ValueError:
        pass
    except Exception as e:  # 真实异常不是 ValueError，说明实现有问题
        chk(f"{c.key} 抛了非 ValueError", False, repr(e))

chk("identify json", "json_pretty" in T.identify('{"a":1}'))
chk("identify ts", T.identify("1764000000") == ["ts_to_date"])
chk("identify b64", "b64_decode" in T.identify("5Lit5paH5rWL6K+V"))
chk("identify url", "url_decode" in T.identify("a%20b%2F"))
chk("identify 空", T.identify("  ") == [])

print(f"\n{ok} 通过, {fail} 失败")
raise SystemExit(0 if fail == 0 else 1)
