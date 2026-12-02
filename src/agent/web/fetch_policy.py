"""URL and DNS checks used before every outbound Web fetch hop."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import ipaddress
import socket
from urllib.parse import urlsplit


class WebFetchBlockedError(ValueError):
    """A requested URL is not eligible for an outbound public-Web fetch."""


@dataclass(frozen=True)
class URLValidationResult:
    """A validated public URL and the DNS answers checked for it."""

    url: str
    hostname: str
    resolved_ips: tuple[str, ...]


Resolver = Callable[[str], Sequence[str]]


def _system_resolver(hostname: str) -> tuple[str, ...]:
    try:
        answers = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise WebFetchBlockedError("hostname could not be resolved") from exc

    addresses = tuple(dict.fromkeys(answer[4][0] for answer in answers))
    if not addresses:
        raise WebFetchBlockedError("hostname did not resolve to an address")
    return addresses


class FetchPolicy:
    """Ensure fetches stay on public HTTP(S) hosts, including redirects."""

    def __init__(self, *, resolver: Resolver | None = None) -> None:
        self._resolver = resolver or _system_resolver

    def validate_url(self, url: str) -> URLValidationResult:
        if not isinstance(url, str) or not url.strip():
            raise WebFetchBlockedError("url must be a non-empty HTTP or HTTPS URL")

        normalized_url = url.strip()
        parsed = urlsplit(normalized_url)
        if parsed.scheme.lower() not in {"http", "https"}:
            raise WebFetchBlockedError("only HTTP and HTTPS URLs are allowed")
        if not parsed.hostname:
            raise WebFetchBlockedError("url must include a hostname")
        if parsed.username is not None or parsed.password is not None:
            raise WebFetchBlockedError("URLs containing credentials are not allowed")
        try:
            _ = parsed.port
        except ValueError as exc:
            raise WebFetchBlockedError("url contains an invalid port") from exc

        hostname = parsed.hostname.rstrip(".").lower()
        if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".localhost"):
            raise WebFetchBlockedError("localhost targets are blocked")
        if hostname.endswith(".local"):
            raise WebFetchBlockedError("local network hostnames are blocked")

        try:
            direct_ip = ipaddress.ip_address(hostname)
        except ValueError:
            try:
                resolved_ips = tuple(dict.fromkeys(self._resolver(hostname)))
            except WebFetchBlockedError:
                raise
            except (OSError, ValueError) as exc:
                raise WebFetchBlockedError("hostname could not be resolved") from exc
        else:
            resolved_ips = (str(direct_ip),)

        if not resolved_ips:
            raise WebFetchBlockedError("hostname did not resolve to an address")
        for raw_ip in resolved_ips:
            try:
                address = ipaddress.ip_address(raw_ip)
            except ValueError as exc:
                raise WebFetchBlockedError("hostname resolved to an invalid address") from exc
            self.validate_resolved_ip(address)

        return URLValidationResult(
            url=normalized_url,
            hostname=hostname,
            resolved_ips=tuple(resolved_ips),
        )

    def validate_redirect(self, url: str) -> URLValidationResult:
        """Validate a redirect target with the same public-network policy."""

        return self.validate_url(url)

    @staticmethod
    def validate_resolved_ip(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
        mapped = getattr(address, "ipv4_mapped", None)
        if mapped is not None:
            FetchPolicy.validate_resolved_ip(mapped)
            return

        is_site_local = bool(getattr(address, "is_site_local", False))
        if (
            address.is_loopback
            or address.is_private
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
            or is_site_local
        ):
            raise WebFetchBlockedError("non-public network address is blocked")
