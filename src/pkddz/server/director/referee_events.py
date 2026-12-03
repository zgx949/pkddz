"""T24 已提交事件的按局前缀核验与发布游标，不修改 engine/store 事实。"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pkddz.engine import Event, GameState
from pkddz.server.director.referee_models import RefereeError


@dataclass(frozen=True)
class EventSource:
    """真实持久化快照入口；仅向发布器提供已 fold 的事实。"""

    load: Callable[[str], GameState]
    snapshot: Callable[[], Sequence[GameState]]


class EventJournal:
    """hub 发送锁内使用的可变按局记录；比较完整内容，不能静默吞矛盾 seq。"""

    def __init__(self, source: EventSource | None) -> None:
        """绑定真实事实源；独立 hub 无源时只接受连续可信事件。"""
        self._source = source
        self._history: dict[str, tuple[Event, ...]] = {}
        self._anchored = False

    def anchor(self) -> None:
        """首个导演连接前记录既有历史；HTTP 提供历史，WS 推送此后的提交。"""
        if self._anchored:
            return
        if self._source is not None:
            for state in self._source.snapshot():
                self._check(state.events)
                self._history[state.created.game_id] = state.events
        self._anchored = True

    def observe(self, state: GameState) -> None:
        """控制执行前注册基线；已有流只能校验，不能把未发布新事件跳过去。"""
        game_id = state.created.game_id
        self._check(state.events)
        if game_id not in self._history and not self._anchored:
            self._history[game_id] = state.events

    def committed(self, event: Event) -> tuple[Event, ...]:
        """外部提交 hook 统一读取真实前缀，补齐较早提交后才到达的通知。"""
        if self._source is not None:
            state = self._source.load(event.game_id)
            if event.seq >= len(state.events) or state.events[event.seq] != event:
                raise RefereeError(503, "Event does not match committed facts")
            return state.events[: event.seq + 1]
        previous = self._history.get(event.game_id, ())
        if event.seq < len(previous):
            if previous[event.seq] != event:
                raise RefereeError(503, "Conflicting published event")
            return previous
        if event.seq != len(previous):
            raise RefereeError(503, "Missing committed event prefix")
        return (*previous, event)

    def pending(self, state: GameState) -> tuple[Event, ...]:
        """验证返回状态确是持久化前缀；返回尚未发布的完整连续后缀。"""
        events = state.events
        if self._source is not None:
            actual = self._source.load(state.created.game_id).events
            if actual[: len(events)] != events:
                raise RefereeError(503, "Invalid committed event prefix")
        return self.suffix(events)

    def suffix(self, events: tuple[Event, ...]) -> tuple[Event, ...]:
        """完整前缀比较后按局取增量，重复通知不重复发送。"""
        self._check(events)
        game_id = events[0].game_id
        return events[len(self._history.get(game_id, ())) :]

    def record(self, event: Event) -> None:
        """在有序 fanout 后记录此事实；同一发送锁避免两个入口重复选择后缀。"""
        self._history[event.game_id] = (*self._history.get(event.game_id, ()), event)

    def _check(self, events: tuple[Event, ...]) -> None:
        if not events:
            raise RefereeError(503, "Empty committed event prefix")
        previous = self._history.get(events[0].game_id, ())
        common = min(len(events), len(previous))
        if events[:common] != previous[:common]:
            raise RefereeError(503, "Conflicting committed event prefix")
