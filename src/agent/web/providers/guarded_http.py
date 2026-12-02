"""HTTP fetch provider with manual redirects and a public-network-only policy."""

from contextlib import asynccontextmanager
from html.parser import HTMLParser
from typing import Any, AsyncIterator
from urllib.parse import urljoin

import httpx

from ..contracts import FetchResponse
from ..fetch_policy import FetchPolicy, WebFetchBlockedError


_ALLOWED_CONTENT_TYPES = {
    "text/html",
    "text/plain",
    "text/markdown",
    "application/json",
}
_REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}
_IGNORED_HTML_TAGS = {"script", "style", "iframe", "form", "nav", "footer"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignored_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag.lower() in _IGNORED_HTML_TAGS:
            self._ignored_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in _IGNORED_HTML_TAGS and self._ignored_depth:
            self._ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._ignored_depth:
            self._parts.append(data)

    def text(self) -> str:
        return " ".join(" ".join(self._parts).split())


def _normalize_content(content: str, content_type: str) -> str:
    if content_type == "text/html":
        parser = _TextExtractor()
        parser.feed(content)
        parser.close()
        return parser.text()
    return content.strip()


class GuardedHttpFetchProvider:
    """Fetch public text responses without executing active page content."""

    name = "guarded_http"

    def __init__(
        self,
        *,
        client: Any | None = None,
        policy: FetchPolicy | None = None,
        max_bytes: int = 1_048_576,
        max_redirects: int = 3,
        timeout: float = 20.0,
    ) -> None:
        self._client = client
        self._policy = policy or FetchPolicy()
        # Configuration validates the production lower bound.  The provider
        # itself must honour an injected cap so callers and tests can apply a
        # stricter policy for a particular operation.
        self._max_bytes = max(1, max_bytes)
        self._max_redirects = max(0, max_redirects)
        self._timeout = timeout

    @asynccontextmanager
    async def _stream(self, url: str) -> AsyncIterator[Any]:
        request_kwargs = {
            "follow_redirects": False,
            "headers": {
                "Accept": "text/html,text/plain,text/markdown,application/json;q=0.9",
                "User-Agent": "ERP-Agent/1.0 GuardedWebFetch",
            },
        }
        if self._client is not None:
            async with self._client.stream("GET", url, **request_kwargs) as response:
                yield response
            return

        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False) as client:
            async with client.stream("GET", url, **request_kwargs) as response:
                yield response

    async def fetch(self, url: str, *, max_chars: int) -> FetchResponse:
        current_url = url
        redirects = 0

        while True:
            try:
                if redirects:
                    self._policy.validate_redirect(current_url)
                else:
                    self._policy.validate_url(current_url)
            except WebFetchBlockedError:
                return FetchResponse(
                    url=current_url,
                    status="blocked",
                    error_code="blocked_target",
                    warnings=["Fetch target was blocked by the public-network policy."],
                )

            try:
                async with self._stream(current_url) as response:
                    status_code = response.status_code
                    headers = response.headers

                    if status_code in _REDIRECT_STATUS_CODES:
                        location = headers.get("location")
                        if not location:
                            return FetchResponse(
                                url=current_url,
                                status="error",
                                error_code="missing_redirect_location",
                            )
                        if redirects >= self._max_redirects:
                            return FetchResponse(
                                url=current_url,
                                status="error",
                                error_code="too_many_redirects",
                            )
                        current_url = urljoin(current_url, location)
                        redirects += 1
                        continue

                    if status_code == 404:
                        return FetchResponse(url=current_url, status="not_found", error_code="http_404")
                    if status_code < 200 or status_code >= 300:
                        return FetchResponse(
                            url=current_url,
                            status="error",
                            error_code=f"http_{status_code}",
                        )

                    content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type not in _ALLOWED_CONTENT_TYPES:
                        return FetchResponse(
                            url=current_url,
                            status="error",
                            content_type=content_type or None,
                            error_code="unsupported_content_type",
                        )

                    content_length = headers.get("content-length")
                    if content_length:
                        try:
                            if int(content_length) > self._max_bytes:
                                return FetchResponse(
                                    url=current_url,
                                    status="error",
                                    content_type=content_type,
                                    error_code="response_too_large",
                                )
                        except ValueError:
                            return FetchResponse(
                                url=current_url,
                                status="error",
                                content_type=content_type,
                                error_code="invalid_content_length",
                            )

                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > self._max_bytes:
                            return FetchResponse(
                                url=current_url,
                                status="error",
                                content_type=content_type,
                                error_code="response_too_large",
                            )

                    encoding = getattr(response, "encoding", None) or "utf-8"
                    text = _normalize_content(body.decode(encoding, errors="replace"), content_type)
                    warnings: list[str] = []
                    if max_chars >= 0 and len(text) > max_chars:
                        text = text[:max_chars]
                        warnings.append("content_truncated")
                    return FetchResponse(
                        url=current_url,
                        status="success",
                        content=text,
                        content_type=content_type,
                        warnings=warnings,
                    )
            except httpx.TimeoutException:
                return FetchResponse(url=current_url, status="unavailable", error_code="timeout")
            except httpx.HTTPError:
                return FetchResponse(url=current_url, status="unavailable", error_code="network_error")
            except (OSError, ValueError):
                return FetchResponse(url=current_url, status="error", error_code="fetch_error")
