"""S3 append-only publication profile bound to real Python and service samples."""

import json
import runpy
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from tests.server.showmatch.showmatch_support import BOTS, bundle_at, finish, start

from pkddz.server.showmatch.showmatch_models import ShowmatchLive, ShowmatchStatus
from pkddz.show import ShowmatchTimeline

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def exported():
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(ROOT / "web/scripts"))
        module = runpy.run_path(str(ROOT / "web/scripts/export_contracts.py"))
        first = module["export_contracts"]()
        assert first == module["export_contracts"]()
        return first


def validator(name):
    schema = json.loads((ROOT / "web/src/shared/contracts.schema.json").read_text())
    schema["$ref"] = f"#/$defs/{name}"
    return Draft202012Validator(schema)


@pytest.mark.parametrize(
    ("name", "key", "model"),
    [
        ("ShowmatchTimeline", "timeline", ShowmatchTimeline),
        ("ShowmatchTimeline", "locked", ShowmatchTimeline),
        ("ShowmatchLive", "live", ShowmatchLive),
        ("ShowmatchStatus", "status", ShowmatchStatus),
    ],
)
def test_real_model_dump_samples(exported, name, key, model):
    sample = exported["showmatch_samples"][key]
    validator(name).validate(sample)
    assert model.model_validate(sample).model_dump(mode="json") == sample


@pytest.mark.parametrize("damage", ["mapping", "count", "bottom", "multiplier"])
def test_schema_and_python_semantic_boundary(exported, damage):
    sample = deepcopy(exported["showmatch_samples"]["timeline"])
    overlay = sample["segments"][0]["clips"][0]["payload"]
    if damage == "mapping":
        sample["segments"][1]["engine_to_physical"] = [0, 0, 2]
    if damage == "count":
        overlay["cards_left"][0] = 1
    if damage == "bottom":
        overlay["bottom_cards"] = "345"
    if damage == "multiplier":
        overlay["bid_multiplier"] = 7
    with pytest.raises(ValueError):
        ShowmatchTimeline.model_validate(sample)


async def test_service_envelope_matches_actual_s2_json(tmp_path, monkeypatch):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        session = bundle.showmatch.session
        validator("ShowmatchServiceStatus").validate(session.service_status())
        game = await start(bundle, players=BOTS)
        await finish(bundle, game.game_id)
        validator("ShowmatchServiceStatus").validate(session.service_status())
        live = await bundle.showmatch.source.read(game.game_id)
        validator("ShowmatchLive").validate(live.model_dump(mode="json"))
        assert model.requests == []
    finally:
        await bundle.close()
