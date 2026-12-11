"use client";

/** 侧栏单条会话项，提供打开和删除操作。 */
import { MessageSquare, Trash2 } from "lucide-react";
import { Conversation } from "@/lib/types";

interface Props {
  conversation: Conversation;
  active: boolean;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  deleting?: boolean;
  deleteError?: string;
}

export default function HistoryItem({
  conversation,
  active,
  onSelect,
  onDelete,
  deleting = false,
  deleteError,
}: Props) {
  return (
    <div
      className={`group flex items-center gap-2 px-3 py-2.5 mx-2 rounded-lg cursor-pointer transition-colors ${
        active
          ? "bg-blue-50 text-blue-700"
          : "text-gray-700 hover:bg-gray-100"
      }`}
      onClick={() => onSelect(conversation.thread_id)}
    >
      <MessageSquare size={14} className="shrink-0 opacity-60" />
      <span className="flex-1 text-sm truncate">{conversation.title}</span>
      <button
        onClick={(e) => {
          e.stopPropagation();
          onDelete(conversation.thread_id);
        }}
        disabled={deleting}
        aria-label={`删除会话 ${conversation.title}`}
        title={deleting ? "正在删除" : "删除会话"}
        className="min-h-9 min-w-9 rounded p-1 text-gray-500 opacity-0 transition-all hover:text-red-500 group-hover:opacity-100 disabled:opacity-60"
      >
        <Trash2 size={13} />
      </button>
      {deleteError && <p role="alert" className="absolute mt-12 max-w-56 text-[10px] text-[var(--error)]">{deleteError}</p>}
    </div>
  );
}
