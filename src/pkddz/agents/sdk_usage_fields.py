"""agents 层 raw 计费字段的严格类型与可选/nullable 语义，不推断新费率。"""

from pkddz.agents.sdk_json import finite_object, objects
from pkddz.store import JsonObject


def count(value: object) -> int:
    """实际计数必须为非负整数，不接受 bool、字符串或缺失值。"""
    if type(value) is not int or value < 0:
        raise ValueError("缺少有效 token 计数")
    return value


def optional_count(data: JsonObject, field: str, *, nullable: bool = False) -> int:
    """省略的可选分项不另收费；仅官方 nullable 字段允许显式 null。"""
    if field not in data:
        return 0
    value = data[field]
    if value is None and nullable:
        return 0
    return count(value)


def category(
    data: JsonObject, field: str, supported: tuple[str, ...], *, nullable: bool = True
) -> bool:
    """省略按协议缺省；显式分类必须是支持的精确字符串或官方 nullable。"""
    if field not in data:
        return True
    value = data[field]
    if value is None:
        return nullable
    return isinstance(value, str) and value in supported


def zero_fields(data: JsonObject, fields: tuple[str, ...]) -> bool:
    """验证每个可选计费分项，拒绝 bool==0 等隐式比较。"""
    return all(optional_count(data, field) == 0 for field in fields)


def detail_object(value: object, fields: tuple[str, ...]) -> JsonObject:
    """官方 nullable 的明细对象；未知分项不能悄悄当成免费。"""
    if value is None:
        return {}
    data = finite_object(value)
    if set(data) - set(fields):
        raise ValueError("出现未支持的计费明细")
    for field in data:
        optional_count(data, field)
    return data


def within_total(data: JsonObject, total: int) -> bool:
    """已包含于总数的每个分项不得超过总数；不推断互斥或分项总和。"""
    return all(count(value) <= total for value in data.values())


def zero_object(data: JsonObject, field: str, fields: tuple[str, ...]) -> bool:
    """可选/nullable 对象存在时，内部必填整数必须齐全且全部为零。"""
    value = data.get(field)
    if value is None:
        return True
    details = finite_object(value)
    if set(details) != set(fields):
        return False
    return all(count(details[name]) == 0 for name in fields)


def text_breakdown(data: JsonObject, field: str, total: int) -> bool:
    """Developer 可选模态数组只支持 TEXT；显式 null/坏计数/未知模态不完整。"""
    if field not in data:
        return True
    entries = objects(data[field])
    if not entries:
        return True
    if len(entries) != 1:
        return False
    entry = entries[0]
    return _text_entry(entry, total)


def _text_entry(entry: JsonObject, total: int) -> bool:
    if set(entry) != {"modality", "tokenCount"} or entry.get("modality") != "TEXT":
        return False
    return count(entry["tokenCount"]) == total
