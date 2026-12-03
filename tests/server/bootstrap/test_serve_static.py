"""同源静态只读路由与逐级 inode 安全负例。"""

import os

import httpx2
import pytest
from fastapi import FastAPI
from tests.server.bootstrap.serve_support import fixture_manifest

from pkddz.server.bootstrap.serve_static import (
    create_static_router,
    read_asset,
    validate_dist,
)


@pytest.fixture
async def client(tmp_path):
    fixture_manifest(tmp_path)
    app = FastAPI()
    app.include_router(create_static_router(tmp_path / "dist"))
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app), base_url="http://localhost"
    ) as instance:
        yield instance


@pytest.mark.parametrize("path", ["/", "/director", "/stage"])
async def test_only_exact_pages_return_html_no_store(client, path):
    response = await client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "path",
    [
        "/referee/unknown",
        "/player/unknown",
        "/mcp/unknown",
        "/ws/unknown",
        "/media/unknown",
        "/unknown",
        "/director/unknown",
        "/.env",
    ],
)
async def test_unknown_routes_never_receive_spa(client, path):
    assert (await client.get(path)).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "../index.html",
        "a/../../secret.js",
        "a\\app.js",
        "\0.js",
        ".secret.js",
        "nested/.secret.js",
        "",
        "a//x.js",
        "db.sqlite",
        "x.py",
        "x.yaml",
        ".env",
        "x.txt",
    ],
)
def test_asset_paths_fail_closed_before_reading(tmp_path, path):
    fixture_manifest(tmp_path)
    with pytest.raises(ValueError):
        read_asset(tmp_path / "dist", path)


@pytest.mark.parametrize("kind", ["symlink", "directory", "fifo", "hardlink", "parent"])
async def test_link_and_nonregular_assets_are_404(client, tmp_path, kind):
    asset = tmp_path / "dist/assets/unsafe.js"
    target = tmp_path / "dist/assets/app.js"
    path = "/assets/unsafe.js"
    if kind == "symlink":
        asset.symlink_to(target)
    elif kind == "directory":
        asset.mkdir()
    elif kind == "fifo":
        os.mkfifo(asset)
    elif kind == "hardlink":
        os.link(target, asset)
    else:
        asset.symlink_to(tmp_path / "dist/assets", target_is_directory=True)
        path += "/app.js"
    assert (await client.get(path)).status_code == 404


@pytest.mark.parametrize("name", ["index.html", "assets"])
def test_dist_child_links_fail_preflight_and_runtime(tmp_path, name):
    fixture_manifest(tmp_path)
    original = tmp_path / "dist" / name
    moved = tmp_path / "moved"
    original.rename(moved)
    original.symlink_to(moved)
    with pytest.raises(OSError):
        validate_dist(tmp_path / "dist")


async def test_real_assets_have_expected_type_and_nested_directories(client, tmp_path):
    nested = tmp_path / "dist/assets/nested"
    nested.mkdir()
    (nested / "a.css").write_text("body { color: red; }")
    response = await client.get("/assets/nested/a.css")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert "color: red" in response.text


async def test_bgm_mp3_is_served_unchanged_with_audio_mime(client, tmp_path):
    content = b"ID3\x04\x00\x00local-bgm-fixture"
    (tmp_path / "dist/assets/bgm-lobby.mp3").write_bytes(content)
    response = await client.get("/assets/bgm-lobby.mp3")
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.content == content
    assert (await client.get("/assets/missing.mp3")).status_code == 404
