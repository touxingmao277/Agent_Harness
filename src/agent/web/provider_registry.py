"""网页搜索与抓取提供方的注册表。

服务启动时由调用方构造并注册提供方；查询时只按配置名称查找，
不会隐式创建网络客户端或在提供方缺失时切换到其他实现。
"""

from collections.abc import Mapping

from .providers.base import FetchProvider, SearchProvider


class ProviderUnavailableError(RuntimeError):
    """配置指定的提供方未注册时抛出的异常。"""

    def __init__(self, provider_kind: str, provider_name: str) -> None:
        self.provider_kind = provider_kind
        self.provider_name = provider_name
        super().__init__(f"{provider_kind} provider is unavailable: {provider_name}")


class ProviderRegistry:
    """按名称查找预先构造的搜索或抓取提供方。"""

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
