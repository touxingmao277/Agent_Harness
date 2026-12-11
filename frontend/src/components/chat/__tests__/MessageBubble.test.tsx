/** 消息气泡测试：验证正文、附件和网页来源渲染。 */

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import MessageBubble from "../MessageBubble";

describe("MessageBubble", () => {
  it("marks failed turns and shows the error correlation id", () => {
    render(
      <MessageBubble
        message={{
          id: "assistant-failed",
          role: "assistant",
          content: "服务内部错误，请稍后重试。",
          status: "failed",
          errorId: "error-123",
          timestamp: 0,
        }}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("本轮执行失败（错误 ID：error-123）");
  });

  it("renders GFM tables in a locally scrollable container", () => {
    const { container } = render(
      <MessageBubble
        showToolCalls={false}
        message={{
          id: "assistant-1",
          role: "assistant",
          content: "| 供应商 | 评级 |\n|---|---|\n| Supplier A | A |",
          attachments: [],
          timestamp: 0,
        }}
      />,
    );

    expect(container.querySelector("table")).toBeInTheDocument();
    expect(container.querySelector("table")?.parentElement).toHaveClass("overflow-x-auto");
    expect(screen.getByText("Supplier A")).toBeInTheDocument();
  });

  it("renders the final report body exactly once", () => {
    render(
      <MessageBubble
        message={{ id: "final", role: "assistant", content: "本轮报告完成", timestamp: 0 }}
        showToolCalls={false}
      />,
    );
    expect(screen.getAllByText("本轮报告完成")).toHaveLength(1);
  });

  it("renders local Skill terminal state and web evidence in one message", () => {
    render(
      <MessageBubble
        showToolCalls={false}
        message={{
          id: "local-skill-result",
          role: "assistant",
          content: "本地 Skill 已返回可验证来源。",
          timestamp: 0,
          skillOperations: [{
            operationId: "local-skill-accepted-1",
            type: "local_executable_skill",
            status: "succeeded",
            summary: "本地 Skill 已在受控环境中完成执行，并返回可验证来源。",
            skillRef: "accepted-web-search@1.0.0",
            provider: "local_skill",
          }],
          webEvidence: [{
            query: "example.com",
            searchedAt: "2026-11-13T00:00:00+00:00",
            provider: "local_skill:accepted-web-search",
            intent: "general",
            status: "success",
            sources: [{
              id: "source-1",
              title: "Example Domain",
              url: "https://example.com/",
              sourceKind: "unknown",
            }],
            limitations: [],
          }],
        }}
      />,
    );

    expect(screen.getByLabelText("Skill 操作")).toBeInTheDocument();
    expect(screen.getByText("accepted-web-search@1.0.0")).toBeInTheDocument();
    expect(screen.getByText("网页来源")).toBeInTheDocument();
    expect(screen.getByText("Example Domain")).toHaveAttribute("href", "https://example.com/");
  });
});
