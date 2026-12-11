/** 历史会话列表测试：验证加载、选择和删除状态。 */

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import HistoryList from "../HistoryList";

describe("HistoryList", () => {
  it("distinguishes loading, empty, and search-empty states", () => {
    const { rerender } = render(<HistoryList conversations={[]} activeThreadId="" onSelect={vi.fn()} onDelete={vi.fn()} loading />);
    expect(screen.getByRole("status")).toHaveTextContent("正在加载会话");
    rerender(<HistoryList conversations={[]} activeThreadId="" onSelect={vi.fn()} onDelete={vi.fn()} />);
    expect(screen.getByText("暂无对话记录")).toBeInTheDocument();
    rerender(<HistoryList conversations={[]} activeThreadId="" onSelect={vi.fn()} onDelete={vi.fn()} searchQuery="不存在" />);
    expect(screen.getByText("没有匹配的对话")).toBeInTheDocument();
  });

  it("shows a retry action when initial history loading fails", () => {
    const onRetry = vi.fn();
    render(<HistoryList conversations={[]} activeThreadId="" onSelect={vi.fn()} onDelete={vi.fn()} loadError="History failed: 503" onRetry={onRetry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("503");
    fireEvent.click(screen.getByRole("button", { name: "重试加载" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
