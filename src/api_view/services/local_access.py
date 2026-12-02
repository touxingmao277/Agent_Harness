"""Direct-client and origin restrictions for local-only audit endpoints."""

import ipaddress
from urllib.parse import urlsplit

from starlette.responses import JSONResponse


class LocalReadOnlyAccessMiddleware:
    def __init__(self, app, *, allowed_hosts: set[str], allowed_origins: set[str]):
        self.app = app
        self.allowed_hosts = {value.lower().strip("[]") for value in allowed_hosts}
        self.allowed_origins = set(allowed_origins)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if not (path == "/api/diagnostics" or path.startswith("/api/diagnostics/") or path == "/api/audit" or path.startswith("/api/audit/")):
            await self.app(scope, receive, send)
            return
        headers = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope.get("headers", [])}
        host_value = headers.get("host", "").lower()
        if host_value.startswith("[") and "]" in host_value:
            host_header = host_value[1:host_value.index("]")]
        else:
            host_header = host_value.rsplit(":", 1)[0] if host_value.count(":") == 1 else host_value
        client = scope.get("client")
        try:
            address = ipaddress.ip_address(client[0]) if client else None
        except ValueError:
            address = None
        origin = headers.get("origin")
        denied = address is None or not address.is_loopback or host_header not in self.allowed_hosts
        if origin:
            parsed = urlsplit(origin)
            origin_host = parsed.hostname or ""
            denied = denied or origin not in self.allowed_origins or origin_host.lower().strip("[]") not in self.allowed_hosts
        if denied:
            response = JSONResponse({"detail": "Local access required"}, status_code=403)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
