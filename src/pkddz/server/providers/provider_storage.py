"""运行数据目录中的受限原子设置文件，不改写原清单或环境文件。"""

import json
import os
import stat
import tempfile
from pathlib import Path

from pkddz.server.arena.arena_config import regular_file
from pkddz.store import JsonObject

_MAX_BYTES = 65536
_FILE_MODE = 0o600


def read_settings(path: Path) -> JsonObject:
    """NOFOLLOW、单链接、0600 且有界读取；缺失文件不创建。"""
    try:
        descriptor = regular_file(path, os.O_RDONLY)
    except FileNotFoundError:
        return {}
    with os.fdopen(descriptor, encoding="utf-8") as source:
        if stat.S_IMODE(os.fstat(source.fileno()).st_mode) != _FILE_MODE:
            raise ValueError("供应商配置文件权限无效")
        content = source.read(_MAX_BYTES + 1)
    if len(content) > _MAX_BYTES:
        raise ValueError("供应商配置超限")
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError("供应商配置格式无效")
    return value


def write_settings(path: Path, value: JsonObject) -> None:
    """同目录 0600 临时文件、fsync、原子替换，再同步目录。"""
    if path.exists() or path.is_symlink():
        read_settings(path)
    descriptor, temporary = tempfile.mkstemp(prefix=".provider-", dir=path.parent)
    source = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            os.fchmod(target.fileno(), 0o600)
            json.dump(value, target, ensure_ascii=False)
            target.flush()
            os.fsync(target.fileno())
        source.replace(path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        source.unlink(missing_ok=True)
