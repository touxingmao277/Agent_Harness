"use client";

/** 会话历史列表，展示加载、空状态和删除错误。 */
import { Conversation } from "@/lib/types";
import HistoryItem from "./HistoryItem";

interface Props {
  conversations: Conversation[];
  activeThreadId: string;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  loading?: boolean;
  loadError?: string | null;
  deletingIds?: string[];
  deleteErrors?: Record<string, string>;
  onRetry?: () => void;
  searchQuery?: string;
}

export default function HistoryList({
  conversations,
  activeThreadId,
  onSelect,
  onDelete,
  loading = false,
  loadError = null,
  deletingIds = [],
  deleteErrors = {},
  onRetry,
  searchQuery = "",
}: Props) {
  if (loading && conversations.length === 0) {
    return <div role="status" className="flex flex-1 items-center justify-center px-4 text-sm text-[var(--muted)]">正在加载会话…</div>;
  }

  if (loadError && conversations.length === 0) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 text-center">
        <p role="alert" className="text-sm text-[var(--error)]">{loadError}</p>
        <button type="button" onClick={onRetry} className="rounded-md border border-[var(--hairline)] px-3 py-2 text-xs text-[var(--body)]">重试加载</button>
      </div>
    );
  }

  if (conversations.length === 0) {
    return (
      <div className="flex flex-1 items-center justify-center px-4">
        <div className="text-center">
          <p className="text-sm text-gray-400">{searchQuery ? "没有匹配的对话" : "暂无对话记录"}</p>
          {loadError && <p role="alert" className="mt-2 text-xs text-[var(--error)]">刷新失败：{loadError}</p>}
          {loadError && <button type="button" onClick={onRetry} className="mt-2 text-xs text-[var(--info)] underline">重试</button>}
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto py-1">
      {conversations.map((conv) => (
        <HistoryItem
          key={conv.thread_id}
          conversation={conv}
          active={conv.thread_id === activeThreadId}
          onSelect={onSelect}
          onDelete={onDelete}
          deleting={deletingIds.includes(conv.thread_id)}
          deleteError={deleteErrors[conv.thread_id]}
        />
      ))}
    </div>
  );
}
