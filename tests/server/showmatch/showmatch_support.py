"""S2临时库/归档/账本真实服务支撑，所有资源属于pytest私有目录。"""

import asyncio
import os
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from tests.agents.tooling.tool_support import Clock
from tests.server.arena_support import LocalSpeech
from tests.server.bootstrap.serve_support import (
    REFEREE,
    fixture_manifest,
    write_manifest,
)
from tests.server.showmatch.showmatch_sdk_support import KEY, ScriptedSDK

from pkddz.agents import sdk
from pkddz.engine.bidding import bid_reducer
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.serve import ServeDependencies, create_serve_app
from pkddz.server.showmatch.live import showmatch_session
from pkddz.server.showmatch.showmatch_models import ShowmatchCreate
from pkddz.store import read_events, showmatch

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
        await asyncio.wait_for(asyncio.shield(game.task), 60)
    if game.play_task is not None:
        await asyncio.wait_for(asyncio.shield(game.play_task), 60)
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
    done, pending = await asyncio.wait({game.task}, timeout=60)
    assert done and not pending
    await asyncio.sleep(0)
    return game


def fail_write(*_args, **_kwargs):
    """固定故障只替代持久边界，不替代预算/模型/工具生命周期。"""
    raise OSError("synthetic durability fault")


class OpeningReplaceFault:
    """故障在真实atomic replace处；保留原账本/S1写入生命周期。"""

    def __init__(self, stage):
        """只拦当前测试选定的一次或持续账本替换。"""
        self.stage, self.original = stage, os.replace
        self.journal_calls, self.fired = 0, False

    def __call__(self, source, destination, **options):
        """ledger/start/journal真正进入持久边界后抛异常。"""
        name = Path(destination).name
        if name == "ledger.json" and self.stage == "ledger_persistent":
            fail_write()
        if name == "ledger.json" and self.stage == "ledger" and not self.fired:
            self.fired = True
            fail_write()
        if name.startswith("showmatch-") and name.endswith(".json"):
            self.journal_calls += 1
            target = {"journal_io": 1, "start_io": 2}.get(self.stage)
            if self.journal_calls == target:
                fail_write()
        return self.original(source, destination, **options)


class PublicationFault:
    """只注入真实sidecar发布前/后失败，保留实际SQL与模型执行。"""

    def __init__(self, event, position):
        """保存公开追加入口和所选终局/暂停边界。"""
        self.original, self.event, self.position = (
            showmatch.append_showmatch_batch,
            event,
            position,
        )
        self.failures = 0

    def __call__(self, owner, expected, records, *args, **kwargs):
        """after失败也保留真实已提交记录，显式重试须去重核验。"""
        selected = any(record.type == self.event for record in records)
        if selected and self.position == "before":
            self.failures += 1
            fail_write()
        result = self.original(owner, expected, records, *args, **kwargs)
        if selected and self.position == "after":
            self.failures += 1
            fail_write()
        return result


def fail_opening_at(session, monkeypatch, stage):
    """原service/ledger/owner都真实；只注入选定初始化边界失败。"""
    if stage in ("ledger", "ledger_persistent", "journal_io", "start_io"):
        monkeypatch.setattr(os, "replace", OpeningReplaceFault(stage))
    elif stage == "seed":
        session.resources = replace(session.resources, seed=fail_write)
    elif stage == "header":
        monkeypatch.setattr(session, "_header", fail_write)
    elif stage == "journal":
        monkeypatch.setattr(showmatch, "create_showmatch_journal", fail_write)
    elif stage == "game":
        monkeypatch.setattr(showmatch_session, "ShowmatchGame", fail_write)
    else:
        _fail_opening_methods(session, monkeypatch, stage)


def _fail_opening_methods(session, monkeypatch, stage):
    if stage == "register":
        original = session.providers.register

        def registered(game):
            original(game)
            fail_write()

        monkeypatch.setattr(session.providers, "register", registered)
    elif stage == "launch":
        monkeypatch.setattr(session.driver, "start", fail_write)
    elif stage == "launch_after":
        original = session.driver.start

        def launched(game):
            original(game)
            fail_write()

        monkeypatch.setattr(session.driver, "start", launched)
    else:
        raise AssertionError(stage)
