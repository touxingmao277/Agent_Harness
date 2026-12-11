"""网页能力层的提供方协议。

协议只描述调用方需要的异步接口，不绑定具体网络库，
因此生产提供方和测试替身可以被注册到同一个服务中。
"""

from typing import Protocol

from ..contracts import FetchResponse, SearchRequest, SearchResponse


class SearchProvider(Protocol):
    """返回结构化、可引用搜索来源的提供方。"""

    name: str

    async def search(self, request: SearchRequest) -> SearchResponse:
        """执行搜索，不依赖 Agent 自行生成来源文本。"""


class FetchProvider(Protocol):
    """在配置的安全策略下抓取一个 URL 的提供方。"""

    name: str

    async def fetch(self, url: str, *, max_chars: int) -> FetchResponse:
        """抓取有长度限制的外部不可信文本。"""
