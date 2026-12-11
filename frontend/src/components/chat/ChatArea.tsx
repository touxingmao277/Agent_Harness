"use client";

/** 对话主区域：组合消息列表、输入框、处理中断和工作详情面板。 */
import { useState } from "react";
import { Menu } from "lucide-react";
import { Attachment, ChatMessage, InterruptData, TodoItem, PendingMessage } from "@/lib/types";
import MessageList from "./MessageList";
import WelcomeScreen from "./WelcomeScreen";
import InputBar from "./InputBar";
import ThinkingIndicator from "./ThinkingIndicator";
import InterruptBanner from "@/components/interrupt/InterruptBanner";
import WorkDetailsPanel, { WorkDetailsTab } from "./WorkDetailsPanel";

interface Props {
  messages: ChatMessage[];
  streaming: boolean;
  thinking: boolean;
  interrupted: boolean;
  interruptData: InterruptData | null;
  todoItems: TodoItem[];
  todoVisible: boolean;
  pendingQueue: PendingMessage[];
  onRemoveQueued: (id: string) => void;
  onClearQueue: () => void;
  onStop: () => void;
  phase: string;
  phaseLabel: string;
  onSend: (msg: string) => void;
  onSupplement: (text: string) => void;
  onApprove: () => void;
  onReject: () => void;
  onCancel: () => void;
  onOpenSidebar: () => void;
  onToggleDetails: () => void;
  detailsOpen: boolean;
  detailsTab: WorkDetailsTab;
  onDetailsTabChange: (tab: WorkDetailsTab) => void;
  attachments: Attachment[];
  error: string | null;
  resumePending: boolean;
  threadLoadError: string | null;
}

export default function ChatArea({
  messages,
  streaming,
  thinking,
  interrupted,
  interruptData,
  todoItems,
  todoVisible,
  pendingQueue,
  onRemoveQueued,
  onClearQueue,
  onStop,
  phase,
  phaseLabel,
  onSend,
  onSupplement,
  onApprove,
  onReject,
  onCancel,
  onOpenSidebar,
  onToggleDetails,
  detailsOpen,
  detailsTab,
  onDetailsTabChange,
  attachments,
  error,
  resumePending,
  threadLoadError,
}: Props) {
  const hasMessages = messages.length > 0;
  const currentAssistant = [...messages].reverse().find((message) => message.role === "assistant");

  return (
    <>
      <main className="flex min-h-0 min-w-0 flex-1 flex-col bg-[var(--canvas)]">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-[var(--hairline)] bg-[var(--surface)] px-4 md:px-6">
          <button type="button" onClick={onOpenSidebar} aria-label="打开历史侧栏" title="打开历史侧栏" className="icon-button md:hidden">
            <Menu size={18} aria-hidden="true" />
          </button>
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-sm font-semibold text-[var(--ink)]">智能采购助手</h1>
            {hasMessages && <p className="truncate text-xs text-[var(--muted)]">{streaming ? "正在处理请求" : interrupted ? "需要你处理" : phase === "done" ? "本轮已结束" : "会话工作区"}</p>}
          </div>
          <button type="button" onClick={onToggleDetails} aria-expanded={detailsOpen} aria-label={detailsOpen ? "关闭工作详情" : "打开工作详情"} className="rounded-md border border-[var(--hairline)] px-3 py-2 text-xs text-[var(--body)] hover:bg-[var(--surface-muted)]">
            工作详情
          </button>
        </header>
        {(error || threadLoadError) && <div role="alert" className="mx-4 mt-3 rounded-md border border-[var(--error)]/30 bg-red-50 px-3 py-2 text-sm text-[var(--error)] md:mx-6">{error || threadLoadError}</div>}
        <div className="flex min-h-0 min-w-0 flex-1">
          <section className="flex min-h-0 min-w-0 flex-1 flex-col">
            {hasMessages ? <MessageList messages={messages} streaming={streaming} showToolCalls={false} /> : <WelcomeScreen onPromptClick={onSend} />}
            {thinking && <ThinkingIndicator visible={thinking} />}
            {interrupted && interruptData && <InterruptBanner data={interruptData} onSupplement={onSupplement} onApprove={onApprove} onReject={onReject} onCancel={onCancel} resumePending={resumePending} resumeError={resumePending ? null : error} />}
            <InputBar onSend={onSend} disabled={streaming} queued={pendingQueue.length} queue={pendingQueue} onRemoveQueued={onRemoveQueued} onClearQueue={onClearQueue} onStop={onStop} canStop={streaming} />
          </section>
          <div className={detailsOpen ? "fixed inset-0 z-40 bg-black/30 md:hidden" : "hidden"} onClick={onToggleDetails} aria-hidden="true" />
          <div className={detailsOpen ? "fixed inset-y-0 right-0 z-50 w-[min(92vw,360px)] md:static md:z-auto md:w-auto" : "hidden"}>
            <WorkDetailsPanel
              open={detailsOpen}
              activeTab={detailsTab}
              phase={phase}
              phaseLabel={phaseLabel}
              streaming={streaming}
              todoItems={todoVisible ? todoItems : []}
              toolCalls={currentAssistant?.toolCalls ?? []}
              attachments={attachments}
              review={currentAssistant?.review}
              onTabChange={onDetailsTabChange}
              onClose={onToggleDetails}
            />
          </div>
        </div>
      </main>
    </>
  );
}
