"""Offline real-browser fixture: production UI/HTTP, intercepted SDK and local WAV."""

import argparse
import asyncio
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from tests.agents.tooling.tool_support import Clock
from tests.server.arena_support import LocalSpeech
from tests.server.bootstrap.serve_support import (
    REFEREE,
    fixture_manifest,
    write_manifest,
)
from tests.server.roles.test_persona_drama import DramaticShowmatch
from tests.server.showmatch.showmatch_sdk_support import KEY

from pkddz.agents import sdk
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.serve import ServeDependencies, create_serve_app


async def run_fixture(port: int) -> None:
    """Bind only a dedicated fixture port; never load local manifests or live keys."""
    root = Path(tempfile.mkdtemp(prefix="item102-browser-")).resolve()
    path, document = fixture_manifest(root)
    (root / "journals").mkdir(mode=0o700)
    document["port"] = port
    document["web_dist"] = str(Path(__file__).resolve().parents[3] / "web/dist")
    document["arena"] = {
        "ledger_path": "ledger.json",
        "api_key_env": "PKDDZ_TEST_ITEM102_BROWSER",
        "budget_limit_enabled": False,
        "deal_animation_ms": 1800,
    }
    document["showmatch"] = {"journal_dir": "journals"}
    model = DramaticShowmatch(landlord=2)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PKDDZ_TEST_ITEM102_BROWSER", KEY)
        patch.setattr(sdk, "create_deepseek_provider", model.factory)
        bundle = create_serve_app(
            load_manifest(write_manifest(path, document)),
            REFEREE,
            dependencies=ServeDependencies(clock=Clock(), tts=LocalSpeech(root)),
        )
        await bundle.start()
        session = bundle.showmatch.session
        session.resources = replace(session.resources, seed=lambda: "s2")
        model.session = None  # The same fake serves classic and showmatch owners.
        sys.stdout.write(f"Isolated fixture root: {root}\n")
        sys.stdout.flush()
        try:
            await uvicorn.Server(
                uvicorn.Config(
                    bundle.app,
                    host="127.0.0.1",
                    port=port,
                    lifespan="off",
                    log_level="warning",
                )
            ).serve()
        finally:
            await bundle.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=19472)
    arguments = parser.parse_args()
    if arguments.port == 8427:
        parser.error("Production port is not allowed")
    asyncio.run(run_fixture(arguments.port))
