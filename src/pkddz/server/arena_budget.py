"""在线预算覆盖：严格有限金额；持久化值优先于启动清单默认值。"""

from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ArenaBudget(BaseModel):
    """只接纳十进制字符串，避免二进制浮点、布尔值及非有限金额。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    game_cap_usd: Annotated[Decimal, Field(ge=Decimal("0.10"), le=1000)]
    total_cap_usd: Annotated[Decimal, Field(ge=Decimal("0.10"), le=10000)]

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
