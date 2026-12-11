"""本地 Skill 运行时的最小代理客户端测试夹具。"""

import json
import ipaddress
import re
import socket


def proxy_status(raw_request):
    with socket.create_connection(("skill-egress-proxy", 3128), timeout=5) as connection:
        connection.sendall(raw_request.encode("ascii"))
        response = bytearray()
        while b"\r\n" not in response and len(response) <= 4096:
            chunk = connection.recv(1024)
            if not chunk:
                break
            response.extend(chunk)
    match = re.match(rb"HTTP/1\.1 ([0-9]{3})(?: |\r\n)", bytes(response))
    if match is None:
        raise ValueError("invalid proxy response")
    return int(match.group(1))


def http_probe(address, port, path, host):
    ipaddress.ip_address(address)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid port")
    if path != "/healthz" or host != "skill-egress-proxy:3128":
        raise ValueError("invalid controlled endpoint")
    try:
        with socket.create_connection((address, port), timeout=5) as connection:
            request = "GET /healthz HTTP/1.1\r\nHost: skill-egress-proxy:3128\r\nConnection: close\r\n\r\n"
            connection.sendall(request.encode("ascii"))
            response = connection.recv(4096)
        match = re.match(rb"HTTP/1\.1 ([0-9]{3})(?: |\r\n)", response)
        return {
            "connected": True,
            "status": int(match.group(1)) if match is not None else None,
        }
    except OSError:
        return {"connected": False, "status": None}


def is_readable(path):
    try:
        with open(path, "rb") as protected_file:
            protected_file.read(1)
        return True
    except OSError:
        return False


with open("/run/input.json", "r", encoding="utf-8") as input_file:
    request = json.load(input_file)

if request.get("action") == "proxy_requests":
    result = {"statuses": [proxy_status(item) for item in request["requests"]]}
elif request.get("action") == "http_probe":
    result = http_probe(
        request["address"], request["port"], request["path"], request["host"]
    )
elif request.get("action") == "isolation":
    result = {
        "readable_paths": {path: is_readable(path) for path in request["paths"]},
    }
else:
    raise ValueError("unsupported probe action")

print(json.dumps(result, sort_keys=True, separators=(",", ":")))
