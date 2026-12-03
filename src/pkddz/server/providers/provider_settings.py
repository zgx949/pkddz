"""服务实例生效供应商配置；每局冻结快照，在线更新只影响下一局。"""

from dataclasses import dataclass, replace
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import SecretStr

from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.providers.gateway_config import MODELS, GatewayCredentials
from pkddz.server.providers.provider_models import (
    KINDS,
    ProviderKind,
    ProviderUpdate,
    ProviderUpdates,
    ProviderViews,
)
from pkddz.server.providers.provider_storage import read_settings, write_settings
from pkddz.store import JsonObject, redact_dialogue

_LABELS = {
    "deepseek": "DeepSeek",
    "openai": "Codex / OpenAI",
    "claude": "Claude",
    "gemini": "Gemini",
}
_PROTOCOLS = {
    "deepseek": "chat_completions",
    "openai": "responses",
    "claude": "messages",
    "gemini": "generate_content",
}
_SUGGESTED = {
    "deepseek": ("deepseek-flash", "deepseek-chat", "deepseek-reasoner"),
    "openai": ("gpt-6-luna", "gpt-5.4", "gpt-5.4-mini"),
    "claude": ("claude-haiku-5-5", "claude-sonnet-4-5", "claude-opus-4-5"),
    "gemini": ("gemini-3.1-flash-lite-preview", "gemini-2.5-flash", "gemini-2.5-pro"),
}


@dataclass(frozen=True)
class ProviderSelection:
    """只在可信内存中携带 SecretStr，不序列化至公开接口。"""

    kind: ProviderKind
    model_id: str
    base_url: str
    api_key: SecretStr | None
    priced: bool = False


