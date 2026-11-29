"""agents 层 bid-v1 参数仅绑定 S1 真实模型，不另建竞叫规则。"""

from pkddz.engine import bid_state
from pkddz.store import showmatch

SubmitBidArgs = bid_state.Submission
BidResponse = bid_state.BidResponse


class EmptyBidArgs(showmatch.ShowModel):
    """两种查询都不接受任何身份、seed 或牌组参数。"""
