"""为隔离运行的本地 Skill 提供无第三方依赖的公网 HTTP 出口。

CONNECT 是不透明 TCP 隧道，无法检查 TLS 重定向。每次新连接都要独立解析、校验并绑定到数值 IP 地址。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit


class EgressBlockedError(ValueError):
    """目标不符合 public_web_v1 出网策略；异常消息不包含目标地址信息。"""


def _standalone_validate_resolved_ip(address) -> None:
    """供精简 Docker 镜像使用的 IP 校验规则，必须与 FetchPolicy.validate_resolved_ip 保持一致。"""
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        _standalone_validate_resolved_ip(mapped)
        return
    if (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or bool(getattr(address, "is_site_local", False))
    ):
        raise EgressBlockedError("non_public_target")


if __package__:
    from ..web.fetch_policy import FetchPolicy

    _validate_resolved_ip = FetchPolicy.validate_resolved_ip
else:
    _validate_resolved_ip = _standalone_validate_resolved_ip


def _system_resolver(hostname: str) -> tuple[str, ...]:
    return tuple(answer[4][0] for answer in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM))


async def _numeric_connector(address: str, port: int):
    # AI_NUMERICHOST 确保这里不会意外触发主机名解析。
    return await asyncio.open_connection(address, port, flags=socket.AI_NUMERICHOST)


def _is_numeric_address_spelling(host: str) -> bool:
    """拒绝网络栈可识别、但 Python ipaddress 不接受的地址写法。部分栈会接受缩写、整数或点分十六进制 IPv4，这些应作为地址拒绝而不能当 DNS 名称。"""
    numeric_component = r"(?:0x[0-9a-f]*|0[0-7]*|[0-9]+)"
    return bool(re.fullmatch(rf"{numeric_component}(?:\.{numeric_component})*", host, re.IGNORECASE))


class PublicWebEgressPolicy:
    def __init__(self, *, resolver: Callable[[str], Sequence[str]] | None = None) -> None:
        self._resolver = resolver or _system_resolver

    @staticmethod
    def _hostname(hostname: str) -> str:
        if not isinstance(hostname, str) or not hostname:
            raise EgressBlockedError("invalid_hostname")
        host = hostname.removesuffix(".").lower()
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise EgressBlockedError("direct_ip_disallowed")
        if _is_numeric_address_spelling(host):
            raise EgressBlockedError("direct_ip_disallowed")
        # 同时拒绝缩写、整数、十六进制和八进制 IPv4 写法；
        # DNS 名称必须使用严格 ASCII 标签，末尾标签不能全为数字。
        labels = host.split(".")
        if (
            len(host) > 253
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
            or not re.search(r"[a-z]", labels[-1])
            or re.fullmatch(r"0x[0-9a-f]+", host)
            or host in {"localhost", "localhost.localdomain"}
            or host.endswith((".local", ".localhost"))
        ):
            raise EgressBlockedError("hostname_disallowed")
        return host

    def resolve_and_validate(self, hostname: str) -> tuple[str, ...]:
        host = self._hostname(hostname)
        try:
            answers = tuple(self._resolver(host))
        except Exception as exc:
            raise EgressBlockedError("dns_resolution_failed") from exc
        if not answers:
            raise EgressBlockedError("dns_no_answers")
        validated = []
        for raw in answers:
            try:
                if not isinstance(raw, str) or "%" in raw:
                    raise ValueError("invalid DNS answer")
                address = ipaddress.ip_address(raw)
            except ValueError as exc:
                raise EgressBlockedError("dns_invalid_answer") from exc
            try:
                _validate_resolved_ip(address)
            except ValueError as exc:
                raise EgressBlockedError("non_public_target") from exc
            value = str(address)
            if value not in validated:
                validated.append(value)
        return tuple(validated)

    def allow_connect(self, host: str, port: int) -> tuple[str, int]:
        if type(port) is not int or port != 443:
            raise EgressBlockedError("port_not_allowed")
        return self.resolve_and_validate(host)[0], 443

    def _url(self, url: str, *, forward: bool = False):
        if not isinstance(url, str) or not url or any(ord(c) <= 32 or ord(c) >= 127 for c in url) or "\\" in url:
            raise EgressBlockedError("invalid_url")
        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError as exc:
            raise EgressBlockedError("invalid_url") from exc
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or not parsed.netloc:
            raise EgressBlockedError("scheme_not_allowed")
        if parsed.username is not None or parsed.password is not None:
            raise EgressBlockedError("credentials_disallowed")
        expected_port = 80 if parsed.scheme == "http" else 443
        if port not in (None, expected_port) or (forward and parsed.scheme != "http"):
            raise EgressBlockedError("port_not_allowed")
        if forward and parsed.fragment:
            raise EgressBlockedError("fragment_not_allowed")
        self._hostname(parsed.hostname)
        return parsed, expected_port

    def allow_http_url(self, absolute_url: str) -> tuple[str, int]:
        parsed, port = self._url(absolute_url, forward=True)
        return self.resolve_and_validate(parsed.hostname)[0], port

    def validate_redirect(self, url: str) -> None:
        parsed, _ = self._url(url)
        self.resolve_and_validate(parsed.hostname)


class _RequestError(ValueError):
    pass


class _ByteBudget:
    def __init__(self, limit: int) -> None:
        self.remaining = limit

    def take(self, count: int) -> None:
        if count > self.remaining:
            raise EgressBlockedError("transfer_limit_exceeded")
        self.remaining -= count


class SkillEgressProxy:
    IDLE_TIMEOUT_SECONDS = 60
    MAX_TRANSFER_BYTES = 2 * 1024 * 1024
    MAX_REQUEST_BODY_BYTES = 64 * 1024
    MAX_HEADER_BYTES = 16 * 1024
    _BAD_GATEWAY = b"HTTP/1.1 502 Bad Gateway\r\n\r\n"

    def __init__(self, *, policy: PublicWebEgressPolicy | None = None, connector: Callable[[str, int], Awaitable] | None = None) -> None:
        self.policy = policy or PublicWebEgressPolicy()
        self.connector = connector or _numeric_connector

    async def serve(self, host: str = "0.0.0.0", port: int = 3128) -> None:
        server = await asyncio.start_server(self._handle_client, host, port, limit=self.MAX_HEADER_BYTES)
        async with server:
            await server.serve_forever()

    async def _resolve(self, function, *args):
        # DNS 查询不能阻塞为其他隔离客户端服务的事件循环。
        return await asyncio.wait_for(asyncio.to_thread(function, *args), self.IDLE_TIMEOUT_SECONDS)

    async def handle_connect(self, authority: str):
        match = re.fullmatch(r"([^:\[\]]+):([0-9]{1,5})", authority)
        if not match:
            raise EgressBlockedError("invalid_authority")
        address = await self._resolve(self.policy.allow_connect, match[1], int(match[2]))
        return await asyncio.wait_for(self.connector(*address), self.IDLE_TIMEOUT_SECONDS)

    async def health_response(self) -> bytes:
        return b'{"policy":"public_web_v1"}'

    @staticmethod
    def _headers(lines: list[bytes]) -> list[tuple[bytes, bytes]]:
        headers = []
        for line in lines:
            name, separator, value = line.partition(b":")
            if not separator or not re.fullmatch(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name):
                raise _RequestError("invalid_header")
            if any(c < 32 and c != 9 or c == 127 for c in value):
                raise _RequestError("invalid_header_value")
            headers.append((name.lower(), value.strip(b" \t")))
        return headers

    def _request_headers(self, lines: list[bytes]) -> list[tuple[bytes, bytes]]:
        headers = self._headers(lines)
        lengths = []
        for name, value in headers:
            if name in {b"authorization", b"proxy-authorization", b"proxy-authenticate", b"transfer-encoding", b"upgrade", b"expect", b"trailer"} or name.startswith(b"sec-websocket-"):
                raise _RequestError("unsupported_header")
            if name == b"connection" and any(token.strip().lower() not in {b"close", b"keep-alive"} for token in value.split(b",")):
                raise _RequestError("unsupported_connection")
            if name == b"content-length":
                if not value.isdigit() or len(value) > 10:
                    raise _RequestError("invalid_content_length")
                lengths.append(int(value))
        if len(lengths) > 1 or any(length > self.MAX_REQUEST_BODY_BYTES or length != 0 for length in lengths):
            # GET、HEAD 和 CONNECT 不接受请求体，即使其小于 64 KiB 上限；
            # 直接拒绝声明可避免继续读取攻击数据。
            raise _RequestError("request_body_disallowed")
        hosts = [value for name, value in headers if name == b"host"]
        if len(hosts) > 1:
            raise _RequestError("duplicate_host")
        return headers

    @staticmethod
    def _check_host(headers, expected: str) -> None:
        hosts = [value.decode("ascii").lower() for name, value in headers if name == b"host"]
        if len(hosts) != 1 or hosts[0] != expected.lower():
            raise _RequestError("host_mismatch")

    @staticmethod
    def _local_probe(writer) -> bool:
        peer = writer.get_extra_info("peername")
        try:
            address = ipaddress.ip_address(peer[0])
        except (ValueError, TypeError, IndexError):
            return False
        # 健康检查从 Docker 内部网络的探针容器访问；回环地址也支持容器内检查。
        # 该服务部署时不向宿主机发布端口。
        return address.is_loopback or (address.is_private and not address.is_link_local and not address.is_reserved and not address.is_unspecified)

    async def filter_http_response(self, response: bytes, base_url: str | None = None) -> bytes:
        """校验代理收到的响应头与重定向目标，异常响应统一转换为网关错误。"""
        head, separator, _ = response.partition(b"\r\n\r\n")
        if not separator or len(head) + 4 > self.MAX_HEADER_BYTES:
            return self._BAD_GATEWAY
        try:
            lines = head.split(b"\r\n")
            match = re.fullmatch(rb"HTTP/1\.[01] ([2-5][0-9]{2})(?: [\x20-\x7e]*)?", lines[0])
            if not match:
                return self._BAD_GATEWAY
            headers = self._headers(lines[1:])
            if any(name in {b"upgrade", b"proxy-authenticate"} for name, value in headers):
                return self._BAD_GATEWAY
            lengths = [value for name, value in headers if name == b"content-length"]
            encodings = [value for name, value in headers if name == b"transfer-encoding"]
            if len(lengths) > 1 or any(not value.isdigit() for value in lengths) or (lengths and encodings):
                return self._BAD_GATEWAY
            if encodings and encodings != [b"chunked"]:
                return self._BAD_GATEWAY
            if int(match[1]) in {301, 302, 303, 307, 308}:
                locations = [value for name, value in headers if name == b"location"]
                if len(locations) > 1:
                    return self._BAD_GATEWAY
                for value in locations:
                    location = value.decode("ascii")
                    location_parts = urlsplit(location)
                    if (
                        "\\" in location
                        or any(character in "\t\n\r\f\v" for character in location)
                        or location.startswith("///")
                        or (location_parts.scheme and not location_parts.netloc)
                    ):
                        return self._BAD_GATEWAY
                    target = urljoin(base_url or "", location)
                    await self._resolve(self.policy.validate_redirect, target)
        except (ValueError, UnicodeError, EgressBlockedError, asyncio.TimeoutError):
            return self._BAD_GATEWAY
        return response

    async def _read_head(self, reader) -> bytes:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), self.IDLE_TIMEOUT_SECONDS)
        if len(head) > self.MAX_HEADER_BYTES:
            raise _RequestError("headers_too_large")
        return head

    async def _write(self, writer, data: bytes) -> None:
        writer.write(data)
        await asyncio.wait_for(writer.drain(), self.IDLE_TIMEOUT_SECONDS)

    async def _handle_client(self, reader, writer) -> None:
        upstream_writer = None
        committed = False
        upstream_phase = False
        try:
            request = await self._read_head(reader)
            lines = request[:-4].split(b"\r\n")
            parts = lines[0].split(b" ")
            if len(parts) != 3 or parts[2] != b"HTTP/1.1":
                raise _RequestError("unsupported_request_line")
            method, raw_target, _ = parts
            headers = self._request_headers(lines[1:])
            if method not in {b"CONNECT", b"GET", b"HEAD"}:
                await self._reply(writer, 405)
                return
            target = raw_target.decode("ascii")
            if method == b"GET" and target == "/healthz":
                if not self._local_probe(writer):
                    await self._reply(writer, 403)
                else:
                    await self._reply(writer, 200, await self.health_response(), content_type=b"application/json")
                return
            if method == b"CONNECT":
                self._check_host(headers, target)
                upstream_phase = True
                upstream_reader, upstream_writer = await self.handle_connect(target)
                await self._write(writer, b"HTTP/1.1 200 Connection Established\r\n\r\n")
                committed = True
                await self._relay(reader, writer, upstream_reader, upstream_writer)
                return
            # URL 格式错误属于客户端错误；DNS 被拒绝或非公网地址属于策略错误（403）。
            try:
                parsed, _ = self.policy._url(target, forward=True)
            except EgressBlockedError as exc:
                if str(exc) in {"invalid_url", "scheme_not_allowed", "port_not_allowed", "fragment_not_allowed"}:
                    raise _RequestError("unsupported_url") from exc
                raise
            self._check_host(headers, parsed.netloc)
            address = await self._resolve(self.policy.allow_http_url, target)
            origin = parsed.path or "/"
            if parsed.query:
                origin += "?" + parsed.query
            # 根据已校验 URL 重建 Host，并移除逐跳传输字段。
            output = [method + b" " + origin.encode("ascii") + b" HTTP/1.1", b"Host: " + parsed.netloc.encode("ascii")]
            for raw_line, (name, value) in zip(lines[1:], headers):
                if name not in {b"host", b"connection", b"proxy-connection", b"keep-alive", b"te", b"content-length"} and not name.startswith(b"proxy-"):
                    output.append(raw_line)
            output.extend((b"Connection: close", b"", b""))
            forwarded = b"\r\n".join(output)
            budget = _ByteBudget(self.MAX_TRANSFER_BYTES)
            budget.take(len(forwarded))
            upstream_phase = True
            upstream_reader, upstream_writer = await asyncio.wait_for(self.connector(*address), self.IDLE_TIMEOUT_SECONDS)
            await self._write(upstream_writer, forwarded)
            response_head = await self._read_head(upstream_reader)
            filtered = await self.filter_http_response(response_head, target)
            if filtered == self._BAD_GATEWAY:
                await self._write(writer, filtered)
                committed = True
                return
            budget.take(len(response_head))
            await self._write(writer, response_head)
            committed = True
            if method != b"HEAD":
                # 只保留有上限的数据块，不累计整个响应体。
                while True:
                    chunk = await asyncio.wait_for(upstream_reader.read(65536), self.IDLE_TIMEOUT_SECONDS)
                    if not chunk:
                        break
                    budget.take(len(chunk))
                    await self._write(writer, chunk)
        except EgressBlockedError:
            if not committed:
                await self._reply(writer, 403)
        except (_RequestError, UnicodeError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            if not committed:
                if upstream_phase:
                    await self._write(writer, self._BAD_GATEWAY)
                else:
                    await self._reply(writer, 400)
        except (OSError, asyncio.TimeoutError):
            if not committed:
                try:
                    await self._write(writer, self._BAD_GATEWAY if upstream_phase else b"HTTP/1.1 400 Bad Request\r\n\r\n")
                except (OSError, asyncio.TimeoutError):
                    pass
        finally:
            if upstream_writer is not None:
                await self._close(upstream_writer)
            await self._close(writer)

    async def _relay(self, client_reader, client_writer, upstream_reader, upstream_writer) -> None:
        budget = _ByteBudget(self.MAX_TRANSFER_BYTES)
        loop = asyncio.get_running_loop()
        last_activity = loop.time()

        async def pipe(reader, writer):
            nonlocal last_activity
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    if hasattr(writer, "can_write_eof") and writer.can_write_eof():
                        writer.write_eof()
                    return
                budget.take(len(chunk))
                last_activity = loop.time()
                await self._write(writer, chunk)
                last_activity = loop.time()

        async def idle_watch():
            while True:
                remaining = self.IDLE_TIMEOUT_SECONDS - (loop.time() - last_activity)
                if remaining <= 0:
                    raise asyncio.TimeoutError
                await asyncio.sleep(remaining)

        pipes = {
            asyncio.create_task(pipe(client_reader, upstream_writer)),
            asyncio.create_task(pipe(upstream_reader, client_writer)),
        }
        monitor = asyncio.create_task(idle_watch())
        tasks = pipes | {monitor}
        try:
            while pipes:
                done, _ = await asyncio.wait(pipes | {monitor}, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
                    pipes.discard(task)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _reply(self, writer, status: int, body: bytes = b"", *, content_type: bytes = b"text/plain") -> None:
        reason = {200: b"OK", 400: b"Bad Request", 403: b"Forbidden", 405: b"Method Not Allowed"}[status]
        await self._write(writer, b"HTTP/1.1 " + str(status).encode() + b" " + reason + b"\r\nContent-Length: " + str(len(body)).encode() + b"\r\nContent-Type: " + content_type + b"\r\nConnection: close\r\n\r\n" + body)

    async def _close(self, writer) -> None:
        writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), 1)
        except (OSError, asyncio.TimeoutError):
            pass
