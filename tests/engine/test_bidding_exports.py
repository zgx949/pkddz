"""S1 根模块身份、正式 fold/apply 与独立子进程冷导入契约。"""

import asyncio
import json
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest
from event_fixtures import farmer_win_events, landlord_win_events
from test_bidding_state import STAMP, header

from pkddz import engine, store

OLD_EXPORTS = (
    "ActionPlayed",
    "ActionPlayedPayload",
    "ActionRejected",
    "ActionRejectedPayload",
    "AfterCommit",
    "Budget",
    "BudgetClock",
    "BudgetClockError",
    "BudgetError",
    "BudgetExhaustedError",
    "CallKind",
    "CallOutcome",
    "CallStatus",
    "Dealt",
    "DealtPayload",
    "Event",
    "EventRulesConfig",
    "ExecutionContext",
    "FoldError",
    "GameBoundaryError",
    "GameCreated",
    "GameCreatedPayload",
    "GameEngine",
    "GameFinished",
    "GameFinishedPayload",
    "GameForfeited",
    "GameForfeitedPayload",
    "GameState",
    "GameStatus",
    "MillisecondClock",
    "ObservationError",
    "OffTurnQueries",
    "Presentation",
    "Reservation",
    "Seat",
    "SubmissionResult",
    "SuspendCause",
    "ToolCall",
    "ToolCalled",
    "ToolCalledPayload",
    "TurnBudget",
    "TurnResumed",
    "TurnResumedPayload",
    "TurnStarted",
    "TurnStartedPayload",
    "TurnSuspended",
    "TurnSuspendedPayload",
    "WireMove",
    "apply",
    "build_observation",
    "build_referee_view",
    "fold",
    "remaining_budget",
    "sample_clock",
    "start_clock",
)
NEW_EXPORTS = ("bid_events", "bid_game", "bid_observation", "bid_reducer", "bid_state")
OLD_LEAVES = (
    "pkddz.engine.budget",
    "pkddz.engine.events",
    "pkddz.engine.play.game",
    "pkddz.engine.play.game_context",
    "pkddz.engine.observation",
    "pkddz.engine.state",
)
IMPORT_ORDERS = (
    "import pkddz.engine\nimport pkddz.store",
    "import pkddz.store\nimport pkddz.engine",
    "import pkddz.engine.bidding.bid_events\nimport pkddz.store",
    "import pkddz.engine.bidding.bid_state\nimport pkddz.store.audit.showmatch_audit",
    "import pkddz.engine.bidding.bid_observation\nimport pkddz.store.showmatch",
    "import pkddz.engine.bidding.bid_reducer\nimport pkddz.store",
    "import pkddz.engine.bidding.bid_game\nimport pkddz.store.audit.showmatch_audit",
    "import pkddz.store.showmatch\nimport pkddz.engine.bidding.bid_game",
    "import pkddz.store.audit.showmatch_audit\nimport pkddz.engine.bidding.bid_reducer",
)
COLD_GUARD = """
import json
import os
import sys
from pathlib import Path
from types import ModuleType

counts = dict(sqlite=0, network=0, dotenv=0, filesystem=0)
reads = []

def deny(kind):
    counts[kind] += 1
    raise AssertionError('cold import business IO: ' + kind)

def opened(args):
    path, mode, flags = args
    if isinstance(path, (str, bytes)):
        name = Path(os.fsdecode(path)).name
        if name == '.env' or name.startswith('.env.'):
            deny('dotenv')
        reads.append(name)
    if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        deny('filesystem')

def guarded(event, args):
    if event == 'sqlite3.connect':
        deny('sqlite')
    if event in ('socket.connect', 'socket.bind', 'socket.getaddrinfo'):
        deny('network')
    if event == 'open':
        opened(args)
    if event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.rename', 'os.link',
                 'os.symlink', 'os.chmod', 'os.chown', 'os.truncate', 'os.utime',
                 'subprocess.Popen', 'os.system'):
        deny('filesystem')

assert not any(name.startswith('pkddz') for name in sys.modules)
sys.addaudithook(guarded)
"""
COLD_CHECKS = """
from pkddz import engine, store

for root in (engine, store):
    assert all(hasattr(root, name) for name in root.__all__)
for name in ('bid_events', 'bid_state', 'bid_observation', 'bid_reducer', 'bid_game'):
    module = getattr(engine, name)
    assert isinstance(module, ModuleType)
    assert module is sys.modules['pkddz.engine.bidding.' + name]
for name, module_path in (
    ('showmatch', 'pkddz.store.showmatch'),
    ('showmatch_audit', 'pkddz.store.audit.showmatch_audit'),
):
    assert getattr(store, name) is sys.modules[module_path]
assert all(module.ev is engine.bid_events for module in
           (engine.bid_state, engine.bid_observation, engine.bid_reducer,
            engine.bid_game))
forbidden = ('pkddz.agents', 'pkddz.server', 'pkddz.tournament', 'openai',
             'anthropic', 'google.genai', 'mcp', 'fastapi', 'uvicorn')
unexpected = [name for name in sys.modules
              if any(name == root or name.startswith(root + '.')
                     for root in forbidden)]
assert not unexpected, unexpected
assert counts == dict(sqlite=0, network=0, dotenv=0, filesystem=0)
assert reads, 'real cold import must load dependency files'
print(json.dumps(dict(counts=counts, read_count=len(reads),
                     optional_modules=unexpected, module_identity=True)))
"""


