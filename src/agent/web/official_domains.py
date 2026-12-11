"""官方域名的校验和匹配。

配置中只接收主机名，过滤无效值并去重。匹配时要求完整域名标签边界，
避免把伪造前缀或附加后缀的地址误判为官方站点。
"""

import re


_HOSTNAME_PATTERN = re.compile(
    r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z"
)


def normalize_official_domains(value: str) -> tuple[str, ...]:
    """按输入顺序返回去重后的有效主机名。"""

    if not isinstance(value, str):
        return ()

    domains: list[str] = []
    for raw_value in value.split(","):
        hostname = raw_value.strip().rstrip(".").lower()
        if not _HOSTNAME_PATTERN.fullmatch(hostname) or hostname in domains:
            continue
        domains.append(hostname)
    return tuple(domains)


def is_official_domain(hostname: str, domains: tuple[str, ...]) -> bool:
    """仅在完整域名标签边界上匹配官方域名及其子域名。"""

    normalized_host = hostname.strip().rstrip(".").lower() if isinstance(hostname, str) else ""
    return any(
        normalized_host == domain or normalized_host.endswith(f".{domain}")
        for domain in domains
    )
