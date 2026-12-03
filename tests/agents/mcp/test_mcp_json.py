"""N2 字面值替换：封套由 SDK 判断，替换只触及最后一个根 method。"""

import json

import pytest

from pkddz.agents.mcp.mcp_json import replace_method_literal

ENCODINGS = (
    "utf-8",
    "utf-8-sig",
    "utf-16",
    "utf-16-le",
    "utf-16-be",
    "utf-32",
    "utf-32-le",
    "utf-32-be",
)
SOURCES = (
    '{"jsonrpc":"2.0","method":TARGET,"params":{"v":"雪😀"}}',
    ' \n{ "params": {"method":"nested","v":["é",7]}, "method" : TARGET }\t',
    '{"method":"earlier","params":{},"m\\u0065thod":TARGET,"id":"雪😀"}',
    '{"method":TARGET,"params":{"escaped":"\\ud800","control":"\\u0000"}}',
    '{"params":{"raw":"\ud800"},"method":TARGET,"id":"\udfff"}',
    '{"method":TARGET,"params":{"v":"\\u00e9\\ud83d\\ude00"}}',
)


@pytest.mark.parametrize("encoding", ENCODINGS)
@pytest.mark.parametrize("source", SOURCES)
def test_only_effective_root_method_literal_bytes_are_replaced(encoding, source):
    marker = '"unknown雪/😀"'
    text = source.replace("TARGET", marker)
    raw = text.encode(encoding, "surrogatepass")
    # 对 BOM 编码，局部片段编码不能自行插入 BOM。
    codec = json.detect_encoding(raw)
    if codec.endswith("-sig"):
        codec = "utf-8"
    if codec == "utf-16":
        codec = "utf-16-le"
    if codec == "utf-32":
        codec = "utf-32-le"
    before, after = raw.split(marker.encode(codec))
    result = replace_method_literal(raw, "_")
    assert result == before + json.dumps("_").encode(codec) + after
    expected = json.loads(raw)
    expected["method"] = "_"
    assert json.loads(result) == expected and len(result) <= len(raw)


@pytest.mark.parametrize("literal", ['"a"', '"\\u0061"', '"\\ud800"'])
def test_short_or_escaped_method_never_grows_even_with_large_unrelated_data(literal):
    raw = (
        '{"params":{"text":"' + "界🦊" * 800000 + '"},"method":' + literal + "}"
    ).encode()
    result = replace_method_literal(raw, "_")
    assert result == raw.replace(literal.encode(), b'"_"')
    assert len(result) <= len(raw)
