"""Rules that prevent Web evidence from being overstated by the agent."""

from .contracts import EvidenceBundle


class EvidencePolicy:
    """Derive explicit limitations from the actual evidence collected."""

    _OFFICIAL_INTENTS = {"latest", "official"}

    def has_official_source(self, bundle: EvidenceBundle) -> bool:
        return any(source.official_domain_match for source in bundle.sources)

    def has_successful_official_fetch(self, bundle: EvidenceBundle) -> bool:
        return any(
            source.official_domain_match and source.fetch_status == "success"
            for source in bundle.sources
        )

    def conclusion_limitations(self, bundle: EvidenceBundle) -> list[str]:
        limitations = list(bundle.limitations)
        if not bundle.sources:
            limitations.append("cannot_confirm_existence")
        if bundle.intent in self._OFFICIAL_INTENTS:
            if not self.has_official_source(bundle):
                limitations.append("official_source_missing")
            elif not self.has_successful_official_fetch(bundle):
                limitations.append("official_fetch_failed")
            if bundle.intent == "latest" and not any(source.published_at for source in bundle.sources):
                limitations.append("publication_date_unavailable")
        if any(fetch.status != "success" for fetch in bundle.fetches):
            limitations.append("fetch_failed")
        return list(dict.fromkeys(limitations))
