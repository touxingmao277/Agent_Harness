"""Orchestration for structured Web search, fetch, and evidence bundles."""

from urllib.parse import urlsplit

from ..config import WebCapabilitySettings, get_web_capability_settings
from .contracts import EvidenceBundle, FetchResponse, SearchRequest, SearchResponse
from .evidence_policy import EvidencePolicy
from .official_domains import is_official_domain
from .provider_registry import ProviderRegistry, ProviderUnavailableError
from .providers.guarded_http import GuardedHttpFetchProvider
from .providers.legacy_dashscope import LegacyDashScopeSearchProvider
from .providers.bocha import BochaWebSearchProvider


def build_default_provider_registry(settings: WebCapabilitySettings) -> ProviderRegistry:
    """Build only built-in providers; external search remains opt-in."""

    return ProviderRegistry(
        search_providers={
            "legacy_dashscope": LegacyDashScopeSearchProvider(
                timeout_seconds=settings.search_timeout_seconds,
            ),
            "bocha_web_search": BochaWebSearchProvider(
                api_key=settings.bocha_api_key,
                timeout_seconds=settings.search_timeout_seconds,
                max_results=settings.search_max_results,
            ),
        },
        fetch_providers={
            "guarded_http": GuardedHttpFetchProvider(
                max_bytes=settings.fetch_max_bytes,
                max_redirects=settings.fetch_max_redirects,
            )
        },
    )


class WebService:
    """Provide one structured boundary for evidence-aware Web operations."""

    def __init__(
        self,
        *,
        settings: WebCapabilitySettings | None = None,
        registry: ProviderRegistry | None = None,
        evidence_policy: EvidencePolicy | None = None,
    ) -> None:
        self.settings = settings or get_web_capability_settings()
        self.registry = registry or build_default_provider_registry(self.settings)
        self.evidence_policy = evidence_policy or EvidencePolicy()

    async def search(self, request: SearchRequest) -> SearchResponse:
        provider_name = self.settings.search_provider
        try:
            provider = self.registry.get_search_provider(provider_name)
        except ProviderUnavailableError:
            return SearchResponse(
                provider=provider_name,
                status="unavailable",
                error_code="provider_unavailable",
                warnings=[f"Structured search provider is unavailable: {provider_name}"],
            )
        return await provider.search(request)

    async def fetch(self, url: str, *, max_chars: int) -> FetchResponse:
        provider_name = self.settings.fetch_provider
        try:
            provider = self.registry.get_fetch_provider(provider_name)
        except ProviderUnavailableError:
            return FetchResponse(
                url=url,
                status="unavailable",
                error_code="provider_unavailable",
                warnings=[f"Fetch provider is unavailable: {provider_name}"],
            )
        return await provider.fetch(url, max_chars=max_chars)

    async def build_evidence(self, request: SearchRequest) -> EvidenceBundle:
        search_response = await self.search(request)
        limitations = list(search_response.warnings)
        if request.intent in {"latest", "official"} and not self.settings.official_domains:
            limitations.append("official_domain_policy_unconfigured")

        annotated_sources = [
            source.model_copy(
                update={
                    "official_domain_match": is_official_domain(
                        urlsplit(source.url).hostname or "",
                        self.settings.official_domains,
                    )
                }
            )
            for source in search_response.results
        ]
        sources = sorted(
            annotated_sources,
            key=lambda source: not source.official_domain_match,
        )[:3]
        fetches: list[FetchResponse] = []
        evidence_sources = []

        for source in sources:
            fetch_response = await self.fetch(source.url, max_chars=8_000)
            fetches.append(fetch_response)
            evidence_sources.append(
                source.model_copy(
                    update={
                        "fetch_status": fetch_response.status,
                        "fetched_at": fetch_response.fetched_at,
                        "excerpt": fetch_response.content[:1_000] if fetch_response.status == "success" else "",
                    }
                )
            )

        bundle = EvidenceBundle(
            query=request.query,
            provider=search_response.provider,
            intent=request.intent,
            searched_at=search_response.searched_at,
            sources=evidence_sources,
            fetches=fetches,
            limitations=limitations,
        )
        bundle.limitations = self.evidence_policy.conclusion_limitations(bundle)
        return bundle