def test_engine_export_delta_and_original_objects():
    assert tuple(engine.__all__) == (*OLD_EXPORTS, *NEW_EXPORTS)
    assert len(engine.__all__) == len(set(engine.__all__))
    for name in OLD_EXPORTS:
        assert_original_object(name)


def assert_original_object(name):
    assert any(
        getattr(engine, name) is vars(sys.modules[leaf]).get(name)
        for leaf in OLD_LEAVES
    )


@pytest.mark.parametrize("name", NEW_EXPORTS)
def test_engine_exports_real_submodules_without_flattening(name):
    module = getattr(engine, name)
    assert isinstance(module, ModuleType)
    assert module is sys.modules[f"pkddz.engine.bidding.{name}"]
    flattened = set(module.__all__) - set(OLD_EXPORTS) - set(NEW_EXPORTS)
    assert not flattened.intersection(vars(engine))


@pytest.mark.parametrize("make_events", [landlord_win_events, farmer_win_events])
def test_original_root_fold_and_apply_finish_formal_games(make_events):
    events = make_events()
    expected = engine.fold(events)
    actual = None
    for event in events:
        actual = engine.apply(actual, event)
    assert actual == expected
    assert isinstance(actual, engine.GameState)
    assert actual.status is engine.GameStatus.FINISHED
    assert actual.result is events[-1]
    assert sum(actual.result.payload.scores) == 0


def test_public_s1_modules_start_fold_and_observe_real_dealset(tmp_path):
    created = engine.bid_game.create_bid_record(header(), STAMP)
    owner = store.showmatch.create_showmatch_journal(tmp_path / "bid", created)
    game = engine.bid_game.BidBoundary(owner)
    game.start(STAMP)
    snapshot = game.state
    assert isinstance(snapshot, engine.bid_state.BidState)
    assert isinstance(snapshot.header, engine.bid_events.Header)
    assert engine.bid_reducer.fold_bid(owner.journal.records) == snapshot
    observation = engine.bid_observation.bid_observation(
        snapshot, snapshot.actor_seat, STAMP
    )
    assert observation.legal_actions == ("call", "no_call")
    assert len(observation.my_hand) == 17
    assert observation.bottom_cards is None
    owner.close()


@pytest.mark.parametrize("order", IMPORT_ORDERS)
def test_cold_roots_and_each_submodule_have_no_business_io(tmp_path, order):
    before = set(tmp_path.iterdir())
    code, output, errors = asyncio.run(cold_import(tmp_path, order))
    assert code == 0, errors
    assert set(tmp_path.iterdir()) == before
    receipt = json.loads(output)
    assert receipt["counts"] == dict(sqlite=0, network=0, dotenv=0, filesystem=0)
    assert receipt["read_count"] > 0
    assert receipt["optional_modules"] == []
    assert receipt["module_identity"] is True
    (tmp_path / "cold-import.json").write_text(output)


@pytest.mark.parametrize(
    "operation",
    [
        "import sqlite3\nsqlite3.connect(':memory:')",
        "os.mkdir('unexpected-business-directory')",
        "open('unexpected-business-file', 'w')",
    ],
)
def test_cold_guard_rejects_business_mutations_before_io(tmp_path, operation):
    code, _output, errors = asyncio.run(cold_import(tmp_path, operation))
    assert code != 0
    assert "cold import business IO" in errors
    assert list(tmp_path.iterdir()) == []


async def cold_import(directory, order):
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = os.pathsep.join(
        (str(Path(__file__).resolve().parents[2] / "src"), str(Path.cwd()))
    )
    script = "\n".join((COLD_GUARD, order, COLD_CHECKS))
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-B",
        "-c",
        script,
        cwd=directory,
        env=environment,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(20):
            output, errors = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    return process.returncode, output.decode(), errors.decode()
