"use client";

/**
 * 对话工作台页面入口，连接侧栏历史、聊天状态和会话恢复流程。
 * 页面负责选择线程与布局状态，具体交互交由独立 Hook 和组件处理。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import Sidebar from "@/components/sidebar/Sidebar";
import ChatArea from "@/components/chat/ChatArea";
import { useChat } from "@/hooks/useChat";
import { useHistory } from "@/hooks/useHistory";
import { getChatState, getMessages } from "@/lib/api";
import { ChatMessage, SkillOperationPayload, WebEvidencePayload, toSkillOperation, toWebEvidence } from "@/lib/types";
import { WorkDetailsTab } from "@/components/chat/WorkDetailsPanel";

const ACTIVE_THREAD_KEY = "harness.activeThreadId";

export default function Home() {
  const chat = useChat();
  const history = useHistory();
  const wasStreaming = useRef(false);
  const selectionVersion = useRef(0);
  const restoreStarted = useRef(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [detailsTab, setDetailsTab] = useState<WorkDetailsTab>("steps");
  const [threadLoadError, setThreadLoadError] = useState<string | null>(null);

  // 聊天结束后自动刷新历史列表
  useEffect(() => {
    if (wasStreaming.current && !chat.streaming) {
      // 延迟 500ms 等待后端保存完成
      const timer = setTimeout(() => history.refresh(), 500);
      return () => clearTimeout(timer);
    }
    wasStreaming.current = chat.streaming;
  }, [chat.streaming, history]);

  const handleSelectThread = useCallback(
    async (threadId: string) => {
      const version = ++selectionVersion.current;
      try {
        setThreadLoadError(null);
        const [data, state] = await Promise.all([getMessages(threadId), getChatState(threadId)]);
        if (version !== selectionVersion.current) return;
        if (state.interrupted && !state.interrupt_data) throw new Error("审批状态无法恢复，请稍后重试。 ");
        const msgs: ChatMessage[] = (data.messages || data || []).map(
          (m: Record<string, unknown>, idx: number) => ({
            id: (m.id as string) || `msg-${idx}`,
            role: (m.role as "user" | "assistant") || "assistant",
            content: (m.content as string) || "",
            source: m.source as string | undefined,
            toolCalls: (m.toolCalls ?? m.tool_calls) as ChatMessage["toolCalls"],
            attachments: Array.isArray(m.attachments) ? m.attachments as ChatMessage["attachments"] : [],
            review: (m.review ?? undefined) as ChatMessage["review"],
            webEvidence: Array.isArray(m.webEvidence ?? m.web_evidence)
              ? ((m.webEvidence ?? m.web_evidence) as WebEvidencePayload[]).map(toWebEvidence)
              : [],
            skillOperations: Array.isArray(m.skillOperations ?? m.skill_operations)
              ? ((m.skillOperations ?? m.skill_operations) as SkillOperationPayload[]).map(toSkillOperation)
              : [],
            status: m.status === "failed" ? "failed" : undefined,
            errorId: (m.errorId ?? m.error_id) as string | undefined,
            errorCode: (m.errorCode ?? m.error_code) as string | undefined,
            timestamp: typeof m.timestamp === "number"
              ? m.timestamp
              : typeof m.timestamp === "string" && !Number.isNaN(Date.parse(m.timestamp))
                ? Date.parse(m.timestamp)
                : Date.now(),
          })
        );
        chat.loadThread(threadId, msgs, state);
        localStorage.setItem(ACTIVE_THREAD_KEY, threadId);
      } catch (error) {
        if (version === selectionVersion.current) setThreadLoadError(error instanceof Error ? error.message : "会话消息加载失败");
      }
    },
    [chat]
  );

  useEffect(() => {
    if (restoreStarted.current) return;
    restoreStarted.current = true;
    const savedThread = localStorage.getItem(ACTIVE_THREAD_KEY);
    if (savedThread) void handleSelectThread(savedThread);
  }, [handleSelectThread]);

  const handleDeleteThread = useCallback(
    async (threadId: string) => {
      const removed = await history.remove(threadId);
      if (removed && threadId === chat.threadId) {
        selectionVersion.current++;
        localStorage.removeItem(ACTIVE_THREAD_KEY);
        chat.newChat();
      }
    },
    [history, chat]
  );

  const handleSupplement = useCallback(
    (text: string) => {
      chat.resumeWith({ supplement: text });
    },
    [chat]
  );

  const handleApprove = useCallback(() => {
    chat.resumeWith({ decisions: [{ type: "approve" }] });
  }, [chat]);

  const handleReject = useCallback(() => {
    chat.resumeWith({ decisions: [{ type: "reject" }] });
  }, [chat]);

  const handleCancel = useCallback(() => {
    chat.resumeWith({ decisions: [{ type: "reject" }], cancel_task: true });
  }, [chat]);

  return (
    <div className="relative flex h-dvh min-h-0 overflow-hidden">
      {mobileSidebarOpen && (
        <button
          type="button"
          aria-label="关闭历史侧栏"
          onClick={() => setMobileSidebarOpen(false)}
          className="fixed inset-0 z-20 bg-black/30 md:hidden"
        />
      )}
      <div className={`fixed inset-y-0 left-0 z-30 transition-transform md:relative md:translate-x-0 ${mobileSidebarOpen ? "translate-x-0" : "-translate-x-full"}`}>
        <Sidebar
          conversations={history.conversations}
          activeThreadId={chat.threadId}
          searchQuery={history.searchQuery}
          onSearchChange={history.setSearchQuery}
          onNewChat={() => {
            selectionVersion.current++;
            localStorage.removeItem(ACTIVE_THREAD_KEY);
            setThreadLoadError(null);
            chat.newChat();
            setMobileSidebarOpen(false);
          }}
          onSelectThread={(threadId) => {
            void handleSelectThread(threadId);
            setMobileSidebarOpen(false);
          }}
          onDeleteThread={handleDeleteThread}
          loading={history.loading}
          loadError={history.loadError}
          deletingIds={history.deletingIds}
          deleteErrors={history.deleteErrors}
          onRetry={() => void history.refresh()}
        />
      </div>
      <ChatArea
        messages={chat.messages}
        streaming={chat.streaming}
        thinking={chat.thinking}
        interrupted={chat.interrupted}
        interruptData={chat.interruptData}
        todoItems={chat.todoItems}
        todoVisible={chat.todoVisible}
        pendingQueue={chat.pendingQueue}
        phase={chat.phase}
        phaseLabel={chat.phaseLabel}
        onSend={(text) => {
          selectionVersion.current++;
          localStorage.setItem(ACTIVE_THREAD_KEY, chat.threadId);
          chat.sendMessage(text);
        }}
        onRemoveQueued={chat.removeQueuedMessage}
        onClearQueue={chat.clearQueue}
        onStop={chat.stop}
        onSupplement={handleSupplement}
        onApprove={handleApprove}
        onReject={handleReject}
        onCancel={handleCancel}
        onOpenSidebar={() => setMobileSidebarOpen(true)}
        onToggleDetails={() => setDetailsOpen((open) => !open)}
        detailsOpen={detailsOpen}
        detailsTab={detailsTab}
        onDetailsTabChange={setDetailsTab}
        attachments={chat.messages.flatMap((message) => message.role === "assistant" ? message.attachments ?? [] : [])}
        error={chat.error}
        resumePending={chat.resumePending}
        threadLoadError={threadLoadError}
      />
    </div>
  );
}
