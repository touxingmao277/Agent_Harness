"""网页证据约束。

搜索结果可能缺少来源、发布日期或可访问的正文。这里集中判断这些限制，
让上层在生成回答时能够区分“找到网页”和“有足够证据确认最新或官方”。
"""

from .contracts import EvidenceBundle


class EvidencePolicy:
    """根据实际获取的来源和正文，生成供上层使用的限制代码。"""

    _OFFICIAL_INTENTS = {"latest", "official"}

    def has_official_source(self, bundle: EvidenceBundle) -> bool:
        return any(source.official_domain_match for source in bundle.sources)

    def has_successful_official_fetch(self, bundle: EvidenceBundle) -> bool:
        return any(
            source.official_domain_match and source.fetch_status == "success"
            for source in bundle.sources
        )

    def conclusion_limitations(self, bundle: EvidenceBundle) -> list[str]:
        """保留搜索阶段的限制，并补充来源、时效性和抓取状态的限制。"""
        limitations = list(bundle.limitations)
        # 无来源时不能仅凭搜索摘要或模型记忆断言资源存在。
        if not bundle.sources:
            limitations.append("cannot_confirm_existence")
        # 最新和官方查询还需要匹配官方域名，并成功抓取正文。
        if bundle.intent in self._OFFICIAL_INTENTS:
            if not self.has_official_source(bundle):
                limitations.append("official_source_missing")
            elif not self.has_successful_official_fetch(bundle):
                limitations.append("official_fetch_failed")
            if bundle.intent == "latest" and not any(source.published_at for source in bundle.sources):
                limitations.append("publication_date_unavailable")
        if any(fetch.status != "success" for fetch in bundle.fetches):
            limitations.append("fetch_failed")
        # 保留首次出现顺序，避免多个检查产生重复提示。
        return list(dict.fromkeys(limitations))
