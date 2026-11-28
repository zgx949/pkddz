"""agents 工具的局级非本回合配额恢复，只消费可信 ToolCalled/TurnStarted 事实。"""

from pkddz.engine import GameState, OffTurnQueries, Seat, ToolCalled, TurnStarted


def restore_off_turn(state: GameState) -> dict[Seat, OffTurnQueries]:
    """恢复每局每座位10次额度；重建会话或运行时不能清零已落盘调用。"""
    used = dict.fromkeys(Seat, 0)
    active = None
    for event in state.events:
        if isinstance(event, TurnStarted):
            active = event.payload.seat
        if isinstance(event, ToolCalled) and event.payload.seat != active:
            used[event.payload.seat] += 1
    return {seat: _restore(used[seat]) for seat in Seat}


def _restore(used: int) -> OffTurnQueries:
    account = OffTurnQueries()
    for number in range(used):
        call_id = f"restored-off-turn-{number}"
        account.reserve(call_id)
        account.commit(call_id, reason="已持久化非本回合查询")
    return account
