"use client";

/** 工作台侧栏，组合品牌、新会话、搜索和历史列表。 */
import { Conversation } from "@/lib/types";
import Logo from "./Logo";
import NewChatButton from "./NewChatButton";
import SearchBox from "./SearchBox";
import HistoryList from "./HistoryList";

interface Props {
  conversations: Conversation[];
  activeThreadId: string;
  searchQuery: string;
  onSearchChange: (v: string) => void;
  onNewChat: () => void;
  onSelectThread: (id: string) => void;
  onDeleteThread: (id: string) => void;
  loading?: boolean;
  loadError?: string | null;
  deletingIds?: string[];
  deleteErrors?: Record<string, string>;
  onRetry?: () => void;
}

export default function Sidebar({
  conversations,
  activeThreadId,
  searchQuery,
  onSearchChange,
  onNewChat,
  onSelectThread,
  onDeleteThread,
  loading,
  loadError,
  deletingIds,
  deleteErrors,
  onRetry,
}: Props) {
  return (
    <aside className="flex h-dvh w-[280px] shrink-0 flex-col border-r border-gray-200 bg-[#F9FAFB]">
      <Logo />
      <NewChatButton onClick={onNewChat} />
      <SearchBox value={searchQuery} onChange={onSearchChange} />
      <HistoryList
        conversations={conversations}
        activeThreadId={activeThreadId}
        onSelect={onSelectThread}
        onDelete={onDeleteThread}
        loading={loading}
        loadError={loadError}
        deletingIds={deletingIds}
        deleteErrors={deleteErrors}
        onRetry={onRetry}
        searchQuery={searchQuery}
      />
      <div className="px-4 py-3 border-t border-gray-200">
        <span className="text-[11px] text-gray-400">DeepAgent v1.0.0</span>
      </div>
    </aside>
  );
}
