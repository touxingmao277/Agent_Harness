"""Explicit registry for Web providers selected by configuration."""

from collections.abc import Mapping

from .providers.base import FetchProvider, SearchProvider


class ProviderUnavailableError(RuntimeError):
    """Raised when a configured provider has not been registered."""

    def __init__(self, provider_kind: str, provider_name: str) -> None:
        self.provider_kind = provider_kind
        self.provider_name = provider_name
        super().__init__(f"{provider_kind} provider is unavailable: {provider_name}")


class ProviderRegistry:
    """Look up preconstructed providers without implicit network configuration."""

    def __init__(
        self,
        *,
        search_providers: Mapping[str, SearchProvider] | None = None,
        fetch_providers: Mapping[str, FetchProvider] | None = None,
    ) -> None:
        self._search_providers = dict(search_providers or {})
        self._fetch_providers = dict(fetch_providers or {})

    def get_search_provider(self, name: str) -> SearchProvider:
        provider = self._search_providers.get(name)
        if provider is None:
            raise ProviderUnavailableError("search", name)
        return provider

    def get_fetch_provider(self, name: str) -> FetchProvider:
        provider = self._fetch_providers.get(name)
        if provider is None:
            raise ProviderUnavailableError("fetch", name)
        return provider
