import asyncio
from decimal import Decimal

from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.providers.test_model_turn_fallback import rejected


async def test_running_game_notice_and_token_free_audit_show_real_http_error(
    tmp_path, monkeypatch
):
    fake = FakeDeepSeek()
    original = fake.handle
    entered, release = asyncio.Event(), asyncio.Event()

    async def handle(request):
        response = await original(request)
        if len(fake.requests) == 1:
            return rejected(request)
        if len(fake.requests) == 2:
            entered.set()
            await release.wait()
        return response

    fake.handle = handle
    bundle, _speech = await arena_bundle(
        tmp_path,
        monkeypatch,
        fake=fake,
        changes={
            "game_cap_usd": "10",
            "total_cap_usd": "100",
        },
    )
    try:
        created = await bundle.arena.create(
            ("deepseek", "greedy_bot", "greedy_bot"), 60, Decimal("10")
        )
        await asyncio.wait_for(entered.wait(), 2)
        await inspect_notice(bundle, created["active_game_id"])
    finally:
        release.set()
        await bundle.close()


async def inspect_notice(bundle, game_id):
    async with client(bundle) as http:
        state = (await http.get("/api/arena/status")).json()
        page = await http.get(f"/api/arena/audit/games/{game_id}/llm-calls")
    assert state["status"] == "running"
    assert state["error"] == (
        "HTTP 400 (invalid_request_error/content_filter): "
        "This turn was rejected by upstream policy."
    )
    assert page.status_code == 200 and "This turn was rejected" in page.text
    errors = [
        item["error"]["summary"] for item in page.json()["items"] if item["error"]
    ]
    assert state["error"] in errors
