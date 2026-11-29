"""S2临时库/归档/账本真实服务支撑，所有资源属于pytest私有目录。"""

import asyncio
from dataclasses import replace
from decimal import Decimal

from tests.agents.tool_support import Clock
from tests.server.arena_support import LocalSpeech
from tests.server.serve_support import REFEREE, fixture_manifest, write_manifest
from tests.server.showmatch_sdk_support import KEY, ScriptedSDK

from pkddz.agents import sdk
from pkddz.engine import bid_reducer
from pkddz.server.serve import ServeDependencies, create_serve_app
from pkddz.server.serve_config import load_manifest
from pkddz.server.showmatch_models import ShowmatchCreate
from pkddz.store import read_events

MODELS = ("deepseek", "deepseek", "deepseek")
BOTS = ("greedy_bot", "random_bot", "greedy_bot")


async def bundle_at(tmp_path, monkeypatch, *, model=None, seed="s2", changes=None):
    path, document = fixture_manifest(tmp_path)
    (tmp_path / "journals").mkdir()
    document["arena"] = {
        "ledger_path": "ledger.json",
        "api_key_env": "PKDDZ_TEST_S2_KEY",
    }
    document["showmatch"] = {"journal_dir": "journals"}
    if changes is not None:
        document["arena"].update(changes)
    if model is None:
        model = ScriptedSDK()
    monkeypatch.setenv("PKDDZ_TEST_S2_KEY", KEY)
    monkeypatch.setattr(sdk, "create_deepseek_provider", model.factory)
    speech = LocalSpeech(tmp_path)
    dependencies = ServeDependencies(clock=Clock(), tts=speech)
    bundle = create_serve_app(
        load_manifest(write_manifest(path, document)),
        REFEREE,
        dependencies=dependencies,
    )
    await bundle.start()
    session = bundle.showmatch.session
    session.resources = replace(session.resources, seed=lambda: seed)
    model.session = session
    return bundle, model


async def start(bundle, *, players=MODELS, cap=None):
    return await bundle.showmatch.session.create(
        ShowmatchCreate(players=players, cost_cap_usd=cap)
    )


async def finish(bundle, game_id):
    game = bundle.showmatch.session.games[game_id]
    if game.task is not None:
        await asyncio.wait_for(asyncio.shield(game.task), 20)
    if game.play_task is not None:
        await asyncio.wait_for(asyncio.shield(game.play_task), 20)
    return game


def events(bundle, game_id):
    return list(read_events(bundle.registry.database.connection, game_id))


def frozen_state(game):
    return bid_reducer.fold_bid(game.owner.journal.records)


def money_cap(bundle):
    return Decimal(bundle.arena.config.game_cap_usd)


async def wait_bid(bundle, game_id):
    """真实任务完成后让done callback收口，异常必须由测试明确断言。"""
    game = bundle.showmatch.session.games[game_id]
    done, pending = await asyncio.wait({game.task}, timeout=10)
    assert done and not pending
    await asyncio.sleep(0)
    return game


def fail_write(*_args, **_kwargs):
    """固定故障只替代持久边界，不替代预算/模型/工具生命周期。"""
    raise OSError("synthetic durability fault")
