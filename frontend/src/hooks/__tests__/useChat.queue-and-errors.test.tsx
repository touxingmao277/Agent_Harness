/** 聊天 Hook 测试：验证消息队列、中断和错误处理。 */

import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useChat } from "../useChat";
import { SSEEvent } from "@/lib/types";

const mocks = vi.hoisted(() => ({
  onEvent: undefined as ((event: SSEEvent) => void) | undefined,
  onError: undefined as ((error: Error) => void) | undefined,
  start: vi.fn(),
  abort: vi.fn(),
  streamChat: vi.fn(),
  resumeChat: vi.fn(),
}));

vi.mock("@/lib/api", () => ({ streamChat: mocks.streamChat, resumeChat: mocks.resumeChat }));
vi.mock("../useSSE", () => ({
  useSSE: ({ onEvent, onError }: { onEvent: (event: SSEEvent) => void; onError: (error: Error) => void }) => {
    mocks.onEvent = onEvent;
    mocks.onError = onError;
    return { start: mocks.start, abort: mocks.abort };
  },
}));

describe("useChat interrupt and queue safety", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    mocks.start.mockReset();
    mocks.start.mockImplementation(() => undefined);
    mocks.abort.mockReset();
  });

  it("does not mark todos complete or send queued work after an interrupted done event", () => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("查供应商"));
    act(() => mocks.onEvent?.({ type: "todo_update", todos: [{ id: "step-1", content: "读取供应商", status: "in_progress" }] }));
    act(() => result.current.sendMessage("创建采购订单"));

    act(() => mocks.onEvent?.({ type: "interrupt", interrupt_type: "hitl_approval", data: { interrupt_type: "hitl_approval" } }));
    act(() => mocks.onEvent?.({ type: "done", thread_id: "thread-1", interrupted: true }));

    expect(result.current.interrupted).toBe(true);
    expect(result.current.phase).not.toBe("done");
    expect(result.current.todoItems[0].status).toBe("in_progress");
    expect(mocks.start).toHaveBeenCalledTimes(1);
    expect(result.current.pendingQueue.map((item) => item.text)).toEqual(["创建采购订单"]);
  });

  it("does not advance queued work when the stream reports an error", () => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("查询订单"));
    act(() => result.current.sendMessage("再查库存"));
    act(() => mocks.onEvent?.({ type: "error", message: "服务暂不可用" }));

    expect(result.current.error).toBe("服务暂不可用");
    expect(result.current.pendingQueue.map((item) => item.text)).toEqual(["再查库存"]);
    expect(mocks.start).toHaveBeenCalledTimes(1);
  });

  it("renders a failed assistant turn with the server error correlation id", () => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("查询订单"));
    act(() => mocks.onEvent?.({
      type: "error",
      message: "服务内部错误，请稍后重试。",
      error_id: "0123456789abcdef0123456789abcdef",
      error_code: "agent_store_error",
    }));

    const failed = result.current.messages.at(-1);
    expect(failed?.status).toBe("failed");
    expect(failed?.errorId).toBe("0123456789abcdef0123456789abcdef");
    expect(result.current.error).toContain("错误 ID");
  });

  it("advances exactly one queued request after a normal final response", () => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("查询订单"));
    act(() => result.current.sendMessage("再查库存"));
    act(() => result.current.sendMessage("最后查供应商"));
    act(() => mocks.onEvent?.({ type: "final_message", message_id: "final-1", content: "订单已查询", attachments: [] }));
    act(() => mocks.onEvent?.({ type: "done", thread_id: "thread-1", interrupted: false }));
    act(() => vi.advanceTimersByTime(60));

    expect(mocks.start).toHaveBeenCalledTimes(2);
    expect(result.current.pendingQueue.map((item) => item.text)).toEqual(["最后查供应商"]);
  });

  it("clears the thinking indicator when a direct final message arrives", () => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("请问 1 + 1 等于几"));
    act(() => mocks.onEvent?.({ type: "thinking", status: "start" }));
    expect(result.current.thinking).toBe(true);

    act(() => mocks.onEvent?.({ type: "final_message", message_id: "final-1", content: "1 + 1 = 2", attachments: [] }));
    expect(result.current.thinking).toBe(false);
  });

  it.each([
    ["normal completion", { type: "done", thread_id: "thread-1", interrupted: false }],
    ["interruption", { type: "interrupt", interrupt_type: "hitl_approval", data: { interrupt_type: "hitl_approval" } }],
    ["stream error", { type: "error", message: "服务暂不可用" }],
  ] as const)("clears the thinking indicator on %s", (_scenario, event) => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("查询订单"));
    act(() => mocks.onEvent?.({ type: "thinking", status: "start" }));
    act(() => mocks.onEvent?.(event));

    expect(result.current.thinking).toBe(false);
  });

  it("keeps an interrupted approval actionable when the user stops a resume stream", () => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("创建订单"));
    act(() => mocks.onEvent?.({ type: "interrupt", interrupt_type: "hitl_approval", data: { interrupt_type: "hitl_approval" } }));
    act(() => mocks.onEvent?.({ type: "done", thread_id: "thread-1", interrupted: true }));
    act(() => result.current.resumeWith({ decisions: [{ type: "approve" }] }));
    act(() => result.current.stop());

    expect(result.current.interrupted).toBe(true);
    expect(result.current.resumePending).toBe(false);
    expect(result.current.error).toContain("停止接收响应");
  });

  it("clears a rejected approval after its terminal response arrives", () => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("创建订单"));
    act(() => mocks.onEvent?.({
      type: "interrupt",
      interrupt_type: "hitl_approval",
      data: { interrupt_type: "hitl_approval", tool_name: "order_create" },
    }));
    act(() => mocks.onEvent?.({ type: "done", thread_id: "thread-1", interrupted: true }));

    act(() => result.current.resumeWith({ decisions: [{ type: "reject" }] }));
    act(() => mocks.onEvent?.({
      type: "final_message",
      message_id: "rejected-1",
      content: "审批已拒绝，未执行申请的操作。",
      attachments: [],
    }));
    act(() => mocks.onEvent?.({ type: "done", thread_id: "thread-1", interrupted: false }));

    expect(result.current.interrupted).toBe(false);
    expect(result.current.interruptData).toBeNull();
    expect(result.current.messages.at(-1)?.content).toContain("未执行");
  });

  it.each(["new chat", "history switch"] as const)("clears queued work and execution details on %s", (action) => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("查询旧会话"));
    act(() => mocks.onEvent?.({ type: "todo_update", todos: [{ id: "old-step", content: "旧任务步骤", status: "in_progress" }] }));
    act(() => mocks.onEvent?.({ type: "phase", phase: "executing", label: "旧任务执行中" }));
    act(() => result.current.sendMessage("旧会话排队消息"));

    act(() => {
      if (action === "new chat") result.current.newChat();
      else result.current.loadThread("history-thread", []);
    });

    expect(result.current.pendingQueue).toEqual([]);
    expect(result.current.todoItems).toEqual([]);
    expect(result.current.todoVisible).toBe(false);
    expect(result.current.phase).toBe("idle");
    expect(result.current.phaseLabel).toBe("");
  });

  it("queues a new user request while automatic queue dispatch is pending", () => {
    const { result } = renderHook(() => useChat());
    act(() => result.current.sendMessage("查询订单"));
    act(() => result.current.sendMessage("自动排队请求"));
    act(() => mocks.onEvent?.({ type: "final_message", message_id: "final-1", content: "订单已查询", attachments: [] }));
    act(() => mocks.onEvent?.({ type: "done", thread_id: "thread-1", interrupted: false }));
    act(() => result.current.sendMessage("完成后用户新发的请求"));

    expect(mocks.start).toHaveBeenCalledTimes(1);
    expect(result.current.pendingQueue.map((item) => item.text)).toEqual(["自动排队请求", "完成后用户新发的请求"]);

    act(() => vi.advanceTimersByTime(60));
    expect(mocks.start).toHaveBeenCalledTimes(2);
    expect(result.current.pendingQueue.map((item) => item.text)).toEqual(["完成后用户新发的请求"]);
  });
});
