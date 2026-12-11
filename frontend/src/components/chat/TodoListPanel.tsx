"use client";

/** 展示 Agent 规划产生的待办步骤及其完成状态。 */
import { TodoItem } from "@/lib/types";
import { CheckCircle2, Circle, Loader2, XCircle, ListTodo } from "lucide-react";

interface Props {
  items: TodoItem[];
  visible: boolean;
}

const STATUS_CONFIG = {
  pending: { icon: Circle, color: "text-gray-300", label: "待处理" },
  in_progress: { icon: Loader2, color: "text-blue-500", label: "执行中", spin: true },
  complete: { icon: CheckCircle2, color: "text-green-500", label: "已完成" },
  cancelled: { icon: XCircle, color: "text-red-400", label: "已取消" },
} as const;

export default function TodoListPanel({ items, visible }: Props) {
  if (!visible || items.length === 0) return null;

  const completedCount = items.filter((i) => i.status === "complete").length;

  return (
    <section aria-label="执行步骤" className="overflow-hidden rounded-md border border-[var(--hairline)] bg-[var(--surface)]">
      <div className="flex items-center gap-2 border-b border-[var(--hairline)] px-3 py-2.5">
        <ListTodo size={15} className="text-[var(--primary)]" aria-hidden="true" />
        <span className="flex-1 text-xs font-medium text-[var(--ink)]">执行步骤</span>
        <span className="text-[11px] text-[var(--muted)]">{completedCount}/{items.length} 完成</span>
      </div>
      <div className="max-h-80 space-y-1 overflow-y-auto px-3 py-2">
        {items.map((item) => {
          const config = STATUS_CONFIG[item.status] || STATUS_CONFIG.pending;
          const Icon = config.icon;
          return (
            <div key={item.id} className="flex items-center gap-2.5 py-0.5">
              <Icon
                size={14}
                className={`${config.color} shrink-0 ${
                  "spin" in config && config.spin ? "animate-spin" : ""
                }`}
              />
              <span className={`min-w-0 break-words text-xs leading-relaxed ${
                  item.status === "complete"
                    ? "text-[var(--muted)] line-through"
                    : item.status === "in_progress"
                    ? "font-medium text-[var(--ink)]"
                    : "text-[var(--body)]"
                }`}
              >
                {item.content}
              </span>
            </div>
          );
        })}
      </div>
    </section>
  );
}
