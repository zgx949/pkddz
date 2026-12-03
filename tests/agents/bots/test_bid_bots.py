"""本地Bot同样经真实T11工具生命周期，不生成模型Started/Audited。"""

from tests.show.showmatch_fixtures import BidTable, policy

from pkddz.agents import TurnOutcome
from pkddz.agents.bots import bid_bots


async def test_real_local_bot_uses_submit_binding_and_no_model_audits(tmp_path):
    table = BidTable(tmp_path / "bid.json")
    try:
        before = table.runtime.budget.snapshot()
        result = await bid_bots.run_bid_bot(
            bid_bots.BidBotTurn(
                table.runtime, table.gate, table.gate.observation(), policy()
            )
        )
        assert result is TurnOutcome.ACCEPTED
        assert table.runtime.budget.snapshot().submits_left == before.submits_left - 1
        kinds = [record.type for record in table.owner.journal.records]
        assert "BidToolCalled" in kinds and "BidActionAccepted" in kinds
        assert "BidRequestStarted" not in kinds and "BidCallAudited" not in kinds
    finally:
        table.close()
