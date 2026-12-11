/** 工作详情面板测试：验证任务阶段和工具明细展示。 */

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import WorkDetailsPanel from "../WorkDetailsPanel";

describe("WorkDetailsPanel", () => {
  it("stays hidden until opened", () => {
    render(
      <WorkDetailsPanel
        open={false}
        activeTab="steps"
        phase="idle"
        phaseLabel=""
        streaming={false}
        todoItems={[]}
        toolCalls={[]}
        attachments={[]}
        review={undefined}
        onTabChange={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    expect(screen.queryByRole("complementary", { name: "工作详情" })).not.toBeInTheDocument();
  });

  it("exposes four accessible tabs and handles tab selection and close", () => {
    const onTabChange = vi.fn();
    const onClose = vi.fn();
    render(
      <WorkDetailsPanel
        open
        activeTab="steps"
        phase="executing"
        phaseLabel="执行中"
        streaming
        todoItems={[]}
        toolCalls={[]}
        attachments={[]}
        review={undefined}
        onTabChange={onTabChange}
        onClose={onClose}
      />,
    );

    expect(screen.getByRole("complementary", { name: "工作详情" })).toBeInTheDocument();
    expect(screen.getAllByRole("tab")).toHaveLength(4);
    fireEvent.click(screen.getByRole("tab", { name: /工具/ }));
    expect(onTabChange).toHaveBeenCalledWith("tools");
    fireEvent.click(screen.getByRole("button", { name: "关闭工作详情" }));
    expect(onClose).toHaveBeenCalledOnce();
  });
});
