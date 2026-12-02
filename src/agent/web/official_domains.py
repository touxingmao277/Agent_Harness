"""Validation and matching for configured official Web hostnames."""

import re


_HOSTNAME_PATTERN = re.compile(
    r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z"
)


def normalize_official_domains(value: str) -> tuple[str, ...]:
    """Return unique, valid configured hostnames in their input order."""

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
    """Match an official domain only at a hostname label boundary."""

    normalized_host = hostname.strip().rstrip(".").lower() if isinstance(hostname, str) else ""
    return any(
        normalized_host == domain or normalized_host.endswith(f".{domain}")
        for domain in domains
    )
