"""tournament 的离线演示输入准备，只生成缺失且可复核的运行数据。"""

from dataclasses import asdict
from pathlib import Path

import yaml

from pkddz.core import RulesConfig
from pkddz.tournament.dealset import canonical_bytes, create_dealset, dealset_id

DEMO_SEED = "pkddz-bot-demo-v1"
DEMO_COUNT = 2
DEMO_AGENTS = ("bot_random_a", "bot_greedy", "bot_random_b")


def prepare_demo(root: Path) -> None:
    """准备固定两牌组/三 bot/默认规则；已有输入保持原样供严格加载校验。"""
    dealset = create_dealset(DEMO_SEED, DEMO_COUNT)
    path = root / "data" / "dealsets" / f"{dealset_id(dealset)}.json"
    _write_missing(path, canonical_bytes(dealset))
    _write_yaml(root / "configs/rules/default.yaml", asdict(RulesConfig()))
    for agent_id in DEMO_AGENTS:
        _prepare_agent(root, agent_id)


def _prepare_agent(root: Path, agent_id: str) -> None:
    model = "random"
    if agent_id == "bot_greedy":
        model = "greedy"
    payload: dict[str, object] = {
        "id": agent_id,
        "display_name": agent_id,
        "provider": "bot",
        "model_id": model,
        "params": {},
        "prompt_version": "v1",
        "api_key_env": "",
        "concurrency": 3,
        "character": "vroid_a",
        "voice": {"provider": "macos_say", "voice_id": "Tingting"},
    }
    _write_yaml(root / "configs/agents" / f"{agent_id}.yaml", payload)


def _write_yaml(path: Path, payload: dict[str, object]) -> None:
    _write_missing(path, yaml.safe_dump(payload, allow_unicode=True).encode("utf-8"))


def _write_missing(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as output:
            output.write(content)
    except FileExistsError:
        return
