"""server 层关停回调值；复用原生命周期第五参数槽。"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class CloseHooks:
    """排干 bid/bridge 在关 runtime 前，自有 SDK/sidecar/ledger 在其后。"""

    before_runtime_close: Callable[[], Awaitable[None]] | None = None
    after_close: Callable[[], Awaitable[None]] | None = None
