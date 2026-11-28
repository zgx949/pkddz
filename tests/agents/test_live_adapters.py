"""T21 真实验收保留入口；本卡只有离线授权，不冒充三家真实对局。"""

import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skip(
        reason="T23 尚需可信赛事组装、准确资源配置和独立运行授权；本轮不执行真实请求"
    ),
]


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
def test_live_game_requires_t23_assembly(provider):
    assert provider in ("openai", "anthropic", "gemini")
