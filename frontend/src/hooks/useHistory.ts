"use client";

/**
 * 管理侧栏会话历史、搜索和删除状态。
 * 删除成功后更新本地列表；失败时按会话保留错误，便于界面显示和重试。
 */
import { useState, useCallback, useEffect } from "react";
import { Conversation } from "@/lib/types";
import { getConversations, deleteConversation } from "@/lib/api";

export function useHistory() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [deletingIds, setDeletingIds] = useState<string[]>([]);
  const [deleteErrors, setDeleteErrors] = useState<Record<string, string>>({});
  const [searchQuery, setSearchQuery] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getConversations();
      setConversations(data);
      setLoadError(null);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "历史记录加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    // 窗口获得焦点时自动刷新（解决后端重启后历史不显示问题）
    const onFocus = () => refresh();
    window.addEventListener("focus", onFocus);
    // 首次加载失败时 3s 后重试
    const retry = setTimeout(() => refresh(), 3000);
    return () => {
      window.removeEventListener("focus", onFocus);
      clearTimeout(retry);
    };
  }, [refresh]);

  const remove = useCallback(
    async (threadId: string): Promise<boolean> => {
      setDeletingIds((prev) => prev.includes(threadId) ? prev : [...prev, threadId]);
      setDeleteErrors((prev) => {
        const next = { ...prev };
        delete next[threadId];
        return next;
      });
      try {
        await deleteConversation(threadId);
        setConversations((prev) =>
          prev.filter((c) => c.thread_id !== threadId)
        );
        return true;
      } catch (error) {
        setDeleteErrors((prev) => ({
          ...prev,
          [threadId]: error instanceof Error ? error.message : "会话删除失败",
        }));
        return false;
      } finally {
        setDeletingIds((prev) => prev.filter((id) => id !== threadId));
      }
    },
    []
  );

  const filtered = searchQuery.trim()
    ? conversations.filter((c) =>
        c.title.toLowerCase().includes(searchQuery.toLowerCase())
      )
    : conversations;

  return {
    conversations: filtered,
    loading,
    loadError,
    deletingIds,
    deleteErrors,
    searchQuery,
    setSearchQuery,
    refresh,
    remove,
  };
}
