import multiprocessing

from stats_import_probe import check_import

from pkddz import stats
from pkddz.stats import bootstrap, scoreboard

EXPECTED_BOOTSTRAP = ("BootstrapConfig", "ConfidenceInterval", "bootstrap_mean")
EXPECTED_SCOREBOARD = (
    "AgentScore",
    "Diagnostic",
    "GameSnapshot",
    "RecordedUsage",
    "Scoreboard",
    "StatsError",
    "TeammateRate",
    "WinRate",
    "snapshot_game",
    "build_scoreboard",
    "render_markdown",
    "render_csv",
    "render_json",
)


def test_exact_sixteen_public_exports_preserve_object_identity():
    assert stats.__all__ == sorted((*EXPECTED_BOOTSTRAP, *EXPECTED_SCOREBOARD))
    for name in EXPECTED_BOOTSTRAP:
        assert getattr(stats, name) is getattr(bootstrap, name)
    for name in EXPECTED_SCOREBOARD:
        assert getattr(stats, name) is getattr(scoreboard, name)


def test_fresh_root_import_does_not_write_or_start_network_or_process():
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=check_import, args=(sender,))
    process.start()
    sender.close()
    try:
        assert receiver.poll(20)
        assert receiver.recv() == "ok"
        process.join(timeout=20)
        assert process.exitcode == 0
    finally:
        receiver.close()
        if process.is_alive():
            process.terminate()
            process.join(timeout=20)
