"""Cancellable HTTP connections and reads bound to one absolute deadline."""

import socket
import ssl
import time
from collections.abc import Callable
from contextlib import suppress
from http.client import HTTPConnection, HTTPResponse
from threading import Event, Lock, Timer
from typing import Protocol, cast
from urllib.parse import urlsplit
from urllib.request import Request

from pkddz.tts.base import TTSError


class Seed3Error(TTSError):
    """Safe classification only; raw transport errors must never escape."""

    def __init__(self, status: int = 0) -> None:
        """Keep only numeric status, never headers or raw error responses."""
        super().__init__("Seed speech temporarily unavailable")
        self.status = status


class StreamResponse(Protocol):
    """Synchronous injectable response, closed by the owning worker thread."""

    status: int

    def read(self, size: int = -1) -> bytes:
        """Read one available chunk rather than filling the entire size."""
        ...

    def close(self) -> None:
        """Release the response after reading has stopped."""
        ...


type Transport = Callable[[Request, float], StreamResponse]
type IPAddress = tuple[str, int] | tuple[str, int, int, int]
HTTPS_PORT = 443


class RequestControl:
    """Cancellation shuts down the socket without waiting for a buffered read lock."""

    def __init__(self, deadline: float) -> None:
        """Track one absolute deadline and the native connection/socket."""
        self.deadline = deadline
        self.cancelled = Event()
        self._lock = Lock()
        self._connection: HTTPConnection | None = None
        self._socket: socket.socket | None = None
        self._timer: Timer | None = None

    def remaining(self) -> float:
        """Reject cancellation or expiration before any further I/O."""
        remaining = self.deadline - time.monotonic()
        if self.cancelled.is_set() or remaining <= 0:
            raise Seed3Error()
        return remaining

    def start(self) -> None:
        """Interrupt header/body drip reads even for synchronous callers."""
        timer = Timer(self.remaining(), self.cancel)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def attach(self, connection: HTTPConnection) -> None:
        """Capture the socket before getresponse can detach a closing connection."""
        with self._lock:
            self._connection = connection
            self._socket = connection.sock
        self.remaining()

    def cancel(self) -> None:
        """Interrupt native reads immediately; worker finally closes buffered files."""
        self.cancelled.set()
        with self._lock:
            stream = self._socket
            if self._connection is not None and self._connection.sock is not None:
                stream = self._connection.sock
        if stream is not None:
            _interrupt(stream)

    def attach_socket(self, stream: socket.socket) -> None:
        """Register TCP/TLS sockets before connecting or handshaking can block."""
        with self._lock:
            self._socket = stream
        self.remaining()

    def finish(self) -> None:
        """Stop the deadline timer and release connection references."""
        if self._timer is not None:
            self._timer.cancel()
        with self._lock:
            self._connection = None
            self._socket = None


def _interrupt(stream: socket.socket) -> None:
    with suppress(OSError):
        stream.shutdown(socket.SHUT_RDWR)
    with suppress(OSError):
        stream.close()


class _Connection(HTTPConnection):
    def __init__(
        self, host: str, port: int | None, control: RequestControl, *, secure: bool
    ) -> None:
        if secure and port is None:
            port = HTTPS_PORT
        super().__init__(host, port, timeout=control.remaining())
        self._control, self._secure = control, secure

    def connect(self) -> None:
        self.sock = _dial(self.host, self.port, self._control)
        if self._secure:
            context = ssl.create_default_context()
            context.set_alpn_protocols(["http/1.1"])
            secured = context.wrap_socket(
                self.sock, server_hostname=self.host, do_handshake_on_connect=False
            )
            self.sock = secured
            self._control.attach_socket(secured)
            secured.settimeout(self._control.remaining())
            secured.do_handshake()


def _dial(host: str, port: int, control: RequestControl) -> socket.socket:
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    control.remaining()
    for family, kind, protocol, _name, address in addresses:
        stream = socket.socket(family, kind, protocol)
        try:
            return _connect_socket(stream, cast(IPAddress, address), control)
        except OSError:
            control.remaining()
    raise Seed3Error()


def _connect_socket(
    stream: socket.socket, address: IPAddress, control: RequestControl
) -> socket.socket:
    ready = False
    try:
        control.attach_socket(stream)
        stream.settimeout(control.remaining())
        stream.connect(address)
        ready = True
        return stream
    finally:
        if not ready:
            stream.close()


class _Response:
    def __init__(
        self,
        response: HTTPResponse,
        connection: HTTPConnection,
        control: RequestControl,
        stream: socket.socket,
    ) -> None:
        self.status = response.status
        self._response, self._connection = response, connection
        self._control, self._socket = control, stream

    def read(self, size: int = -1) -> bytes:
        remaining = self._control.remaining()
        if self._response.isclosed():
            return b""
        self._socket.settimeout(remaining)
        chunk = self._response.read1(size)
        self._control.remaining()
        return chunk

    def close(self) -> None:
        try:
            self._response.close()
        finally:
            try:
                self._connection.close()
            finally:
                self._control.finish()


def validate_url(url: str) -> None:
    """Allow HTTPS or explicit loopback HTTP, never userinfo or fragments."""
    parsed = urlsplit(url)
    local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise Seed3Error()
    if not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise Seed3Error()


def http_transport(
    request: Request, timeout_s: float, control: RequestControl | None = None
) -> StreamResponse:
    """Use read1 and never follow redirects or forward a credential to another URL."""
    validate_url(request.full_url)
    if control is None:
        control = RequestControl(time.monotonic() + timeout_s)
        control.start()
    parsed = urlsplit(request.full_url)
    connection = _Connection(
        parsed.hostname or "", parsed.port, control, secure=parsed.scheme == "https"
    )
    ready = False
    try:
        control.attach(connection)
        connection.connect()
        control.attach(connection)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        connection.request(
            request.get_method(), path, request.data, dict(request.header_items())
        )
        control.attach(connection)
        stream = connection.sock
        if stream is None:
            raise Seed3Error()
        response = _Response(connection.getresponse(), connection, control, stream)
        ready = True
        return response
    finally:
        if not ready:
            connection.close()
            control.finish()
