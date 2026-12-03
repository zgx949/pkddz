"""MCP 私有 JSON 字面值定位：只替换根 method，保留其余原始 wire 字节。"""

import codecs
import json

_BOMS = (
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF8, "utf-8"),
)


def replace_method_literal(body: bytes, label: str) -> bytes:
    """替换最后一个根method字面值；输入已经通过官方通用封套模型。"""
    text, encoding, offset = _source(body)
    span = _method_span(text)
    if span is None:
        raise ValueError("MCP method literal unavailable")
    start, end = span
    first = offset + len(text[:start].encode(encoding, "surrogatepass"))
    last = offset + len(text[:end].encode(encoding, "surrogatepass"))
    replacement = json.dumps(label).encode(encoding)
    return body[:first] + replacement + body[last:]


def _source(body: bytes) -> tuple[str, str, int]:
    for prefix, encoding in _BOMS:
        if body.startswith(prefix):
            return (
                body[len(prefix) :].decode(encoding, "surrogatepass"),
                encoding,
                len(prefix),
            )
    encoding = json.detect_encoding(body)
    return body.decode(encoding, "surrogatepass"), encoding, 0


def _method_span(text: str) -> tuple[int, int] | None:
    decoder = json.JSONDecoder()
    index = _space(text, 0) + 1
    span = None
    while True:
        index = _space(text, index)
        if text[index] == "}":
            return span
        key, index = decoder.raw_decode(text, index)
        start = _space(text, _space(text, index) + 1)
        _value, end = decoder.raw_decode(text, start)
        if key == "method":
            # 与官方JSON解析相同，重复根键的最后一个值生效，嵌套键不处理。
            span = start, end
        index = _space(text, end)
        if text[index] == "}":
            return span
        index += 1


def _space(text: str, index: int) -> int:
    while text[index] in " \t\r\n":
        index += 1
    return index
