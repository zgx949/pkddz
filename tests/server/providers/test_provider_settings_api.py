"""Item103 本机供应商配置、安全输入、只写密钥与重启恢复。"""

import json
import stat

import pytest
from tests.server.arena_support import KEY, FakeDeepSeek, arena_bundle, client

from pkddz.server.providers.provider_models import ProviderUpdates, ProviderViews
from pkddz.server.providers.provider_settings import ProviderSettings

URL = "/api/arena/providers"
NEW_KEY = "synthetic-item103-write-only-key"


def update(**fields):
    return {
        "providers": [
            {
                "kind": "deepseek",
                "model_id": "deepseek-flash",
                "base_url": "https://api.deepseek.com",
                **fields,
            }
        ]
    }


async def test_actual_defaults_private_projection_and_restart(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    try:
        async with client(bundle) as http:
            original = await http.get(URL)
            providers = original.json()["providers"]
            assert [item["kind"] for item in providers] == [
                "deepseek",
                "openai",
                "claude",
                "gemini",
            ]
            assert providers[0]["model_id"] == bundle.arena.config.model_id
            assert (
                providers[0]["configured"] and providers[0]["pricing_mode"] == "priced"
            )
            assert original.headers["cache-control"] == "no-store"
            saved = await http.post(
                URL,
                json=update(
                    model_id=" unit/model-v2 ",
                    base_url="https://unit.example:9443/",
                    api_key=NEW_KEY,
                ),
            )
            assert saved.status_code == 200
            entry = saved.json()["providers"][0]
            assert (
                entry["model_id"] == "unit/model-v2"
                and entry["base_url"] == "https://unit.example:9443"
            )
            assert entry["pricing_mode"] == "unpriced"
            assert NEW_KEY not in saved.text and KEY not in original.text
            assert str(tmp_path) not in saved.text
        assert_restored(bundle)
    finally:
        await bundle.close()


def assert_restored(bundle):
    settings = bundle.arena.provider_settings
    assert stat.S_IMODE(settings.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(settings.keys_path.stat().st_mode) == 0o600
    assert NEW_KEY not in settings.path.read_text()
    restored = ProviderSettings(bundle.arena.config, KEY)
    assert restored.public() == settings.public()
    assert restored.current["deepseek"].api_key.get_secret_value() == NEW_KEY


@pytest.mark.parametrize(
    "base_url", ["https://api.deepseek.com/v1/", "https://api.deepseek.com:443"]
)
async def test_official_origin_aliases_keep_verified_pricing(
    tmp_path, monkeypatch, base_url
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    try:
        async with client(bundle) as http:
            response = await http.post(URL, json=update(base_url=base_url))
            assert response.status_code == 200
            assert response.json()["providers"][0]["pricing_mode"] == "priced"
    finally:
        await bundle.close()


@pytest.mark.parametrize("empty", [None, ""])
async def test_empty_key_keeps_original_and_new_key_is_not_in_errors(
    tmp_path, monkeypatch, empty
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    try:
        async with client(bundle) as http:
            response = await http.post(URL, json=update(api_key=empty))
            assert response.status_code == 200
            assert (
                bundle.arena.provider_settings.current[
                    "deepseek"
                ].api_key.get_secret_value()
                == KEY
            )
            invalid = await http.post(
                URL, json=update(api_key=NEW_KEY + "\nAuthorization: secret")
            )
            assert invalid.status_code == 422
            assert NEW_KEY not in invalid.text and "Authorization" not in invalid.text
    finally:
        await bundle.close()


@pytest.mark.parametrize(
    "field,value",
    [
        ("model_id", ""),
        ("model_id", "../model"),
        ("model_id", "abc\nmodel"),
        ("model_id", "x" * 129),
        ("model_id", "model?key=secret"),
        ("base_url", "http://public.example"),
        ("base_url", "http://127.0.0.2"),
        ("base_url", "https://user:private@unit.example"),
        ("base_url", "https://unit.example?key=private"),
        ("base_url", "https://unit.example#private"),
        ("base_url", "https://unit.example/../v1"),
        ("base_url", "https://unit.example/%2e%2e/v1"),
        ("base_url", "https://unit.example\n/private"),
        ("base_url", "ftp://unit.example"),
        ("base_url", "https:///missing"),
    ],
)
async def test_invalid_configuration_is_atomic_and_does_not_echo(
    tmp_path, monkeypatch, field, value
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    try:
        async with client(bundle) as http:
            before = (await http.get(URL)).json()
            response = await http.post(
                URL, json=update(**{field: value}, api_key=NEW_KEY)
            )
            assert response.status_code == 422
            assert NEW_KEY not in response.text and "private" not in response.text
            assert (await http.get(URL)).json() == before
            assert not bundle.arena.provider_settings.path.exists()
    finally:
        await bundle.close()


@pytest.mark.parametrize(
    "base_url",
    ["https://unit.example/v1/", "http://localhost:9988/", "http://127.0.0.1:9988"],
)
def test_approved_urls_and_safe_model_normalization(base_url):
    checked = ProviderUpdates.model_validate(
        update(
            model_id=" org/model-1.2:tag ",
            base_url=base_url,
            api_key="new key with spaces",
        )
    )
    assert checked.providers[0].model_id == "org/model-1.2:tag"
    assert checked.providers[0].base_url == base_url.rstrip("/")
    assert "new key" not in repr(checked) + json.dumps(checked.model_dump())


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Referer": "https://evil.example/"},
        {"Sec-Fetch-Site": "cross-site"},
        {"X-Arena-Request": "0"},
    ],
)
async def test_provider_endpoints_reject_cross_site(
    tmp_path, monkeypatch, method, headers
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            arguments = {"headers": headers}
            if method == "post":
                arguments["json"] = update(api_key=NEW_KEY)
            response = await getattr(http, method)(URL, **arguments)
            assert response.status_code == 403
            assert NEW_KEY not in response.text
    finally:
        await bundle.close()


@pytest.mark.parametrize(
    "marker", ["model_id", "providers", "deepseek", "priced", "base_url"]
)
async def test_credential_collisions_preserve_post_and_get_contract(
    tmp_path, monkeypatch, marker
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    try:
        async with client(bundle) as http:
            original = ProviderViews.model_validate((await http.get(URL)).json())
            expected = [_fixed_provider(item) for item in original.providers]
            expected[0]["pricing_mode"] = "unpriced"
            posted = await http.post(
                URL, json=update(model_id=f"unit/{marker}-model", api_key=marker)
            )
            assert_collision_response(posted, expected, marker)
            assert_collision_response(await http.get(URL), expected, marker)
    finally:
        await bundle.close()


def _fixed_provider(item):
    return item.model_dump(exclude={"model_id", "base_url"})


def assert_collision_response(response, expected, marker):
    assert response.status_code == 200
    document = response.json()
    assert list(document) == ["providers"]
    parsed = ProviderViews.model_validate(document)
    assert [_fixed_provider(item) for item in parsed.providers] == expected
    assert "[REDACTED]" in parsed.providers[0].model_id
    assert all(
        marker not in item.model_id and marker not in item.base_url
        for item in parsed.providers
    )
    assert "api_key" not in response.text
