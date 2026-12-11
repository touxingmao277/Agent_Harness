/** 网页证据面板测试：验证来源链接和限制说明。 */

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import WebEvidencePanel from "../WebEvidencePanel";

describe("WebEvidencePanel", () => {
  it("renders nothing when evidence is absent", () => {
    const { container } = render(<WebEvidencePanel evidence={[]} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("renders a concise source list and limitations", () => {
    render(
      <WebEvidencePanel
        evidence={[
          {
            query: "SkillHub",
            searchedAt: "2026-01-01T00:00:00+00:00",
            provider: "fake_search",
            sources: [{ id: "s1", title: "SkillHub", url: "https://example.test/skillhub" }],
            limitations: ["official_source_missing"],
          },
        ]}
      />,
    );

    expect(screen.getByLabelText("网页来源")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "SkillHub" })).toHaveAttribute(
      "href",
      "https://example.test/skillhub",
    );
    expect(screen.getByText("官方来源缺失")).toBeInTheDocument();
  });

  it("renders official successful fetch metadata and marks failed sources unverified", () => {
    render(
      <WebEvidencePanel
        evidence={[
          {
            query: "DeepSeek latest model",
            searchedAt: "2026-01-01T00:00:00+00:00",
            provider: "bocha_web_search",
            intent: "latest",
            status: "success",
            sources: [
              {
                title: "Official docs",
                url: "https://api.deepseek.com/docs",
                officialDomainMatch: true,
                fetchStatus: "success",
                fetchedAt: "2026-01-01T00:00:01+00:00",
                publishedAt: "2025-12-31T00:00:00+00:00",
                lastCrawledAt: "2026-01-01T00:00:00+00:00",
                excerpt: "Current model list.",
              },
              {
                title: "Unavailable source",
                url: "https://example.test/unavailable",
                fetchStatus: "error",
              },
            ],
            limitations: ["official_fetch_failed", "publication_date_unavailable"],
          },
        ]}
      />,
    );

    const sourceStatuses = screen.getAllByLabelText("来源验证状态");
    expect(sourceStatuses[0]).toHaveTextContent("官方域名匹配");
    expect(sourceStatuses[0]).toHaveTextContent("已抓取");
    expect(sourceStatuses[0]).toHaveTextContent("发布日期");
    expect(sourceStatuses[0]).toHaveTextContent("最近抓取");
    expect(sourceStatuses[1]).toHaveTextContent("未核实");
    expect(screen.getByText("Current model list.")).toBeInTheDocument();
    expect(screen.getByLabelText("证据限制")).toHaveTextContent("官方页面抓取失败");
    expect(screen.getByLabelText("证据限制")).toHaveTextContent("未获得发布日期");
  });
});
