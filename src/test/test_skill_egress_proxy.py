"""Skill 出网代理测试：验证 URL、Host、重定向和请求大小限制。"""

import asyncio
import unittest
import ipaddress
import importlib.util
from pathlib import Path
from unittest.mock import patch

from src.agent.web.fetch_policy import FetchPolicy, WebFetchBlockedError

from src.agent.skills.egress_proxy import (
    EgressBlockedError,
    PublicWebEgressPolicy,
    SkillEgressProxy,
    _standalone_validate_resolved_ip,
)


class RecordingConnector:
    def __init__(self):
        self.calls = []

    async def __call__(self, host, port):
        self.calls.append((host, port))
        return object()


class TestPublicWebEgressPolicy(unittest.TestCase):
    def test_connect_rejects_direct_ip_private_dns_and_non_web_port(self):
        policy = PublicWebEgressPolicy(resolver=lambda host: ["10.0.0.8"])
        with self.assertRaisesRegex(EgressBlockedError, "non_public_target"):
            policy.allow_connect("search.example", 443)
        with self.assertRaisesRegex(EgressBlockedError, "direct_ip_disallowed"):
            policy.allow_connect("8.8.8.8", 443)
        with self.assertRaisesRegex(EgressBlockedError, "port_not_allowed"):
            policy.allow_connect("search.example", 22)

    def test_connect_returns_one_validated_public_ip(self):
        policy = PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34", "93.184.216.34"])
        self.assertEqual(policy.allow_connect("search.example", 443), ("93.184.216.34", 443))

    def test_http_url_only_allows_http_port_80(self):
        policy = PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"])
        self.assertEqual(policy.allow_http_url("http://search.example/path?q=1"), ("93.184.216.34", 80))
        with self.assertRaisesRegex(EgressBlockedError, "port_not_allowed"):
            policy.allow_http_url("https://search.example/path")

    def test_all_dns_answers_are_validated_and_deduplicated(self):
        policy = PublicWebEgressPolicy(resolver=lambda host: ["8.8.8.8", "2001:4860:4860::8888", "8.8.8.8"])
        self.assertEqual(policy.resolve_and_validate("search.example"), ("8.8.8.8", "2001:4860:4860::8888"))
        for bad in ["127.0.0.1", "10.0.0.1", "169.254.169.254", "224.0.0.1", "240.0.0.1", "0.0.0.0", "::1", "fec0::1", "::ffff:127.0.0.1", "bad", "fe80::1%eth0"]:
            with self.subTest(bad=bad), self.assertRaises(EgressBlockedError):
                PublicWebEgressPolicy(resolver=lambda host: ["8.8.8.8", bad]).resolve_and_validate("search.example")

    def test_bad_hostnames_are_rejected_before_dns(self):
        calls = []
        policy = PublicWebEgressPolicy(resolver=lambda host: calls.append(host) or ["8.8.8.8"])
        for host in ["", "localhost", "localhost.localdomain", "x.local", "x.localhost", "user@search.example", "-bad.example", "bad-.example", "a..example", "x\n.example", "8.8.8.8", "::1", "127.1", "2130706433", "0x7f000001", "123.456", "0x8.0x8.0x8.0x8", "8.8.8.0x8", "8.0x80808", "0x", "8.8.8.0x"]:
            with self.subTest(host=host), self.assertRaises(EgressBlockedError):
                policy.resolve_and_validate(host)
        self.assertEqual(calls, [])

    def test_dns_failures_fail_closed(self):
        for result in [[], ["not-an-address"]]:
            with self.subTest(result=result), self.assertRaises(EgressBlockedError):
                PublicWebEgressPolicy(resolver=lambda host: result).resolve_and_validate("search.example")
        def fail(host):
            raise OSError("private resolver detail")
        with self.assertRaises(EgressBlockedError):
            PublicWebEgressPolicy(resolver=fail).resolve_and_validate("search.example")

    def test_bad_http_urls_are_rejected(self):
        policy = PublicWebEgressPolicy(resolver=lambda host: ["8.8.8.8"])
        for url in ["file:///a", "http://8.8.8.8/", "http://user:pass@search.example/", "http://search.example:443/", "http://search.example:bad/", "http://search.example/#fragment", "http://search.example/\r\nX: x", "http://search.example\\@other.example/", "http:///path"]:
            with self.subTest(url=url), self.assertRaises(EgressBlockedError):
                policy.allow_http_url(url)

    def test_public_ip_rules_match_fetch_policy(self):
        for address in ["8.8.8.8", "93.184.216.34", "2001:4860:4860::8888", "100.64.0.1", "::ffff:8.8.8.8", "10.0.0.1", "127.0.0.1", "169.254.169.254", "240.0.0.1", "::1", "fec0::1"]:
            try:
                FetchPolicy.validate_resolved_ip(ipaddress.ip_address(address))
                allowed = True
            except WebFetchBlockedError:
                allowed = False
            try:
                _standalone_validate_resolved_ip(ipaddress.ip_address(address))
                standalone_allowed = True
            except EgressBlockedError:
                standalone_allowed = False
            policy = PublicWebEgressPolicy(resolver=lambda host: [address])
            with self.subTest(address=address):
                self.assertEqual(standalone_allowed, allowed)
                if allowed:
                    self.assertEqual(policy.resolve_and_validate("search.example"), (str(ipaddress.ip_address(address)),))
                else:
                    with self.assertRaises(EgressBlockedError):
                        policy.resolve_and_validate("search.example")

    def test_standalone_image_module_imports_without_project_packages(self):
        path = Path(__file__).parents[1] / "agent" / "skills" / "egress_proxy.py"
        spec = importlib.util.spec_from_file_location("egress_proxy", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        policy = module.PublicWebEgressPolicy(resolver=lambda host: ["8.8.8.8"])
        self.assertEqual(policy.allow_connect("search.example", 443), ("8.8.8.8", 443))
        with self.assertRaises(module.EgressBlockedError):
            module.PublicWebEgressPolicy(resolver=lambda host: ["10.0.0.1"]).allow_connect("search.example", 443)


class MemoryWriter:
    def __init__(self, peer="172.18.0.2"):
        self.data = bytearray()
        self.closed = False
        self.peer = peer

    def write(self, data):
        self.data.extend(data)

    async def drain(self):
        pass

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass

    def is_closing(self):
        return self.closed

    def get_extra_info(self, name):
        return (self.peer, 12345) if name == "peername" else None


def memory_reader(data, eof=True):
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    if eof:
        reader.feed_eof()
    return reader


class StreamConnector:
    def __init__(self, response=b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"):
        self.calls = []
        self.reader = memory_reader(response)
        self.writer = MemoryWriter()

    async def __call__(self, host, port):
        self.calls.append((host, port))
        return self.reader, self.writer


class TestSkillEgressProxy(unittest.IsolatedAsyncioTestCase):
    async def test_proxy_binds_upstream_to_validated_ip_instead_of_reresolving(self):
        connector = RecordingConnector()
        policy = PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"])
        proxy = SkillEgressProxy(policy=policy, connector=connector)
        await proxy.handle_connect("search.example:443")
        self.assertEqual(connector.calls, [("93.184.216.34", 443)])

    async def test_http_redirect_location_is_checked_before_forwarding(self):
        policy = PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"])
        proxy = SkillEgressProxy(policy=policy)
        response = b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/admin\r\n\r\n"
        self.assertEqual(await proxy.filter_http_response(response), b"HTTP/1.1 502 Bad Gateway\r\n\r\n")

    async def test_http_redirect_location_is_preserved_when_public(self):
        policy = PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"])
        proxy = SkillEgressProxy(policy=policy)
        response = b"HTTP/1.1 302 Found\r\nLocation: http://search.example/next\r\n\r\n"
        self.assertEqual(await proxy.filter_http_response(response), response)

    async def test_healthz_returns_policy_declaration(self):
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]))
        self.assertEqual(await proxy.health_response(), b'{"policy":"public_web_v1"}')

    async def request(self, raw, response=b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok", peer="172.18.0.2"):
        connector = StreamConnector(response)
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]), connector=connector)
        client = MemoryWriter(peer)
        await proxy._handle_client(memory_reader(raw), client)
        return bytes(client.data), connector

    async def test_forward_normalizes_host_origin_target_and_closes_connection(self):
        response, connector = await self.request(b"GET http://search.example/a?q=1 HTTP/1.1\r\nHost: search.example\r\nConnection: keep-alive\r\nProxy-Connection: keep-alive\r\nAccept: text/html\r\n\r\n")
        self.assertEqual(connector.calls, [("93.184.216.34", 80)])
        self.assertEqual(bytes(connector.writer.data), b"GET /a?q=1 HTTP/1.1\r\nHost: search.example\r\nAccept: text/html\r\nConnection: close\r\n\r\n")
        self.assertTrue(response.endswith(b"ok"))
        self.assertTrue(connector.writer.closed)

    async def test_head_uses_origin_form(self):
        response, connector = await self.request(b"HEAD http://search.example HTTP/1.1\r\nHost: search.example\r\n\r\n", b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\n")
        self.assertTrue(bytes(connector.writer.data).startswith(b"HEAD / HTTP/1.1\r\n"))
        self.assertIn(b"200 OK", response)

    async def test_unsupported_requests_never_connect(self):
        requests = [
            b"POST http://search.example/ HTTP/1.1\r\nHost: search.example\r\n\r\n",
            b"GET http://search.example/ HTTP/1.0\r\nHost: search.example\r\n\r\n",
            b"GET /relative HTTP/1.1\r\nHost: search.example\r\n\r\n",
            b"GET http://search.example/ HTTP/1.1\r\nHost: different.example\r\n\r\n",
            b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\nHost: other.example\r\n\r\n",
            b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\nBad Header: value\r\n\r\n",
            b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\nAuthorization: Bearer private\r\n\r\n",
        ]
        for method, target in [(b"CONNECT", b"search.example:443"), (b"GET", b"http://search.example/"), (b"GET", b"/healthz")]:
            for header in [b"Transfer-Encoding: chunked", b"Content-Length: 1", b"Content-Length: 65537", b"Proxy-Authorization: Basic secret", b"Upgrade: websocket", b"Connection: keep-alive, Upgrade", b"Sec-WebSocket-Key: secret", b"Content-Length: 0\r\nContent-Length: 1"]:
                requests.append(method + b" " + target + b" HTTP/1.1\r\nHost: search.example\r\n" + header + b"\r\n\r\nx")
        for raw in requests:
            with self.subTest(raw=raw):
                response, connector = await self.request(raw)
                self.assertTrue(response.startswith((b"HTTP/1.1 400", b"HTTP/1.1 405")), response)
                self.assertEqual(connector.calls, [])

    async def test_healthz_only_accepts_local_network_probe(self):
        for peer in ["127.0.0.1", "172.18.0.2", "::1"]:
            response, connector = await self.request(b"GET /healthz HTTP/1.1\r\nHost: skill-egress-proxy:3128\r\n\r\n", peer=peer)
            self.assertTrue(response.startswith(b"HTTP/1.1 200"))
            self.assertEqual(response.split(b"\r\n\r\n")[1], b'{"policy":"public_web_v1"}')
            self.assertEqual(connector.calls, [])
        response, connector = await self.request(b"GET /healthz HTTP/1.1\r\nHost: skill-egress-proxy:3128\r\n\r\n", peer="8.8.8.8")
        self.assertTrue(response.startswith(b"HTTP/1.1 403"))
        self.assertEqual(connector.calls, [])

    async def test_each_connect_revalidates_dns_and_never_falls_back_to_hostname(self):
        answers = iter([["93.184.216.34"], ["10.0.0.4"]])
        connector = RecordingConnector()
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: next(answers)), connector=connector)
        await proxy.handle_connect("search.example:443")
        with self.assertRaises(EgressBlockedError):
            await proxy.handle_connect("search.example:443")
        self.assertEqual(connector.calls, [("93.184.216.34", 443)])

    async def test_redirects_check_all_locations_and_relative_targets(self):
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]))
        for status in [301, 302, 303, 307, 308]:
            for location in [b"http://127.0.0.1/private", b"http://local.local/", b"file:///secret", b"http://search.example:22/", b"http://user:pass@search.example/", b"///127.0.0.1/private", b"/\t//127.0.0.1/private", b"http:///127.0.0.1/private", b"http://search.example/\r\nLocation: http://127.0.0.1/"]:
                raw = b"HTTP/1.1 " + str(status).encode() + b" Redirect\r\nLocation: " + location + b"\r\n\r\n"
                with self.subTest(status=status, location=location):
                    self.assertEqual(await proxy.filter_http_response(raw, "http://search.example/start"), b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
        for location in [b"/relative", b"https://search.example/secure", b"//search.example/next"]:
            raw = b"HTTP/1.1 302 Found\r\nLocation: " + location + b"\r\n\r\n"
            self.assertEqual(await proxy.filter_http_response(raw, "http://search.example/start"), raw)
        raw = b"HTTP/1.1 200 OK\r\nLocation: http://127.0.0.1/\r\n\r\n"
        self.assertEqual(await proxy.filter_http_response(raw), raw)

    async def test_unsafe_redirect_body_is_not_forwarded(self):
        response, connector = await self.request(b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\n\r\n", b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/private\r\n\r\nsensitive")
        self.assertEqual(response, b"HTTP/1.1 502 Bad Gateway\r\n\r\n")

    async def test_connect_tunnel_forwards_both_directions(self):
        client = MemoryWriter()
        connector = StreamConnector(b"server-tls-bytes")
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]), connector=connector)
        await proxy._handle_client(memory_reader(b"CONNECT search.example:443 HTTP/1.1\r\nHost: search.example:443\r\n\r\nclient-tls-bytes"), client)
        self.assertEqual(connector.calls, [("93.184.216.34", 443)])
        self.assertTrue(bytes(client.data).endswith(b"server-tls-bytes"))
        self.assertEqual(bytes(connector.writer.data), b"client-tls-bytes")
        self.assertTrue(client.closed)
        self.assertTrue(connector.writer.closed)

    async def test_http11_connect_requires_matching_host_header(self):
        for host in [b"", b"search.example:443:80", b"other.example:443"]:
            with self.subTest(host=host):
                headers = b"" if not host else b"Host: " + host + b"\r\n"
                response, connector = await self.request(b"CONNECT search.example:443 HTTP/1.1\r\n" + headers + b"\r\n")
                self.assertTrue(response.startswith(b"HTTP/1.1 400"))
                self.assertEqual(connector.calls, [])

    async def test_connect_aggregate_budget_stops_excess_data(self):
        client = MemoryWriter()
        connector = StreamConnector(b"b" * 11)
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]), connector=connector)
        proxy.MAX_TRANSFER_BYTES = 16
        await proxy._handle_client(memory_reader(b"CONNECT search.example:443 HTTP/1.1\r\nHost: search.example:443\r\n\r\n" + b"a" * 11), client)
        payload = bytes(client.data).split(b"\r\n\r\n", 1)[1]
        self.assertLessEqual(len(payload) + len(connector.writer.data), 16)
        self.assertTrue(client.closed)

    async def test_idle_connections_timeout_and_close(self):
        client = MemoryWriter()
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]))
        proxy.IDLE_TIMEOUT_SECONDS = 0.01
        await proxy._handle_client(memory_reader(b"", eof=False), client)
        self.assertTrue(client.closed)

    async def test_http_response_streams_without_waiting_for_eof(self):
        class StreamingReader:
            def __init__(self, client):
                self.client = client
                self.stage = 0
            async def readuntil(self, separator):
                return b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n"
            async def read(self, size):
                if self.stage == 0:
                    self.stage += 1
                    return b"ok"
                if not bytes(self.client.data).endswith(b"ok"):
                    raise AssertionError("proxy buffered response body")
                return b""
        client = MemoryWriter()
        upstream_writer = MemoryWriter()
        async def connect(host, port):
            return StreamingReader(client), upstream_writer
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]), connector=connect)
        await proxy._handle_client(memory_reader(b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\n\r\n"), client)
        self.assertTrue(bytes(client.data).endswith(b"ok"))

    async def test_upstream_upgrade_and_malformed_headers_are_rejected(self):
        for upstream in [b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\ntunnel", b"garbage\r\n\r\n", b"HTTP/1.1 200 OK\r\nBad header: x\r\n\r\n"]:
            with self.subTest(upstream=upstream):
                response, connector = await self.request(b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\n\r\n", upstream)
                self.assertEqual(response, b"HTTP/1.1 502 Bad Gateway\r\n\r\n")

    async def test_default_connector_uses_numeric_only_flag(self):
        from src.agent.skills.egress_proxy import _numeric_connector
        import socket
        with patch("src.agent.skills.egress_proxy.asyncio.open_connection", return_value=("reader", "writer")) as connect:
            self.assertEqual(await _numeric_connector("93.184.216.34", 443), ("reader", "writer"))
            connect.assert_awaited_once_with("93.184.216.34", 443, flags=socket.AI_NUMERICHOST)

    async def test_oversized_headers_are_rejected_before_connect(self):
        raw = b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\nX-Padding: " + b"x" * 17000 + b"\r\n\r\n"
        response, connector = await self.request(raw)
        self.assertTrue(response.startswith(b"HTTP/1.1 400"))
        self.assertEqual(connector.calls, [])

    async def test_blocked_destination_returns_403_without_upstream_connect(self):
        for target in [b"http://127.0.0.1/private", b"http://local.local/", b"http://localhost/", b"http://169.254.169.254/"]:
            host = target.split(b"/", 3)[2]
            response, connector = await self.request(b"GET " + target + b" HTTP/1.1\r\nHost: " + host + b"\r\n\r\n")
            self.assertTrue(response.startswith(b"HTTP/1.1 403"))
            self.assertEqual(connector.calls, [])

    async def test_connection_failure_returns_502_and_closes_client(self):
        async def connect(host, port):
            raise OSError("private host information")
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]), connector=connect)
        client = MemoryWriter()
        await proxy._handle_client(memory_reader(b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\n\r\n"), client)
        self.assertEqual(bytes(client.data), b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
        self.assertTrue(client.closed)

    async def test_http_budget_includes_request_and_response_bytes(self):
        connector = StreamConnector(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n" + b"x" * 100)
        client = MemoryWriter()
        proxy = SkillEgressProxy(policy=PublicWebEgressPolicy(resolver=lambda host: ["93.184.216.34"]), connector=connector)
        proxy.MAX_TRANSFER_BYTES = 150
        await proxy._handle_client(memory_reader(b"GET http://search.example/ HTTP/1.1\r\nHost: search.example\r\n\r\n"), client)
        self.assertLessEqual(len(connector.writer.data) + len(client.data), 150)
        self.assertNotIn(b"x" * 100, client.data)
        self.assertTrue(client.closed)

    async def test_idle_tunnel_closes_and_cancels_both_streams(self):
        class StalledReader:
            def __init__(self):
                self.cancelled = False
            async def read(self, size):
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
        left, right = StalledReader(), StalledReader()
        proxy = SkillEgressProxy()
        proxy.IDLE_TIMEOUT_SECONDS = 0.01
        with self.assertRaises(asyncio.TimeoutError):
            await proxy._relay(left, MemoryWriter(), right, MemoryWriter())
        self.assertTrue(left.cancelled)
        self.assertTrue(right.cancelled)

    async def test_tunnel_limit_cancels_other_direction(self):
        class OversizedReader:
            async def read(self, size):
                await asyncio.sleep(0.01)
                return b"x" * 20
        class StalledReader:
            cancelled = False
            async def read(self, size):
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
        right = StalledReader()
        proxy = SkillEgressProxy()
        proxy.MAX_TRANSFER_BYTES = 10
        with self.assertRaises(EgressBlockedError):
            await proxy._relay(OversizedReader(), MemoryWriter(), right, MemoryWriter())
        self.assertTrue(right.cancelled)


if __name__ == "__main__":
    unittest.main()
