/** 历史 Hook 测试：验证加载、刷新和删除状态。 */

import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { deleteConversation, getConversations } from "@/lib/api";
import { useHistory } from "../useHistory";

vi.mock("@/lib/api", () => ({
  deleteConversation: vi.fn(),
  getConversations: vi.fn(),
}));

const rows = [
  { thread_id: "t-1", title: "订单查询", created_at: "", updated_at: "" },
];

describe("useHistory", () => {
  beforeEach(() => {
    vi.mocked(getConversations).mockResolvedValue(rows);
    vi.mocked(deleteConversation).mockResolvedValue(undefined);
  });

  it("retains the last successful list and exposes refresh errors", async () => {
    const { result } = renderHook(() => useHistory());
    await waitFor(() => expect(result.current.conversations).toEqual(rows));
    vi.mocked(getConversations).mockRejectedValueOnce(new Error("History failed: 503"));

    await act(async () => result.current.refresh());

    expect(result.current.conversations).toEqual(rows);
    expect(result.current.loadError).toContain("503");
  });

  it("keeps a conversation and returns false when deletion fails", async () => {
    const { result } = renderHook(() => useHistory());
    await waitFor(() => expect(result.current.conversations).toEqual(rows));
    vi.mocked(deleteConversation).mockRejectedValueOnce(new Error("Delete failed: 500"));

    let removed = true;
    await act(async () => { removed = await result.current.remove("t-1"); });

    expect(removed).toBe(false);
    expect(result.current.conversations).toEqual(rows);
    expect(result.current.deleteErrors["t-1"]).toContain("500");
    expect(result.current.deletingIds).toEqual([]);
  });

  it("removes the conversation only after deletion succeeds", async () => {
    const { result } = renderHook(() => useHistory());
    await waitFor(() => expect(result.current.conversations).toEqual(rows));

    let removed = false;
    await act(async () => { removed = await result.current.remove("t-1"); });

    expect(removed).toBe(true);
    expect(result.current.conversations).toEqual([]);
  });
});
