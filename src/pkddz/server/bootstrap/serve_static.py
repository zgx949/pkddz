"""server 同源构建产物边界：精确页面路由与逐级 fd 静态读取。"""

import os
import stat
from contextlib import ExitStack
from pathlib import Path

from fastapi import APIRouter, HTTPException
from starlette.responses import Response

_MIME = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ico": "image/x-icon",
    ".json": "application/json",
    ".wasm": "application/wasm",
    ".map": "application/json",
    ".mp3": "audio/mpeg",
}


def _directory(path: Path | str, stack: ExitStack, parent: int | None = None) -> int:
    descriptor = os.open(
        path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
    )
    stack.callback(os.close, descriptor)
    return descriptor


def _read(descriptor: int, name: str) -> bytes:
    source = os.open(
        name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor
    )
    with os.fdopen(source, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Invalid static file")
        return stream.read()


def _parts(path: str) -> tuple[str, ...]:
    parts = tuple(path.split("/"))
    if "\\" in path or "\0" in path:
        raise ValueError("Invalid static path")
    if any(not part or part.startswith(".") for part in parts):
        raise ValueError("Invalid static path")
    if Path(parts[-1]).suffix not in _MIME:
        raise ValueError("Invalid static extension")
    return parts


def read_asset(dist: Path, path: str) -> bytes:
    """只读 assets 内白名单扩展文件；拒链接、隐藏、遍历和非常规 inode。"""
    parts = _parts(path)
    with ExitStack() as stack:
        descriptor = _directory(dist, stack)
        descriptor = _directory("assets", stack, descriptor)
        for part in parts[:-1]:
            descriptor = _directory(part, stack, descriptor)
        return _read(descriptor, parts[-1])


def validate_dist(dist: Path) -> None:
    """启动前验证 dist、index 和 assets；不扫描目录或写任何构建文件。"""
    with ExitStack() as stack:
        descriptor = _directory(dist, stack)
        _read(descriptor, "index.html")
        _directory("assets", stack, descriptor)


class _StaticPages:
    def __init__(self, dist: Path) -> None:
        self._dist = dist

    async def index(self) -> Response:
        try:
            with ExitStack() as stack:
                content = _read(_directory(self._dist, stack), "index.html")
        except (OSError, ValueError) as error:
            raise HTTPException(404, "Resource not found") from error
        return Response(
            content, media_type="text/html", headers={"Cache-Control": "no-store"}
        )

    async def asset(self, asset_path: str) -> Response:
        try:
            content = read_asset(self._dist, asset_path)
        except (OSError, ValueError) as error:
            raise HTTPException(404, "Resource not found") from error
        return Response(content, media_type=_MIME[Path(asset_path).suffix])


def create_static_router(dist: Path) -> APIRouter:
    """仅声明三页面与 assets；所有未知 API 和页面保留真正的 404。"""
    pages = _StaticPages(dist)
    router = APIRouter()
    for path in ("/", "/director", "/stage"):
        router.add_api_route(
            path, pages.index, methods=["GET"], include_in_schema=False
        )
    router.add_api_route(
        "/assets/{asset_path:path}",
        pages.asset,
        methods=["GET"],
        include_in_schema=False,
    )
    return router
