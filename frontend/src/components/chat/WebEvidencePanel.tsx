/**
 * 展示本轮网页搜索的来源和证据限制。
 * 来源链接、抓取状态、发布日期和检索限制分别呈现，避免把抓取时间当作发布日期。
 */
import { ExternalLink, Globe2 } from "lucide-react";
import { WebEvidence } from "@/lib/types";

interface Props {
  evidence: WebEvidence[];
}

const limitationLabels: Record<string, string> = {
  cannot_confirm_existence: "无法确认资源是否存在",
  official_source_missing: "官方来源缺失",
  fetch_failed: "部分来源抓取失败",
  official_fetch_failed: "官方页面抓取失败",
  official_domain_policy_unconfigured: "未配置官方域名规则",
  publication_date_unavailable: "未获得发布日期",
  search_provider_unavailable: "搜索服务暂不可用",
  authentication_failed: "搜索服务认证失败",
  legacy_unstructured_response: "旧搜索结果缺少可验证来源",
};

function formatTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
}

export default function WebEvidencePanel({ evidence }: Props) {
  if (evidence.length === 0) return null;

  return (
    <section aria-label="网页来源" className="mt-3 border-t border-[var(--hairline)] pt-3 text-xs text-[var(--body)]">
      <div className="flex items-center gap-1.5 font-medium text-[var(--ink)]">
        <Globe2 size={14} aria-hidden="true" />
        <span>网页来源</span>
      </div>
      {evidence.map((item, index) => (
        <div key={`${item.provider}-${item.searchedAt}-${index}`} className="mt-2">
          <p className="text-[var(--muted)]">
            {item.query} · {item.provider} · {formatTime(item.searchedAt)}
          </p>
          {item.sources.length > 0 ? (
            <ul className="mt-1 space-y-1">
              {item.sources.map((source, sourceIndex) => (
                <li key={`${source.url}-${sourceIndex}`} className="flex items-start gap-1">
                  <ExternalLink size={12} className="mt-0.5 shrink-0 text-[var(--info)]" aria-hidden="true" />
                  <div className="min-w-0">
                    <a
                      href={source.url}
                      target="_blank"
                      rel="noreferrer"
                      className="break-all text-[var(--info)] underline underline-offset-2 hover:text-[var(--primary)]"
                    >
                      {source.title}
                    </a>
                    {(source.officialDomainMatch || source.fetchStatus || source.fetchedAt || source.excerpt) && (
                      <p aria-label="来源验证状态" className="mt-0.5 text-[var(--muted)]">
                        {source.officialDomainMatch ? "官方域名匹配" : null}
                        {source.officialDomainMatch && source.fetchStatus ? " · " : null}
                        {source.fetchStatus === "success" ? "已抓取" : source.fetchStatus ? "未核实" : null}
                        {source.fetchedAt ? ` · ${formatTime(source.fetchedAt)}` : null}
                        {source.publishedAt ? ` · 发布日期: ${formatTime(source.publishedAt)}` : null}
                        {source.lastCrawledAt ? ` · 最近抓取: ${formatTime(source.lastCrawledAt)}` : null}
                      </p>
                    )}
                    {source.excerpt && <p className="mt-0.5 break-words text-[var(--muted)]">{source.excerpt}</p>}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-[var(--muted)]">未获得可验证来源。</p>
          )}
          {item.limitations.length > 0 && (
            <p aria-label="证据限制" className="mt-1 text-[var(--warning)]">
              {item.limitations.map((item) => limitationLabels[item] ?? item).join("；")}
            </p>
          )}
        </div>
      ))}
    </section>
  );
}
