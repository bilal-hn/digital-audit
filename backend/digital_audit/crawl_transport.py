"""Bounded HTTP transport for public, read-only crawls."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
import fcntl
from hashlib import sha256
import http.client
import ipaddress
import os
from pathlib import Path
from queue import Empty, Queue
import re
import socket
import ssl
from threading import BoundedSemaphore, Thread, Timer
import time
from urllib.parse import quote, urlsplit, urlunsplit

USER_AGENT = "SM-Digital-Audit/1.0"
_RESOLVERS = BoundedSemaphore(8)
_TLS_CONTEXT = ssl.create_default_context()
_PUBLIC_PORTS = {"http": 80, "https": 443}
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_ESCAPE = re.compile(r"%([a-fA-F0-9]{2})")
_SENSITIVE_QUERY = re.compile(r"(^|[_-])(auth|code|key|pass(word)?|secret|session|sig(nature)?|token)($|[_-])", re.I)


class FetchError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def normalize_escapes(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        char = chr(int(match[1], 16))
        return char if char in _UNRESERVED else match[0].upper()

    return _ESCAPE.sub(replace, value)


def _normalize_path(path: str) -> str:
    parts = normalize_escapes(path or "/").split("/")
    normalized: list[str] = []
    for index, part in enumerate(parts):
        if part == "..":
            if len(normalized) > 1:
                normalized.pop()
        elif part != ".":
            normalized.append(part)
        if part in {".", ".."} and index == len(parts) - 1:
            normalized.append("")
    return "/".join(normalized) or "/"


def _permitted_address(value: str) -> bool:
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address):
        # Keep address-translation and tunneling ranges outside the dial policy.
        if address.ipv4_mapped or address.sixtofour or address.teredo or address.is_site_local:
            return False
        if address in ipaddress.ip_network("64:ff9b::/96") or address in ipaddress.ip_network("64:ff9b:1::/48"):
            return False
    return address.is_global and not address.is_multicast and not address.is_reserved


def normalize_url(raw: str) -> str:
    if len(raw) > 2048 or any(ord(char) < 32 or ord(char) == 127 for char in raw) or "\\" in raw:
        raise FetchError("invalid_url")
    try:
        parsed = urlsplit(raw)
        if parsed.scheme not in _PUBLIC_PORTS or not parsed.hostname or parsed.username is not None:
            raise FetchError("invalid_url")
        if parsed.port not in {None, _PUBLIC_PORTS[parsed.scheme]} or parsed.netloc.endswith(":"):
            raise FetchError("unsafe_port")
        hostname = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
        if not hostname or "%" in hostname:
            raise FetchError("invalid_url")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            if len(hostname) > 253 or "." not in hostname or not re.fullmatch(r"[a-z0-9.-]+", hostname):
                raise FetchError("invalid_url") from None
            if any(not part or part.startswith("-") or part.endswith("-") for part in hostname.split(".")):
                raise FetchError("invalid_url") from None
            if hostname.endswith((".local", ".localhost", ".internal", ".localdomain", ".home.arpa")):
                raise FetchError("unsafe_address") from None
            netloc = hostname
        else:
            if not _permitted_address(hostname):
                raise FetchError("unsafe_address")
            netloc = f"[{address}]" if address.version == 6 else str(address)
        path = quote(_normalize_path(parsed.path), safe="/%:@!$&'()*+,;=-._~")
        query = quote(normalize_escapes(parsed.query), safe="%/?@:!$&'()*+,;=-._~")
        if any(_SENSITIVE_QUERY.search(pair.partition("=")[0]) for pair in re.split(r"[&;]", query)):
            raise FetchError("sensitive_query")
        return urlunsplit((parsed.scheme, netloc, path, query, ""))
    except (ValueError, UnicodeError):
        raise FetchError("invalid_url") from None


def redact_url(url: str) -> str:
    parsed = urlsplit(url)
    items = []
    for part in re.split(r"[&;]", parsed.query):
        name, separator, _ = part.partition("=")
        if part:
            items.append(f"{name}=REDACTED" if separator and re.fullmatch(r"[A-Za-z0-9_.~-]{1,48}", name) else "REDACTED")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "&".join(items), ""))


def origin(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def _resolve(hostname: str, port: int, timeout: float) -> list[tuple[str, int]]:
    if not _RESOLVERS.acquire(blocking=False):
        raise FetchError("dns_busy")
    result: Queue = Queue(maxsize=1)

    def resolve() -> None:
        try:
            answer = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
            result.put(answer)
        except OSError as error:
            result.put(error)
        finally:
            _RESOLVERS.release()

    Thread(target=resolve, daemon=True).start()
    try:
        answer = result.get(timeout=timeout)
    except Empty:
        raise FetchError("dns_timeout") from None
    if isinstance(answer, OSError) or not answer:
        raise FetchError("dns_error")
    addresses = list(dict.fromkeys((item[4][0], item[0]) for item in answer))
    if any(not _permitted_address(item[0]) for item in addresses):
        raise FetchError("unsafe_address")
    return addresses[:4]


class _PinnedConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, addresses: list[tuple[str, int]], *, secure: bool, deadline: float):
        super().__init__(host, port, timeout=max(0.001, deadline - time.monotonic()))
        self.addresses = addresses
        self.secure = secure
        self.deadline = deadline
        self.active_socket: socket.socket | None = None
        self.expired = False

    def interrupt(self) -> None:
        self.expired = True
        if self.active_socket is not None:
            try:
                self.active_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def connect(self) -> None:
        for address, family in self.addresses:
            if self.expired or self.deadline <= time.monotonic():
                raise FetchError("timeout")
            connection = socket.socket(family, socket.SOCK_STREAM)
            self.active_socket = connection
            connection.settimeout(max(0.001, self.deadline - time.monotonic()))
            try:
                connection.connect((address, self.port))
                if self.secure:
                    connection = _TLS_CONTEXT.wrap_socket(connection, server_hostname=self.host, do_handshake_on_connect=False)
                    self.active_socket = connection
                    if self.expired:
                        raise FetchError("timeout")
                    connection.do_handshake()
                self.sock = connection
                return
            except (ssl.SSLCertVerificationError, FetchError):
                connection.close()
                raise
            except OSError:
                connection.close()
        if self.expired or self.deadline <= time.monotonic():
            raise FetchError("timeout")
        raise FetchError("connection_error")


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    response_ms: int = 0
    truncated: bool = False
    encoding_supported: bool = True


class OriginPacer:
    """Share pacing across crawler processes using the same local lock directory."""

    def __init__(self, directory: str | None = None):
        self.directory = Path(directory or os.getenv("AUDIT_PACING_DIR", f"/tmp/digital-audit-pacing-{os.getuid()}"))

    @contextmanager
    def acquire(self, request_origin: str, interval: float, deadline: float):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_file = self.directory / sha256(request_origin.encode()).hexdigest()
        descriptor = os.open(lock_file, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "r+") as lock:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise FetchError("time_budget") from None
                    time.sleep(min(0.1, max(0, deadline - time.monotonic())))
            try:
                timestamps = list(map(float, lock.read(128).split()))
                if len(timestamps) == 2:
                    last_start, blocked_until = timestamps
                    next_start = 0.0
                else:
                    last_start, next_start, blocked_until = timestamps
            except ValueError:
                last_start, next_start, blocked_until = 0.0, 0.0, 0.0
            now = time.time()
            delay = max(last_start + interval, next_start, blocked_until) - now
            if delay >= deadline - time.monotonic():
                reason = "retry_after" if blocked_until > now else "time_budget"
                raise FetchError(reason)
            if delay > 0:
                time.sleep(delay)
            started_at = time.time()

            def record(blocked: float = blocked_until) -> None:
                lock.seek(0)
                lock.write(f"{started_at} {started_at + interval} {max(blocked_until, blocked)}\n")
                lock.truncate()
                lock.flush()

            record()
            yield record


def _retry_at(value: str) -> float | None:
    try:
        if value.isascii() and value.isdecimal():
            return time.time() + int(value[:12])
        return parsedate_to_datetime(value).timestamp()
    except (ValueError, OverflowError, OSError, TypeError):
        return None


class PublicTransport:
    def __init__(self, origin_guard=None):
        self.origin_guard = origin_guard or OriginPacer().acquire

    def get(self, url: str, *, max_bytes: int, interval: float, deadline: float, headers_only: bool = False) -> Response:
        url = normalize_url(url)
        parsed = urlsplit(url)
        port = _PUBLIC_PORTS[parsed.scheme]
        if time.monotonic() >= deadline:
            raise FetchError("time_budget")
        target = urlunsplit(("", "", parsed.path, parsed.query, ""))
        addresses = _resolve(parsed.hostname or "", port, max(0.001, min(3, deadline - time.monotonic())))
        with self.origin_guard(origin(url), interval, deadline) as record_retry:
            request_deadline = min(deadline, time.monotonic() + 6)
            connection = _PinnedConnection(parsed.hostname or "", port, addresses, secure=parsed.scheme == "https", deadline=request_deadline)
            timer = Timer(max(0.001, request_deadline - time.monotonic()), connection.interrupt)
            timer.daemon = True
            timer.start()
            started = time.monotonic()
            try:
                connection.request("GET", target, headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "*/*",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                })
                with connection.getresponse() as response:
                    elapsed = round((time.monotonic() - started) * 1000)
                    if connection.expired:
                        raise FetchError("timeout")
                    headers = {name.lower(): value for name, value in response.getheaders()}
                    retry_after = headers.get("retry-after", "")
                    retry_at = _retry_at(retry_after) if retry_after else None
                    if retry_at is None and response.status == 429:
                        retry_at = time.time() + 60
                    if retry_at is not None and retry_at > time.time():
                        record_retry(retry_at)
                    encoding_supported = headers.get("content-encoding", "identity").lower() == "identity"
                    if headers_only or response.status not in range(200, 300) or not encoding_supported:
                        return Response(response.status, headers, response_ms=elapsed, encoding_supported=encoding_supported)
                    body = response.read(max_bytes + 1)
                    if connection.expired:
                        raise FetchError("timeout")
                    if len(body) <= max_bytes and response.length:
                        raise FetchError("load_error")
                    return Response(response.status, headers, body[:max_bytes], elapsed, len(body) > max_bytes)
            except ssl.SSLCertVerificationError:
                raise FetchError("tls_certificate_error") from None
            except (TimeoutError, OSError, http.client.HTTPException):
                raise FetchError("timeout" if connection.expired else "load_error") from None
            finally:
                timer.cancel()
                connection.close()
