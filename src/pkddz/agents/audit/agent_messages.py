"""agents 层的玩家消息复制、凭证脱敏和演出字段隔离。"""

from pydantic import JsonValue

from pkddz.store import REDACTED, JsonObject, redact

TOOL_REMINDER = "请调用工具提交动作；仅输出文本不能完成本回合。"

_PRESENTATION = frozenset(("taunt", "emotion", "reason"))
_PRIVATE = frozenset(("hands", "seed", "deal_seed", "referee", "seat_map"))
_CREDENTIALS = frozenset(
    (
        "apikey",
        "xapikey",
        "xgoogapikey",
        "authorization",
        "credential",
        "credentials",
        "secret",
        "token",
        "accesstoken",
        "clientsecret",
        "password",
        "refereetoken",
        "playertoken",
    )
)


def safe_json(value: JsonValue, secrets: tuple[str, ...]) -> JsonValue:
    """递归遮蔽凭证字段和注入的秘密；不读取环境或用户密钥。"""
    return redact(_credentials(value), secrets=secrets)


def _credentials(value: JsonValue) -> JsonValue:
    if isinstance(value, list):
        return [_credentials(item) for item in value]
    if isinstance(value, dict):
        return {key: _credential_value(key, item) for key, item in value.items()}
    return value


def _credential_value(key: str, value: JsonValue) -> JsonValue:
    normalized = key.lower().replace("_", "").replace("-", "")
    if normalized in _CREDENTIALS:
        return REDACTED
    return _credentials(value)


def player_data(value: JsonValue) -> JsonValue:
    """复制可信玩家投影并移除演出字段；明显裁判/全手牌结构直接拒绝。

    任意文本内的信息无法自动判定来源，调用方仍必须只传 T09 玩家投影。
    本函数不是将任意裁判对象洗成安全观测的替代方案。
    """
    if isinstance(value, list):
        return [player_data(item) for item in value]
    if isinstance(value, dict):
        if _PRIVATE.intersection(value):
            raise ValueError("玩家上下文含裁判私有字段")
        return {
            key: player_data(item)
            for key, item in value.items()
            if key not in _PRESENTATION
        }
    return value


def object_copy(value: JsonValue) -> JsonObject:
    """要求对象并复制，拒绝供应商/调用方传入非 JSON 对象。"""
    if not isinstance(value, dict):
        raise ValueError("需要 JSON 对象")
    return dict(value)


def model_object(value: JsonObject, secrets: tuple[str, ...]) -> JsonObject:
    """生成不共享可变容器的玩家模型上下文。"""
    return object_copy(safe_json(player_data(value), secrets))
