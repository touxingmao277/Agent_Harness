"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Sidebar from "@/components/sidebar/Sidebar";
import ChatArea from "@/components/chat/ChatArea";
import { useChat } from "@/hooks/useChat";
import { useHistory } from "@/hooks/useHistory";
import { getMessages } from "@/lib/api";
import { ChatMessage, SkillOperationPayload, WebEvidencePayload, toSkillOperation, toWebEvidence } from "@/lib/types";
import { WorkDetailsTab } from "@/components/chat/WorkDetailsPanel";

export default function Home() {
  const chat = useChat();
  const history = useHistory();
  const wasStreaming = useRef(false);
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
      try {
        setThreadLoadError(null);
        const data = await getMessages(threadId);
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
        chat.loadThread(threadId, msgs);
      } catch (error) {
        setThreadLoadError(error instanceof Error ? error.message : "会话消息加载失败");
      }
    },
    [chat]
  );

  const handleDeleteThread = useCallback(
    async (threadId: string) => {
      const removed = await history.remove(threadId);
      if (removed && threadId === chat.threadId) chat.newChat();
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
        onSend={chat.sendMessage}
        onRemoveQueued={chat.removeQueuedMessage}
        onClearQueue={chat.clearQueue}
        onStop={chat.stop}
        onSupplement={handleSupplement}
        onApprove={handleApprove}
        onReject={handleReject}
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
