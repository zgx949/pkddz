"""agents 层的精确 token 费用；价格只来自显式注入，不查询供应商。"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from pathlib import Path
from typing import Literal

import yaml

_MILLION = 1_000_000


class PricingError(ValueError):
    """模型缺价、价格无效或 usage 不可信，不能宣称费用完整。"""


@dataclass(frozen=True)
class Unpriced:
    """显式网关的未知价格；不是零价格，不能用于严格预算。"""

    reason: Literal["unpriced_gateway"] = field(default="unpriced_gateway", init=False)


@dataclass(frozen=True)
class Usage:
    """标准化实际 usage；input_tokens 包含 cached_input_tokens。"""

    input_tokens: int
    output_tokens: int
    cached_input_tokens: int = 0

    def __post_init__(self) -> None:
        """拒绝负数、bool、非整数和缓存数超过总输入。"""
        values = (self.input_tokens, self.output_tokens, self.cached_input_tokens)
        if any(type(value) is not int or value < 0 for value in values):
            raise PricingError("usage 必须是非负整数")
        if self.cached_input_tokens > self.input_tokens:
            raise PricingError("缓存 token 不得超过总输入 token")


@dataclass(frozen=True)
class TokenPrice:
    """05 §6.4 的 USD/百万 token；用十进制字符串构造 Decimal。"""

    input: Decimal
    output: Decimal
    cached_input: Decimal

    def __post_init__(self) -> None:
        """拒绝浮点、负价、NaN 和无穷；不默认为零。"""
        values = (self.input, self.output, self.cached_input)
        if any(not isinstance(value, Decimal) for value in values):
            raise PricingError("价格须显式提供 Decimal")
        if any(not value.is_finite() or value < 0 for value in values):
            raise PricingError("价格须为有限非负数")

    def cost(self, usage: Usage) -> Decimal:
        """按实际缓存命中计算；总输入不能和缓存重复计费。"""
        uncached = usage.input_tokens - usage.cached_input_tokens
        fraction = (
            Fraction(self.input) * uncached
            + Fraction(self.cached_input) * usage.cached_input_tokens
            + Fraction(self.output) * usage.output_tokens
        ) / _MILLION
        return _decimal(fraction)


def require_price(prices: Mapping[str, TokenPrice], model_id: str) -> TokenPrice:
    """缺价在调用供应商前失败，不以零价格冒充费用保证。"""
    if model_id not in prices:
        raise PricingError("模型没有经注入确认的价格")
    return prices[model_id]


def load_prices(path: Path) -> dict[str, TokenPrice]:
    """读取05价格配置，保留 YAML 数字原始十进制精度，不补真实价格。

    BaseLoader 只构造字符串/容器，不执行 YAML 对象；缺字段、重复模型、
    非法数值必须由配置维护者修正，不使用零价兜底。
    """
    source = path.read_text(encoding="utf-8")
    document = yaml.compose(source, Loader=yaml.BaseLoader)
    if not isinstance(document, yaml.MappingNode):
        raise PricingError("价格表必须为模型到价格的映射")
    names = [_scalar(key) for key, _value in document.value]
    if len(names) != len(set(names)):
        raise PricingError("价格表不能有重复模型")
    return dict(_model_price(key, value) for key, value in document.value)


def _scalar(node: yaml.Node) -> str:
    if not isinstance(node, yaml.ScalarNode):
        raise PricingError("价格配置键和值须为标量")
    return str(node.value)


def _model_price(key: yaml.Node, value: yaml.Node) -> tuple[str, TokenPrice]:
    if not isinstance(value, yaml.MappingNode):
        raise PricingError("每个模型价格须为映射")
    fields = dict((_scalar(key), _scalar(item)) for key, item in value.value)
    if len(fields) != len(value.value):
        raise PricingError("价格字段不能重复")
    return _scalar(key), _price(fields)


def _price(fields: dict[str, str]) -> TokenPrice:
    if set(fields) != {"input", "output", "cached_input"}:
        raise PricingError("价格必须含且仅含 input/output/cached_input")
    try:
        return TokenPrice(
            Decimal(fields["input"]),
            Decimal(fields["output"]),
            Decimal(fields["cached_input"]),
        )
    except InvalidOperation as error:
        raise PricingError("价格须为有效十进制数") from error


def add_cost(first: Decimal, second: Decimal) -> Decimal:
    """精确累计十进制费用，避免默认 Decimal 上下文把低价小项舍掉。"""
    return _decimal(Fraction(first) + Fraction(second))


def _decimal(value: Fraction) -> Decimal:
    # 价格来自有限十进制，分母只含2/5；这个精度足以精确终止除法。
    precision = len(str(abs(value.numerator))) + len(str(value.denominator))
    with localcontext() as context:
        context.prec = max(context.prec, precision)
        return Decimal(value.numerator) / Decimal(value.denominator)
