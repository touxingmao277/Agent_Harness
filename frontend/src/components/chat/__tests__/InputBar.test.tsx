/** 输入栏测试：验证发送、排队和取消交互。 */

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import InputBar from "../InputBar";

describe("InputBar", () => {
  it("shows queued messages and supports removing and clearing them", () => {
    const onRemoveQueued = vi.fn();
    const onClearQueue = vi.fn();
    render(<InputBar onSend={vi.fn()} queue={[{ id: "q-1", text: "查询库存" }, { id: "q-2", text: "对比供应商" }]} onRemoveQueued={onRemoveQueued} onClearQueue={onClearQueue} />);
    expect(screen.getByText("查询库存")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "移除排队消息 查询库存" }));
    expect(onRemoveQueued).toHaveBeenCalledWith("q-1");
    fireEvent.click(screen.getByRole("button", { name: "清空排队消息" }));
    expect(onClearQueue).toHaveBeenCalledOnce();
  });

  it("sends the draft and exposes a client-stop action", () => {
    const onSend = vi.fn();
    const onStop = vi.fn();
    render(<InputBar onSend={onSend} canStop onStop={onStop} />);
    const input = screen.getByRole("textbox", { name: "输入消息" });
    fireEvent.change(input, { target: { value: "查供应商" } });
    fireEvent.click(screen.getByRole("button", { name: "发送消息" }));
    expect(onSend).toHaveBeenCalledWith("查供应商");
    expect(input).toHaveValue("");
    fireEvent.click(screen.getByRole("button", { name: "停止接收响应" }));
    expect(onStop).toHaveBeenCalledOnce();
  });

  it("submits input for queueing while an agent response is streaming", () => {
    const onSend = vi.fn();
    render(<InputBar onSend={onSend} disabled />);
    fireEvent.change(screen.getByRole("textbox", { name: "输入消息" }), { target: { value: "下一条请求" } });
    fireEvent.click(screen.getByRole("button", { name: "发送消息" }));
    expect(onSend).toHaveBeenCalledWith("下一条请求");
  });
});