class ProviderSettings:
    """非密钥 overrides 与受限凭据独立存放，不回显路径或明文。"""

    def __init__(self, config: ArenaConfig, key: str | None) -> None:
        """原始可信配置先加载，持久化覆盖最后生效。"""
        self.path = config.ledger_path.with_name("provider-overrides.json")
        self.keys_path = config.ledger_path.with_name("provider-credentials.json")
        self.config = config
        credentials = GatewayCredentials(config.gateway)
        self.current: dict[str, ProviderSelection] = {}
        deepseek_key = None
        if key is not None:
            deepseek_key = SecretStr(key)
        self.current["deepseek"] = ProviderSelection(
            "deepseek",
            config.model_id,
            "https://api.deepseek.com",
            deepseek_key,
            priced=True,
        )
        for kind in KINDS[1:]:
            self.current[kind] = ProviderSelection(
                kind, MODELS[kind], credentials.origin or "", credentials.keys.get(kind)
            )
        self.saved = read_settings(self.path)
        self.saved_keys = read_settings(self.keys_path)
        self.known_secrets = self.secrets()
        self._restore()
        self.known_secrets = self.secrets()

    def _restore(self) -> None:
        for kind in KINDS:
            value = self.saved.get(kind)
            selection = self.current[kind]
            if isinstance(value, dict):
                fields = dict(value)
                fields.pop("credential_id", None)
                update = ProviderUpdate.model_validate({"kind": kind, **fields})
                selection = self._selected(update)
                selection = self._restored_key(selection, value.get("credential_id"))
            self.current[kind] = selection

    def _restored_key(
        self, selection: ProviderSelection, identifier: object
    ) -> ProviderSelection:
        if identifier is None:
            return selection
        value = self.saved_keys.get(str(identifier))
        if not isinstance(value, dict):
            raise ValueError("供应商凭据版本缺失")
        checked = ProviderUpdate.model_validate(value)
        if (checked.kind, checked.base_url, checked.model_id) != (
            selection.kind,
            selection.base_url,
            selection.model_id,
        ):
            raise ValueError("供应商凭据与配置版本不匹配")
        return replace(selection, api_key=checked.api_key)

    def _selected(self, update: ProviderUpdate) -> ProviderSelection:
        previous = self.current[update.kind]
        priced = (
            update.kind == "deepseek"
            and _official_deepseek(update.base_url)
            and update.model_id == self.config.model_id
        )
        key = None
        if (update.model_id, update.base_url) == (previous.model_id, previous.base_url):
            key = previous.api_key
        if update.api_key is not None and update.api_key.get_secret_value():
            key = update.api_key
        return ProviderSelection(
            update.kind, update.model_id, update.base_url, key, priced
        )

    def update(self, updates: ProviderUpdates) -> None:
        """先校验全部，再持久化；HTTP 回执永远只读公开投影。"""
        selected: dict[str, ProviderSelection] = {
            item.kind: self._selected(item) for item in updates.providers
        }
        saved, keys = dict(self.saved), self._retained_keys()
        for kind, selection in selected.items():
            saved[kind] = _record(selection, keys)
        write_settings(self.keys_path, keys)
        write_settings(self.path, saved)
        self.saved, self.saved_keys = saved, keys
        self.current.update(selected)
        self.known_secrets = self.secrets()

    def _retained_keys(self) -> JsonObject:
        """保留当前提交引用，后续失败的孤立版本不会绑定至旧 origin。"""
        result: JsonObject = {}
        for value in self.saved.values():
            if isinstance(value, dict):
                identifier = str(value.get("credential_id"))
                if identifier in self.saved_keys:
                    result[identifier] = self.saved_keys[identifier]
        return result

    def snapshot(self) -> dict[str, ProviderSelection]:
        """不可变条目副本，避免阶段切换或惰性建席读取最新配置。"""
        return dict(self.current)

    def public(self) -> JsonObject:
        """白名单构造响应，绝不 dump 内部对象或凭据配置路径。"""
        return ProviderViews.model_validate(
            {"providers": [self._public(self.current[kind]) for kind in KINDS]}
        ).model_dump(mode="json")

    def _public(self, item: ProviderSelection) -> JsonObject:
        mode = "unpriced"
        if item.priced:
            mode = "priced"
        return {
            "kind": item.kind,
            "label": _LABELS[item.kind],
            "protocol": _PROTOCOLS[item.kind],
            "model_id": self._public_value(item.model_id),
            "base_url": self._public_value(item.base_url),
            "configured": item.api_key is not None,
            "suggested_models": list(_SUGGESTED[item.kind]),
            "pricing_mode": mode,
        }

    def _public_value(self, value: str) -> str:
        """仅脱敏用户可变值，固定字段名和协议常量不参与凭据替换。"""
        return str(redact_dialogue(value, self.secrets()))

    def secrets(self) -> tuple[str, ...]:
        """仅供同进程审计脱敏，不返回公开 HTTP。"""
        current = tuple(
            item.api_key.get_secret_value()
            for item in self.current.values()
            if item.api_key is not None
        )
        return tuple(dict.fromkeys((*getattr(self, "known_secrets", ()), *current)))

    def available(self) -> list[str]:
        """每次在线更新重新投影可选选手。"""
        return [
            "greedy_bot",
            "random_bot",
            *(kind for kind in KINDS if self.current[kind].api_key is not None),
        ]


def _record(selection: ProviderSelection, keys: JsonObject) -> JsonObject:
    value: JsonObject = {"model_id": selection.model_id, "base_url": selection.base_url}
    if selection.api_key is not None:
        identifier = uuid4().hex
        value["credential_id"] = identifier
        keys[identifier] = {
            "kind": selection.kind,
            "model_id": selection.model_id,
            "base_url": selection.base_url,
            "api_key": selection.api_key.get_secret_value(),
        }
    return value


def _official_deepseek(base_url: str) -> bool:
    url = urlsplit(base_url)
    return (
        url.scheme == "https"
        and url.hostname == "api.deepseek.com"
        and url.port in (None, 443)
    )
