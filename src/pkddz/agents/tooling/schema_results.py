"""agents 内部结果 Schema 生成：保留 Q018 包装序列化前的类型化字段。"""

from __future__ import annotations

from pydantic import JsonValue, TypeAdapter
from pydantic.json_schema import GenerateJsonSchema
from pydantic_core import core_schema

from pkddz.agents.tooling.tool_models import SubmitActionSuccess, ToolDefinition


class _ResultSchema(GenerateJsonSchema):
    """仅识别 T17 原样委托字段、按条件省略 duplicate 的已知包装器。"""

    def ser_schema(
        self,
        schema: core_schema.SerSchema
        | core_schema.IncExSeqSerSchema
        | core_schema.IncExDictSerSchema,
    ) -> dict[str, JsonValue] | None:
        """保留字段的 serialization 模式，不把 Q018 结果降为任意 JSON 字典。"""
        if (
            schema["type"] == "function-wrap"
            and schema.get("function") is SubmitActionSuccess.serialize_response
        ):
            # 此包装器只删除值为 false 的可选 duplicate，字段定义仍来自模型。
            # 其它序列化器继续由 Pydantic 处理，不能全局忽略输出转换。
            return None
        result = super().ser_schema(schema)
        if result is None:
            return None
        return TypeAdapter(dict[str, JsonValue]).validate_python(result)


def result_schema(definition: ToolDefinition) -> dict[str, JsonValue]:
    """从结果模型以 serialization 模式生成新 Schema，识别 Q018 委托包装。"""
    schema = definition.result.model_json_schema(
        mode="serialization", schema_generator=_ResultSchema
    )
    return TypeAdapter(dict[str, JsonValue]).validate_python(schema)
