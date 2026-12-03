"""engine 层活体竞叫边界：纯草稿先验证，记录与首次响应原子提交。"""

from collections.abc import Sequence
from typing import Literal

from pydantic import TypeAdapter

import pkddz.engine.bidding.bid_events as ev
from pkddz.engine.bidding.bid_observation import (
    canonical_play,
    query_result,
    show_result,
    verify_play,
)
from pkddz.engine.bidding.bid_reducer import apply_bid, fold_bid
from pkddz.engine.bidding.bid_state import (
    BidState,
    Submission,
    bid_response,
    bid_rules,
    budget_at,
    legal_actions,
    next_action,
    preflight_bid,
    validate_submission,
)
from pkddz.engine.events import Budget, Event
from pkddz.store import GameRecord, JsonObject, showmatch

__all__ = ["BidBatch", "BidBoundary", "bid_rules", "create_bid_record"]
_OBJECT = TypeAdapter(JsonObject)
_REQUEST_LIMIT = 64
_DEFAULT = Budget(time_left_ms=120000, queries_left=16, submits_left=2)


def create_bid_record(header: ev.Header, stamp: ev.Stamp) -> ev.BidRecord:
    """创建 seq0 严格新方言信封，交由 store 原子持久化。"""
    return ev.BidRecord(
        game_id=header.game_id,
        seq=0,
        ts=stamp.ts,
        game_clock_ms=stamp.game_clock_ms,
        type="ShowmatchCreated",
        payload={"header": header.model_dump(mode="json")},
    )


class BidBatch:
    """仅在本地可变的草稿；每条都走真实 reducer，失败不发布。"""

    def __init__(self, state: BidState, stamp: ev.Stamp) -> None:
        """绑定严格已折叠前缀及固定时间输入。"""
        self.state, self.stamp = state, stamp
        self.records: list[ev.BidRecord] = []

    def add(self, kind: str, payload: JsonObject) -> None:
        """验证类型、seq、时间和规则，不接触持久容器。"""
        record = ev.BidRecord(
            game_id=self.state.header.game_id,
            seq=len(self.state.records),
            ts=self.stamp.ts,
            game_clock_ms=self.stamp.game_clock_ms,
            type=kind,
            payload=showmatch.freeze_json(payload),
        )
        self.state = apply_bid(self.state, record)
        self.records.append(record)

    def deal(self, attempt: int) -> None:
        """只取 Header 已录三副之一，无 RNG 或 tournament 依赖。"""
        deal = self.state.header.dealset_json.deals[attempt]
        self.add(
            "BidDealStarted",
            {
                "deal_attempt": attempt,
                "deal_id": f"{self.state.header.dealset_id}:{attempt}",
                "first_actor": (self.state.header.first_caller + attempt) % 3,
                "hands": deal.model_dump(mode="json")["hands"],
                "bottom": deal.model_dump(mode="json")["bottom"],
            },
        )

    def settle(self) -> None:
        """动作之后唯一收口：有界重发、下个 decision 或锁定地主。"""
        if self.state.actor_seat is None and self.state.candidate_seat is None:
            self.add(
                "BidDealVoided",
                {"deal_attempt": self.state.deal_attempt, "reason": "all_no_call"},
            )
            if self.state.deal_attempt == self.state.header.max_redeals:
                self.add(
                    "ShowmatchStopped",
                    {"reason": "all_no_call_limit", "fault_physical_seat": None},
                )
                return
            self.deal(self.state.deal_attempt + 1)
        if self.state.actor_seat is not None:
            self.add(
                "BidDecisionOpened",
                {
                    "decision_id": self.state.decision_id + 1,
                    "phase": self.state.phase,
                    "actor_seat": self.state.actor_seat,
                    "legal_actions": list(legal_actions(self.state)),
                    "budget": _DEFAULT.model_dump(mode="json"),
                    "deadline_ms": self.stamp.game_clock_ms + _DEFAULT.time_left_ms,
                },
            )
            return
        self.lock_landlord()

    def lock_landlord(self) -> None:
        """封闭队列后以真实候选映射锁定地主。"""
        landlord = self.state.candidate_seat
        if landlord is None:
            raise ValueError("缺少候选地主")
        self.add(
            "BidLandlordLocked",
            {
                "deal_attempt": self.state.deal_attempt,
                "landlord_physical_seat": landlord,
                "engine_to_physical": [
                    landlord,
                    (landlord + 1) % 3,
                    (landlord + 2) % 3,
                ],
                "rob_count": self.state.rob_count,
                "base": 1,
                "bottom": list(self.state.bottom or ()),
            },
        )


