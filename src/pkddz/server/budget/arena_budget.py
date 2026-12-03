"""在线预算覆盖：严格有限金额；持久化值优先于启动清单默认值。"""

from decimal import Decimal
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)


class ArenaBudget(BaseModel):
    """只接纳十进制字符串，避免二进制浮点、布尔值及非有限金额。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    game_cap_usd: Annotated[Decimal, Field(gt=0, le=1000)]
    total_cap_usd: Annotated[Decimal, Field(gt=0, le=10000)]
    limit_enabled: StrictBool | None = None

    def config_update(self) -> dict[str, object]:
        """旧账本缺开关时沿用清单，显式保存值优先。"""
        values: dict[str, object] = self.model_dump(exclude={"limit_enabled"})
        if self.limit_enabled is not None:
            values["budget_limit_enabled"] = self.limit_enabled
        return values

    @field_validator("game_cap_usd", "total_cap_usd", mode="before")
    @classmethod
    def decimal_text(cls, value: object) -> object:
        """HTTP与账本均使用明确的十进制字符串。"""
        if not isinstance(value, str):
            raise ValueError("预算必须是十进制字符串")
        return value

    @model_validator(mode="after")
    def ordered(self) -> Self:
        """共享总上限不能小于单局上限。"""
        if self.total_cap_usd < self.game_cap_usd:
            raise ValueError("总上限不能小于每局上限")
        return self


class ArenaBudgetUpdate(BaseModel):
    """金额可逐项更新，也可只切换限制；显式金额仍须严格字符串。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    game_cap_usd: Annotated[Decimal | None, Field(ge=Decimal("0.10"), le=1000)] = None
    total_cap_usd: Annotated[Decimal | None, Field(ge=Decimal("0.10"), le=10000)] = None
    budget_limit_enabled: StrictBool | None = None

    @field_validator("game_cap_usd", "total_cap_usd", mode="before")
    @classmethod
    def decimal_text(cls, value: object) -> object:
        """与既有预算金额相同，不接受数字、布尔或显式null。"""
        return ArenaBudget.decimal_text(value)

    def resolve(self, game: Decimal, total: Decimal, *, enabled: bool) -> ArenaBudget:
        """合并当前配置后统一核验范围和金额顺序。"""
        values = {
            "game_cap_usd": str(game),
            "total_cap_usd": str(total),
            "limit_enabled": enabled,
        }
        changes = self.model_dump(mode="json", exclude_none=True)
        if "budget_limit_enabled" in changes:
            changes["limit_enabled"] = changes.pop("budget_limit_enabled")
        return ArenaBudget.model_validate({**values, **changes})


def money_text(value: Decimal | None) -> str | None:
    """服务状态保留精确十进制，未知金额仍使用null。"""
    if value is None:
        return None
    return str(value)
