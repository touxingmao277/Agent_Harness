"use client";

/** 可展开的工作详情区域，展示阶段、待办、工具和审查信息。 */
import { CheckCircle2, FileText, ListChecks, Wrench, X } from "lucide-react";
import { Attachment, ReviewInfo, TodoItem, ToolCallInfo } from "@/lib/types";
import AttachmentGallery from "./AttachmentGallery";
import HarnessPhaseBar from "./HarnessPhaseBar";
import TodoListPanel from "./TodoListPanel";
import ToolCallDisplay from "./ToolCallDisplay";

export type WorkDetailsTab = "steps" | "tools" | "attachments" | "review";

interface Props {
  open: boolean;
  activeTab: WorkDetailsTab;
  phase: string;
  phaseLabel: string;
  streaming: boolean;
  todoItems: TodoItem[];
  toolCalls: ToolCallInfo[];
  attachments: Attachment[];
  review?: ReviewInfo;
  onTabChange: (tab: WorkDetailsTab) => void;
  onClose: () => void;
}

const TABS: { id: WorkDetailsTab; label: string; icon: typeof ListChecks }[] = [
  { id: "steps", label: "步骤", icon: ListChecks },
  { id: "tools", label: "工具", icon: Wrench },
  { id: "attachments", label: "附件", icon: FileText },
  { id: "review", label: "审核", icon: CheckCircle2 },
];

export default function WorkDetailsPanel({
  open,
  activeTab,
  phase,
  phaseLabel,
  streaming,
  todoItems,
  toolCalls,
  attachments,
  review,
  onTabChange,
  onClose,
}: Props) {
  if (!open) return null;

  return (
    <aside aria-label="工作详情" className="flex h-full min-h-0 w-full flex-col border-l border-[var(--hairline)] bg-[var(--surface)] md:w-[340px] md:shrink-0">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-[var(--hairline)] px-4">
        <h2 className="min-w-0 flex-1 text-sm font-semibold text-[var(--ink)]">工作详情</h2>
        <button type="button" aria-label="关闭工作详情" title="关闭工作详情" onClick={onClose} className="icon-button">
          <X size={18} aria-hidden="true" />
        </button>
      </header>
      <div role="tablist" aria-label="工作详情类别" className="grid shrink-0 grid-cols-4 border-b border-[var(--hairline)]">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            id={`work-details-tab-${id}`}
            type="button"
            role="tab"
            aria-selected={activeTab === id}
            aria-controls="work-details-content"
            onClick={() => onTabChange(id)}
            className={`flex min-h-11 items-center justify-center gap-1 border-b-2 px-1 text-xs ${activeTab === id ? "border-[var(--primary)] font-medium text-[var(--primary)]" : "border-transparent text-[var(--muted)] hover:text-[var(--ink)]"}`}
          >
            <Icon size={14} aria-hidden="true" />
            {label}
          </button>
        ))}
      </div>
      <div id="work-details-content" role="tabpanel" aria-labelledby={`work-details-tab-${activeTab}`} className="min-h-0 flex-1 overflow-y-auto p-4">
        {activeTab === "steps" && (
          <div className="space-y-4">
            <HarnessPhaseBar phase={phase} phaseLabel={phaseLabel} visible={streaming || phase !== "idle"} streaming={streaming} />
            {todoItems.length ? <TodoListPanel items={todoItems} visible /> : <EmptyState>收到执行步骤后会显示在这里</EmptyState>}
          </div>
        )}
        {activeTab === "tools" && (toolCalls.length ? <ToolCallDisplay toolCalls={toolCalls} /> : <EmptyState>本轮尚无工具记录</EmptyState>)}
        {activeTab === "attachments" && (attachments.length ? <AttachmentGallery attachments={attachments} /> : <EmptyState>本轮尚无附件</EmptyState>)}
        {activeTab === "review" && (review ? (
          <div role="status" className="rounded-md border border-[var(--hairline)] p-3 text-sm">
            <p className="font-medium text-[var(--ink)]">{review.status === "passed" ? "审核通过" : review.status === "warning" ? "审核提醒" : "审核未通过"}</p>
            {review.summary && <p className="mt-2 whitespace-pre-wrap break-words text-[var(--body)]">{review.summary}</p>}
          </div>
        ) : <EmptyState>本轮尚无审核结果</EmptyState>)}
      </div>
    </aside>
  );
}

function EmptyState({ children }: { children: React.ReactNode }) {
  return <p className="py-8 text-center text-xs text-[var(--muted)]">{children}</p>;
}
