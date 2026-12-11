/** 工具调用展示测试：验证参数、结果和状态文案。 */

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ToolCallDisplay from "../ToolCallDisplay";

describe("ToolCallDisplay", () => {
  it("labels returned tool data without claiming the business action succeeded", () => {
    render(<ToolCallDisplay toolCalls={[{ id: "tool-1", name: "unknown_tool", args: '{"id":1}', result: "已收到响应", status: "done" }]} />);
    expect(screen.getByText("1 项工具操作")).toBeInTheDocument();
    expect(screen.getByText("已返回")).toBeInTheDocument();
    expect(screen.queryByText("已完成")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /1 项工具操作/ }));
    expect(screen.getByText("unknown_tool")).toBeInTheDocument();
    expect(screen.getByText((_, element) => element?.tagName === "PRE" && element.textContent?.includes('"id": 1') === true)).toBeInTheDocument();
  });

  it("keeps a real error distinct from an ordinary result", () => {
    render(<ToolCallDisplay toolCalls={[{ id: "tool-2", name: "order_create", args: "", status: "error" }]} />);
    expect(screen.getByText("1 项失败")).toBeInTheDocument();
  });
});
