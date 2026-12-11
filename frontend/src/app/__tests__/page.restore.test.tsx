/** 页面会话恢复测试：验证刷新后消息和中断状态恢复。 */

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import Home from "../page";

const mocks = vi.hoisted(() => ({ getMessages: vi.fn(), getChatState: vi.fn(), loadThread: vi.fn(), newChat: vi.fn() }));
vi.mock("@/lib/api", () => ({ getMessages: mocks.getMessages, getChatState: mocks.getChatState }));
vi.mock("@/hooks/useChat", () => ({ useChat: () => ({ threadId: "fresh", messages: [], streaming: false, loadThread: mocks.loadThread, newChat: mocks.newChat }) }));
vi.mock("@/hooks/useHistory", () => ({ useHistory: () => ({ conversations: [], refresh: vi.fn(), remove: vi.fn() }) }));
vi.mock("@/components/sidebar/Sidebar", () => ({ default: ({ onNewChat, onSelectThread }: { onNewChat: () => void; onSelectThread: (id: string) => void }) => <><button onClick={onNewChat}>新建</button><button onClick={() => onSelectThread("other")}>切换</button></> }));
vi.mock("@/components/chat/ChatArea", () => ({ default: () => <div>对话</div> }));

beforeEach(() => { localStorage.clear(); vi.clearAllMocks(); });

it("restores the active thread and pending approval after reload", async () => {
  localStorage.setItem("harness.activeThreadId", "pending");
  mocks.getMessages.mockResolvedValue([{ role: "user", content: "创建订单" }]);
  mocks.getChatState.mockResolvedValue({ interrupted: true, interrupt_data: { interrupt_type: "hitl_approval", order_data: { orderNumber: "PO-1" } } });
  render(<Home />);
  await waitFor(() => expect(mocks.loadThread).toHaveBeenCalledWith("pending", expect.any(Array), expect.objectContaining({ interrupted: true })));
});

it("does not let a delayed restore overwrite a newly selected conversation", async () => {
  localStorage.setItem("harness.activeThreadId", "pending");
  let finish!: (value: unknown) => void;
  mocks.getMessages.mockImplementation((id: string) => id === "pending" ? new Promise((resolve) => { finish = resolve; }) : Promise.resolve([]));
  mocks.getChatState.mockResolvedValue({ interrupted: false });
  render(<Home />);
  fireEvent.click(screen.getByText("切换"));
  await waitFor(() => expect(mocks.loadThread).toHaveBeenCalledWith("other", [], expect.anything()));
  finish([]);
  await waitFor(() => expect(mocks.getMessages).toHaveBeenCalledTimes(2));
  expect(mocks.loadThread).toHaveBeenCalledTimes(1);
});
