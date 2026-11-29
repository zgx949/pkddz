"""agents 层可信提交绑定：复用 T20，仅区分提交工具名和决策键。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SubmissionBinding:
    """由可信组装指定，模型不能选择预算种类或覆盖现有请求键。"""

    tool_name: str
    decision_key: str

    def __post_init__(self) -> None:
        """只接受已冻结的两种工具方言。"""
        if (self.tool_name, self.decision_key) not in (
            ("submit_action", "turn_id"),
            ("submit_bid", "decision_id"),
        ):
            raise ValueError("未知提交绑定")


DEFAULT_SUBMISSION = SubmissionBinding("submit_action", "turn_id")
BID_SUBMISSION = SubmissionBinding("submit_bid", "decision_id")
