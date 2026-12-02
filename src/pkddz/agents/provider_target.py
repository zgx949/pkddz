"""可信服务端目标的规范化；协议路径不由外部消息决定。"""

import re
from ipaddress import ip_address
from unicodedata import category
from urllib.parse import unquote, urlsplit

_MODEL = re.compile(r"[A-Za-z0-9._:/-]{1,128}")
_PORT_MAX = 65535
_HOST = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*"
)
_HOST_LIMIT = 253


def model_identifier(value: str) -> str:
    """只允许有界安全型号标识，不接受路径穿越或控制字符。"""
    clean = value.strip()
    if not _MODEL.fullmatch(clean) or ".." in clean or controls(value):
        raise ValueError("模型标识无效")
    return clean


def controls(value: str) -> bool:
    """拒绝控制字符、不可见格式控制和孤立 surrogate。"""
    return any(category(character) in ("Cc", "Cf", "Cs") for character in value)


def provider_url(value: str) -> str:
    """只允许 HTTPS 或本机 HTTP；保留标准版本路径并固定协议终点。"""
    if controls(value) or value != value.strip() or "\\" in value:
        raise ValueError("API 地址无效")
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise ValueError("API 地址无效") from None
    if (
        not url.hostname
        or not _valid_host(str(url.hostname))
        or url.username is not None
        or url.password is not None
        or "?" in value
        or "#" in value
        or (port is not None and not 0 < port <= _PORT_MAX)
        or unquote(url.path).rstrip("/") not in ("", "/v1", "/v1beta")
        or "%" in url.netloc
        or any(character.isspace() for character in value)
    ):
        raise ValueError("API 地址无效")
    local = url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost")
    if url.scheme != "https" and not local:
        raise ValueError("API 地址必须使用 HTTPS 或本机回环 HTTP")
    return value.rstrip("/")


def _valid_host(value: str) -> bool:
    try:
        ip_address(value)
    except ValueError:
        try:
            host = value.encode("idna").decode("ascii").rstrip(".")
        except UnicodeError:
            return False
        return len(host) <= _HOST_LIMIT and _HOST.fullmatch(host) is not None
    return True


def provider_origin(value: str) -> str:
    """已验证配置只提供 origin，所有适配器固定自身协议路径。"""
    url = urlsplit(provider_url(value))
    return url.scheme + "://" + url.netloc
