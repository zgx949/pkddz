"""server 层新网关选手准入；默认DeepSeek门仍由原会话负责。"""

from collections.abc import Sequence
from typing import cast

from pkddz.server.director.referee_models import RefereeError
from pkddz.server.providers.gateway_config import GATEWAY_KINDS


class _SpendingUnavailableError(RefereeError):
    """任何建局写入前已确定的blocked付费准入拒绝。"""


def configured_players(providers: object, *, deepseek: bool) -> list[str]:
    """兼容已有注入工厂，公开列表只包含类型名。"""
    available = ["greedy_bot", "random_bot"]
    if deepseek:
        available.append("deepseek")
    return cast("list[str]", getattr(providers, "configured_players", available))


def require_roster(
    players: Sequence[str],
    available: Sequence[str],
    *,
    limited: bool,
    unpriced_deepseek: bool = False,
) -> None:
    """未配置或严格未定价在任何建局/网络前中文拒绝。"""
    if any(kind not in available for kind in players):
        raise RefereeError(503, "所选选手尚未由服务配置")
    if limited and (
        any(kind in GATEWAY_KINDS for kind in players)
        or (unpriced_deepseek and "deepseek" in players)
    ):
        raise RefereeError(409, "网关选手价格未知，请先明确关闭预算限制")
