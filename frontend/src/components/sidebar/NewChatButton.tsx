"use client";

/** 创建新会话的按钮。 */
import { Plus } from "lucide-react";

interface Props {
  onClick: () => void;
}

export default function NewChatButton({ onClick }: Props) {
  return (
    <div className="px-4 mb-3">
      <button
        onClick={onClick}
        className="flex min-h-11 w-full items-center justify-center gap-2 rounded-md bg-[var(--primary)] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[var(--primary-hover)]"
      >
        <Plus size={16} />
        新建对话
      </button>
    </div>
  );
}
