"""真实CallAudit sidecar后端使用与cap/审计失败验证。"""

from tests.server.showmatch.showmatch_support import BOTS, bundle_at, finish, start

from pkddz.agents import AuditConfig, AuditSink
from pkddz.server.showmatch.showmatch_history import reconcile


def test_default_sink_stays_none_and_protocol_is_public():
    assert AuditConfig.__dataclass_fields__["sink"].default is None
    assert AuditSink.__module__ == "pkddz.agents.audit.agent_logging"


async def test_bot_play_audits_do_not_become_paid_started_or_break_reconcile(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        result = await start(bundle, players=BOTS)
        game = await finish(bundle, result.game_id)
        assert game.error is None
        assert model.requests == []
        assert not any(
            r.type in ("BidRequestStarted", "BidCallAudited")
            for r in game.owner.journal.records
        )
        assert bundle.arena.ledger.game(result.game_id)[0] == 0
        reconcile(
            bundle.arena.ledger, bundle.database.path, bundle.showmatch.session.config
        )
        assert bundle.arena.ledger.spent == 0
    finally:
        await bundle.close()