class BidBoundary:
    """独占活体 owner 的 S1 API；没有 HTTP、token、SDK 或自动恢复入口。"""

    def __init__(self, owner: showmatch.JournalOwner) -> None:
        """仅接受已创建的活体 owner；只读 Journal 不能恢复此边界。"""
        self._owner = owner
        self._mutex = owner.mutex
        fold_bid(owner.journal.records)

    @property
    def state(self) -> BidState:
        """从当前已持久前缀重放，不用内存 after 值代替事实。"""
        return fold_bid(self._owner.journal.records)

    def _commit(
        self, batch: BidBatch, cache: showmatch.RequestCache | None = None
    ) -> BidState:
        caches: tuple[showmatch.RequestCache, ...] = ()
        if cache is not None:
            caches = (cache,)
        showmatch.append_showmatch_batch(
            self._owner,
            len(batch.state.records) - len(batch.records) - 1,
            batch.records,
            caches,
        )
        return self.state

    def start(self, stamp: ev.Stamp) -> BidState:
        """从 CREATED 开始已准备首副，不改牌组或 game_id。"""
        with self._mutex:
            batch = BidBatch(self.state, stamp)
            batch.deal(0)
            batch.settle()
            return self._commit(batch)

    def submit(self, seat: int, raw: JsonObject, stamp: ev.Stamp) -> JsonObject:
        """可信物理席提交；本人同请求重放优先于暂停、跨副和终态。"""
        if type(seat) is not int or seat not in (0, 1, 2):
            raise ValueError("无效物理席")
        args = _OBJECT.validate_json(showmatch.canonical_json(raw))
        with self._mutex:
            state = self.state
            replay = self._replay(state, seat, args)
            if replay is not None:
                return replay
            error = preflight_bid(state, seat, stamp)
            if error is not None:
                return bid_response(state, error)
            return self._submit(state, seat, args, stamp)

    def _replay(
        self, state: BidState, seat: int, args: JsonObject
    ) -> JsonObject | None:
        request_id = args.get("request_id")
        for cache in self._owner.journal.request_cache:
            if cache.request_id == request_id:
                if (
                    cache.physical_seat != seat
                    or cache.input_digest != showmatch.digest(args)
                ):
                    return bid_response(state, "REQUEST_CONFLICT")
                return _OBJECT.validate_python(showmatch.thaw_json(cache.response))
        return None

    def _submit(
        self, state: BidState, seat: int, args: JsonObject, stamp: ev.Stamp
    ) -> JsonObject:
        submission, error = validate_submission(state, args)
        budget = budget_at(state, stamp)
        if budget is None:
            raise ValueError("缺少当前预算")
        action = None
        if error is None and submission is not None:
            action = submission.action
        response = bid_response(state, error, action, attempts=budget.submits_left - 1)
        batch = BidBatch(state, stamp)
        tool_seq = len(state.records)
        batch.add(
            "BidToolCalled",
            {
                "decision_id": state.decision_id,
                "physical_seat": seat,
                "tool": "submit_bid",
                "args": args,
                "ok": error is None,
                "ms": 0,
                "response": response,
            },
        )
        if action is not None and submission is not None:
            _accept(batch, seat, submission)
            batch.settle()
        elif budget.submits_left == 1:
            batch.add(
                "ShowmatchStopped",
                {"reason": "tool_budget", "fault_physical_seat": seat},
            )
        cache = _cache(seat, args, response, tool_seq)
        self._commit(batch, cache)
        return _OBJECT.validate_json(showmatch.canonical_json(response))

    def query(
        self,
        seat: int,
        tool: Literal["get_bid_observation", "get_bid_rules"],
        stamp: ev.Stamp,
    ) -> showmatch.FrozenJson:
        """当前席查询照计预算；禁止非本人旁路额外查询。"""
        with self._mutex:
            state = self.state
            if preflight_bid(state, seat, stamp) is not None:
                raise ValueError("查询未准入")
            response = query_result(state, seat, tool, stamp)
            batch = BidBatch(state, stamp)
            batch.add(
                "BidToolCalled",
                {
                    "decision_id": state.decision_id,
                    "physical_seat": seat,
                    "tool": tool,
                    "args": {},
                    "ok": True,
                    "ms": 0,
                    "response": response,
                },
            )
            self._commit(batch)
            return showmatch.freeze_json(response)

    def suspend(self, stamp: ev.Stamp, cause: str = "manual") -> BidState:
        """持久冻结同一决策与余额；比赛时间由可信调用者先排干并冻结。"""
        with self._mutex:
            state = self.state
            decision = None
            if state.decision_open:
                decision = state.decision_id
            batch = BidBatch(state, stamp)
            batch.add(
                "ShowmatchSuspended",
                {
                    "phase": state.phase,
                    "decision_id": decision,
                    "play_turn_id": None,
                    "cause": cause,
                    "remaining_budget": _budget_json(budget_at(state, stamp)),
                },
            )
            return self._commit(batch)

    def resume(
        self,
        stamp: ev.Stamp,
        *,
        spending_blocked: bool = False,
        pending_audit: bool = False,
    ) -> BidState:
        """同活体恢复当前暂停，不增预算；共享费用/审计封锁由 S2 注入。"""
        with self._mutex:
            if type(spending_blocked) is not bool or type(pending_audit) is not bool:
                raise ValueError("费用边界必须是 bool")
            if spending_blocked or pending_audit:
                raise ValueError("费用或待审计封锁")
            batch = BidBatch(self.state, stamp)
            batch.add(
                "ShowmatchResumed", {"suspension_seq": batch.state.suspension_seq}
            )
            return self._commit(batch)

    def stop(self, stamp: ev.Stamp) -> BidState:
        """停止本次表演，不伪造任何旧 GameForfeited 或正式积分。"""
        with self._mutex:
            batch = BidBatch(self.state, stamp)
            batch.add(
                "ShowmatchStopped", {"reason": "manual", "fault_physical_seat": None}
            )
            return self._commit(batch)

    def prepare_play(self, stamp: ev.Stamp) -> BidState:
        """只落确定预期摘要；正式 store 事务由可信外部调用者执行。"""
        with self._mutex:
            batch = BidBatch(self.state, stamp)
            facts = canonical_play(batch.state, stamp)
            batch.add(
                "PlayPrepared",
                {
                    "canonical_digest": facts.canonical_digest,
                    "deal_id": facts.game.deal_id,
                    "engine_seat_map": dict(facts.game.seat_map),
                    "engine_to_physical": list(batch.state.engine_to_physical or ()),
                },
            )
            return self._commit(batch)

    def attach_play(
        self, game: GameRecord, events: Sequence[Event], stamp: ev.Stamp
    ) -> BidState:
        """仅当真实 canonical prefix 与 Prepared 逐字段相符时挂接。"""
        with self._mutex:
            batch = BidBatch(self.state, stamp)
            if verify_play(batch.state, game, events) != "bridge_unconfirmed":
                raise ValueError("不允许重复挂接")
            prepared = batch.state.prepared
            if prepared is None:
                raise ValueError("缺少准备事实")
            batch.add(
                "PlayAttached",
                {
                    "canonical_digest": prepared.canonical_digest,
                    "engine_seq": 1,
                },
            )
            return self._commit(batch)

    def finish(
        self, game: GameRecord, events: Sequence[Event], stamp: ev.Stamp
    ) -> BidState:
        """真实 fold 完成出牌或判负后追加表演结算声明，正式 scores 不变。"""
        with self._mutex:
            batch = BidBatch(self.state, stamp)
            verify_play(batch.state, game, events)
            result = show_result(batch.state, events)
            if result is None:
                raise ValueError("停止的表演没有终局积分")
            batch.add("ShowmatchFinished", result.model_dump(mode="json"))
            return self._commit(batch)


def _accept(batch: BidBatch, seat: int, submission: Submission) -> None:
    after = next_action(batch.state, seat, submission.action)
    batch.add(
        "BidActionAccepted",
        {
            **submission.model_dump(mode="json"),
            "deal_attempt": batch.state.deal_attempt,
            "physical_seat": seat,
            "candidate_after": after.candidate_seat,
            "rob_count_after": after.rob_count,
        },
    )


def _cache(
    seat: int, args: JsonObject, response: JsonObject, tool_seq: int
) -> showmatch.RequestCache | None:
    request_id = args.get("request_id")
    if not isinstance(request_id, str) or not 1 <= len(request_id) <= _REQUEST_LIMIT:
        return None
    return showmatch.RequestCache(
        physical_seat=seat,
        request_id=request_id,
        input_digest=showmatch.digest(args),
        response=showmatch.freeze_json(response),
        record_seq=tool_seq,
    )


def _budget_json(budget: Budget | None) -> JsonObject | None:
    if budget is None:
        return None
    return budget.model_dump(mode="json")
