"""agents 层四查询工具的可见信息投影；不计费、不写事件、不读取对手牌。"""

from collections import Counter

from pkddz.agents.tooling.tool_models import (
    GetCardCounterResult,
    GetRulesResult,
    LegalAction,
    ListLegalActionsArgs,
    ListLegalActionsResult,
    Observation,
)
from pkddz.core import (
    EMPTY_COUNTS,
    RANK_SYMBOLS,
    Move,
    RulesConfig,
    classify,
    legal_moves,
    parse,
)
from pkddz.engine import EventRulesConfig

ORDER_NOTE = "按牌型、主牌点数、带牌点数升序排列，顺序不代表优劣"
COUNTER_NOTE = "unseen_by_me = 54 − 我的手牌 − 已出牌，是两名对手合计（含队友）的剩余"
_NORMAL_RANKS = 13
_NORMAL_COPIES = 4
_RULES_TEXT = (
    "正式赛固定座位0为地主，地主20张、农民各17张，底牌公开且已含于地主手牌。"
    "牌面按3456789TJQKA2XD升序；T为10、X为小王、D为大王，PASS为不出。"
    "同型同长比较主牌点数，炸弹压非炸弹，王炸最大。顺子、连对、飞机主体不能含2或王。"
    "合法牌型包括单张、对子、三张、三带一、三带二、顺子、连对、飞机及其带牌、"
    "四带二、炸弹和王炸，地方规则开关以本局rules_config为准。"
    "首出必须出牌，连续两家PASS后最近出牌者重新首出，先出完的一方获胜。"
    "每回合允许一次非法动作纠正，第二次非法动作判负。"
    "模型只接收本人手牌与公开历史；台词、表情和理由不进入玩家观测。"
)


def rules_result(version: str, config: EventRulesConfig) -> GetRulesResult:
    """返回本局冻结规则配置和确定的文字说明，不提供策略建议。"""
    return GetRulesResult(
        rules_version=version,
        rules_config=config,
        scoring="正式赛：地主 ±2，农民各 ±1，不计倍数",
        budget_policy=(
            "每回合120000毫秒、16次查询、2次提交；失败调用亦计数。"
            "非本人回合每局每座位10次查询，不扣当前行动者的回合预算。"
            "可信重复重放及未准入提交预检不重复扣费或落事件，平台故障暂停并退还对应调用。"
        ),
        text=_RULES_TEXT,
    )


def _moves(observed: Observation, rules: RulesConfig) -> list[Move]:
    hand = EMPTY_COUNTS
    if observed.my_hand:
        hand = parse(observed.my_hand)
    previous = None
    if observed.last_move is not None:
        previous = classify(parse(observed.last_move.text), rules)
    return legal_moves(hand, previous, rules)


def legal_actions_result(
    observed: Observation, config: EventRulesConfig, args: ListLegalActionsArgs
) -> ListLegalActionsResult:
    """保留 core.legal_moves 的完整固定顺序；先过滤，再计数和分页。"""
    moves = _moves(observed, RulesConfig(**config.model_dump()))
    if args.kind is not None:
        moves = [move for move in moves if move.kind == args.kind]
    start = (args.page - 1) * args.page_size
    return ListLegalActionsResult(
        total=len(moves),
        page=args.page,
        page_size=args.page_size,
        order_note=ORDER_NOTE,
        actions=[
            LegalAction(kind=move.kind, text=move.text)
            for move in moves[start : start + args.page_size]
        ],
        kinds_summary=dict(Counter(move.kind for move in moves)),
    )


def counter_result(observed: Observation) -> GetCardCounterResult:
    """公开底牌已属于地主手牌/已出牌，不能再次减去而破坏对手总数。"""
    played: Counter[str] = Counter()
    for entry in observed.history:
        if entry.text != "PASS":
            played.update(entry.text)
    hand = Counter(observed.my_hand)
    unseen = {
        symbol: _copies(rank) - hand[symbol] - played[symbol]
        for rank, symbol in enumerate(RANK_SYMBOLS)
    }
    return GetCardCounterResult(
        played={symbol: played[symbol] for symbol in RANK_SYMBOLS},
        unseen_by_me=unseen,
        note=COUNTER_NOTE,
    )


def _copies(rank: int) -> int:
    if rank < _NORMAL_RANKS:
        return _NORMAL_COPIES
    return 1
