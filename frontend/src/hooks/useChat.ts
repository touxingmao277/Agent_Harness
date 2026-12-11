"use client";

/**
 * 管理工作台的对话状态、消息发送队列和审批恢复。
 * SSE 事件在此处转换为界面状态，线程恢复由页面在选择会话时触发。
 */

import { useState, useCallback, useRef } from "react";
import { v4 as uuidv4 } from "uuid";
import {
  Attachment,
  ChatMessage,
  ToolCallInfo,
  SSEEvent,
  InterruptData,
  TodoItem,
  ReviewInfo,
  PendingMessage,
  SkillOperation,
  WebEvidence,
  toSkillOperation,
  toWebEvidence,
} from "@/lib/types";
import { streamChat, resumeChat } from "@/lib/api";
import { useSSE } from "./useSSE";

const USER_ID = "user-001";
const USERNAME = "采购管理员";

export type HarnessPhase = "idle" | "thinking" | "planning" | "executing" | "reviewing" | "done";

export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [interrupted, setInterrupted] = useState(false);
  const [resumePending, setResumePending] = useState(false);
  const [interruptData, setInterruptData] = useState<InterruptData | null>(null);
  const [threadId, setThreadId] = useState<string>(uuidv4());
  const [error, setError] = useState<string | null>(null);
  const [todoItems, setTodoItems] = useState<TodoItem[]>([]);
  const [todoVisible, setTodoVisible] = useState(false);
  const [phase, setPhase] = useState<HarnessPhase>("idle");
  const [phaseLabel, setPhaseLabel] = useState("");
  const [pendingQueue, setPendingQueue] = useState<PendingMessage[]>([]);

  const assistantMsgRef = useRef<string>("");
  const toolCallsRef = useRef<ToolCallInfo[]>([]);
  const currentToolIdRef = useRef<string>("");
  const attachmentsRef = useRef<Attachment[]>([]);
  const reviewRef = useRef<ReviewInfo | undefined>(undefined);
  const webEvidenceRef = useRef<WebEvidence[]>([]);
  const skillOperationsRef = useRef<SkillOperation[]>([]);
  const finalMessageReceivedRef = useRef(false);
  const streamErrorReceivedRef = useRef(false);
  const resumePendingRef = useRef(false);
  const streamingRef = useRef(false);
  const queueDispatchPendingRef = useRef(false);
  const queueDispatchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingQueueRef = useRef<PendingMessage[]>([]);
  const doSendRef = useRef<(content: string) => void>(() => undefined);

  const resetAssistantState = useCallback(() => {
    assistantMsgRef.current = "";
    toolCallsRef.current = [];
    currentToolIdRef.current = "";
    attachmentsRef.current = [];
    reviewRef.current = undefined;
    webEvidenceRef.current = [];
    skillOperationsRef.current = [];
    finalMessageReceivedRef.current = false;
  }, []);

  const updateAssistantMessage = useCallback(() => {
    setMessages((prev) => {
      const lastMsg = prev[prev.length - 1];
      const updated: ChatMessage = {
        id: lastMsg?.role === "assistant" ? lastMsg.id : uuidv4(),
        role: "assistant",
        content: assistantMsgRef.current,
        toolCalls: [...toolCallsRef.current],
        attachments: [...attachmentsRef.current],
        review: reviewRef.current,
        webEvidence: [...webEvidenceRef.current],
        skillOperations: [...skillOperationsRef.current],
        timestamp: Date.now(),
      };
      if (lastMsg?.role === "assistant") {
        return [...prev.slice(0, -1), updated];
      }
      return [...prev, updated];
    });
  }, []);

  const handleEvent = useCallback(
    (event: SSEEvent) => {
      switch (event.type) {
        case "artifact":
          if (!attachmentsRef.current.some((item) => item.id === event.attachment.id)) {
            attachmentsRef.current = [...attachmentsRef.current, event.attachment];
            updateAssistantMessage();
          }
          break;

        case "web_evidence": {
          const evidence = toWebEvidence(event.evidence);
          const signature = JSON.stringify(evidence);
          if (!webEvidenceRef.current.some((item) => JSON.stringify(item) === signature)) {
            webEvidenceRef.current = [...webEvidenceRef.current, evidence];
            updateAssistantMessage();
          }
          break;
        }

        case "skill_operation": {
          const operation = toSkillOperation(event.operation);
          const existingIndex = skillOperationsRef.current.findIndex(
            (item) => item.operationId === operation.operationId,
          );
          skillOperationsRef.current = existingIndex === -1
            ? [...skillOperationsRef.current, operation]
            : skillOperationsRef.current.map((item, index) => index === existingIndex ? operation : item);
          updateAssistantMessage();
          break;
        }

        case "final_message":
          setThinking(false);
          finalMessageReceivedRef.current = true;
          assistantMsgRef.current = event.content;
          attachmentsRef.current = [...event.attachments, ...attachmentsRef.current.filter(
            (draft) => !event.attachments.some((item) => item.id === draft.id)
          )];
          reviewRef.current = event.review;
          if (event.web_evidence) webEvidenceRef.current = event.web_evidence.map(toWebEvidence);
          if (event.skill_operations) skillOperationsRef.current = event.skill_operations.map(toSkillOperation);
          setMessages((prev) => {
            const message: ChatMessage = {
              id: event.message_id,
              role: "assistant",
              content: event.content,
              toolCalls: [...toolCallsRef.current],
              attachments: [...attachmentsRef.current],
              review: event.review,
              webEvidence: [...webEvidenceRef.current],
              skillOperations: [...skillOperationsRef.current],
              timestamp: Date.now(),
            };
            return prev.at(-1)?.role === "assistant" ? [...prev.slice(0, -1), message] : [...prev, message];
          });
          break;

        case "token":
          assistantMsgRef.current += event.content;
          updateAssistantMessage();
          break;

        case "tool_start": {
          const tc: ToolCallInfo = {
            id: event.id,
            name: event.name,
            args: "",
            status: "running",
          };
          toolCallsRef.current = [...toolCallsRef.current, tc];
          currentToolIdRef.current = event.id;
          updateAssistantMessage();
          break;
        }

        case "tool_args": {
          toolCallsRef.current = toolCallsRef.current.map((tc) =>
            tc.id === currentToolIdRef.current
              ? { ...tc, args: tc.args + event.args }
              : tc
          );
          updateAssistantMessage();
          break;
        }

        case "tool_result": {
          toolCallsRef.current = toolCallsRef.current.map((tc) =>
            tc.name === event.name && tc.status === "running"
              ? { ...tc, result: event.content, status: "done" as const }
              : tc
          );
          updateAssistantMessage();
          break;
        }

        case "tool_end": {
          toolCallsRef.current = toolCallsRef.current.map((tc) =>
            tc.id === event.id ? { ...tc, status: "done" as const } : tc
          );
          updateAssistantMessage();
          break;
        }

        case "interrupt":
          setThinking(false);
          setInterrupted(true);
          setInterruptData(event.data);
          break;

        case "thinking":
          if (event.status === "start") {
            setThinking(true);
            setPhase("thinking");
            setPhaseLabel("💭 深度思考中");
          } else {
            // 延迟结束 thinking，保证动画至少显示 800ms
            setTimeout(() => setThinking(false), 800);
          }
          break;

        case "phase":
          setPhase(event.phase as HarnessPhase);
          setPhaseLabel(event.label);
          break;

        case "todo_update": {
          // 新格式：后端直接发送 todos 数组
          if (event.todos && Array.isArray(event.todos)) {
            const items: TodoItem[] = event.todos.map((t) => ({
              id: t.id || `todo-${Math.random().toString(36).slice(2)}`,
              content: t.content || "",
              status: (t.status as TodoItem["status"]) || "pending",
            }));
            setTodoItems(items);
            setTodoVisible(true);
          } else if (event.status_change === "executing") {
            // 执行阶段：将所有 pending 改为 in_progress
            setTodoItems((prev) =>
              prev.map((item) =>
                item.status === "pending" ? { ...item, status: "in_progress" as const } : item
              )
            );
          } else if (event.args) {
            // 兼容旧格式
            try {
              const args = JSON.parse(event.args);
              if (args.todos && Array.isArray(args.todos)) {
                const items: TodoItem[] = args.todos.map((t: Record<string, unknown>, i: number) => ({
                  id: (t.id as string) || `todo-${i}`,
                  content: (t.content as string) || "",
                  status: (t.status as TodoItem["status"]) || "pending",
                }));
                setTodoItems(items);
                setTodoVisible(true);
              }
            } catch {
              // 解析失败静默处理
            }
          }
          break;
        }

        case "done":
          setThinking(false);
          streamingRef.current = false;
          setStreaming(false);
          const wasResuming = resumePendingRef.current;
          if (event.interrupted) {
            setInterrupted(true);
            setPhaseLabel("等待人工处理");
            setResumePending(false);
            resumePendingRef.current = false;
          } else if (!finalMessageReceivedRef.current || streamErrorReceivedRef.current) {
            setResumePending(false);
            resumePendingRef.current = false;
            if (wasResuming) setInterrupted(true);
            if (!streamErrorReceivedRef.current) {
              setError("本轮对话未收到最终报告，请检查执行记录后再决定是否重试。");
            }
          } else {
            setPhase("done");
            setPhaseLabel("本轮完成");
            setTodoItems((prev) => prev.map((item) => item.status !== "cancelled" ? { ...item, status: "complete" as const } : item));
            if (wasResuming) {
              setInterrupted(false);
              setInterruptData(null);
              setResumePending(false);
              resumePendingRef.current = false;
            }
            const q = pendingQueueRef.current;
            if (q.length > 0) {
              queueDispatchPendingRef.current = true;
              queueDispatchTimerRef.current = setTimeout(() => {
                queueDispatchTimerRef.current = null;
                const [next, ...rest] = pendingQueueRef.current;
                pendingQueueRef.current = rest;
                setPendingQueue(rest);
                queueDispatchPendingRef.current = false;
                if (next) doSendRef.current(next.text);
              }, 50);
            }
          }
          break;

        case "error":
          setThinking(false);
          streamErrorReceivedRef.current = true;
          setError(event.error_id ? `${event.message}（错误 ID：${event.error_id}）` : event.message);
          assistantMsgRef.current = "";
          setMessages((prev) => {
            const failedMessage: ChatMessage = {
              id: event.error_id ?? uuidv4(),
              role: "assistant",
              content: event.message,
              status: "failed",
              errorId: event.error_id,
              errorCode: event.error_code,
              toolCalls: [...toolCallsRef.current],
              attachments: [...attachmentsRef.current],
              timestamp: Date.now(),
            };
            return prev.at(-1)?.role === "assistant"
              ? [...prev.slice(0, -1), failedMessage]
              : [...prev, failedMessage];
          });
          streamingRef.current = false;
          setStreaming(false);
          setResumePending(false);
          if (resumePendingRef.current) setInterrupted(true);
          resumePendingRef.current = false;
          break;
      }
    },
    [updateAssistantMessage]
  );

  const { start, abort } = useSSE({
    onEvent: handleEvent,
    onError: (err) => {
      setThinking(false);
      streamErrorReceivedRef.current = true;
      setError(err.message);
      streamingRef.current = false;
      setStreaming(false);
      setResumePending(false);
      if (resumePendingRef.current) setInterrupted(true);
      resumePendingRef.current = false;
    },
    onComplete: () => {
      setThinking(false);
      streamingRef.current = false;
      setStreaming(false);
    },
  });

  // 实际的发送逻辑（非排队）
  const doSend = useCallback(
    (content: string) => {
      setError(null);
      streamErrorReceivedRef.current = false;
      setInterrupted(false);
      setInterruptData(null);
      setResumePending(false);
      resumePendingRef.current = false;
      setThinking(false);
      setTodoItems([]);
      setTodoVisible(false);
      setPhase("idle");
      setPhaseLabel("");
      resetAssistantState();
      streamingRef.current = true;

      const userMsg: ChatMessage = {
        id: uuidv4(),
        role: "user",
        content: content.trim(),
        timestamp: Date.now(),
      };
      setMessages((prev) => [...prev, userMsg]);
      setStreaming(true);

      start((onChunk, signal) =>
        streamChat(
          {
            message: content.trim(),
            thread_id: threadId,
            user_id: USER_ID,
            username: USERNAME,
          },
          onChunk,
          signal
        )
      );
    },
    [threadId, start, resetAssistantState]
  );
  doSendRef.current = doSend;

  const sendMessage = useCallback(
    (content: string) => {
      if (!content.trim()) return;

      if (streamingRef.current || queueDispatchPendingRef.current || interrupted || resumePending) {
        // 正在回答：加入排队队列，回答完后自动发送
        const q = [...pendingQueueRef.current, { id: uuidv4(), text: content.trim() }];
        pendingQueueRef.current = q;
        setPendingQueue(q);
        return;
      }

      doSend(content.trim());
    },
    [streaming, interrupted, resumePending, doSend]
  );

  const resumeWith = useCallback(
    (resumeData: Record<string, unknown>) => {
      if (resumePendingRef.current) return;
      setError(null);
      streamErrorReceivedRef.current = false;
      setResumePending(true);
      resumePendingRef.current = true;
      streamingRef.current = true;
      setStreaming(true);
      resetAssistantState();

      start((onChunk, signal) =>
        resumeChat(
          { thread_id: threadId, resume_data: resumeData },
          onChunk,
          signal
        )
      );
    },
    [threadId, start, resetAssistantState]
  );

  const newChat = useCallback(() => {
    abort();
    if (queueDispatchTimerRef.current) clearTimeout(queueDispatchTimerRef.current);
    queueDispatchTimerRef.current = null;
    queueDispatchPendingRef.current = false;
    streamingRef.current = false;
    setMessages([]);
    setStreaming(false);
    setThinking(false);
    setInterrupted(false);
    setResumePending(false);
    resumePendingRef.current = false;
    setInterruptData(null);
    setError(null);
    setTodoItems([]);
    setTodoVisible(false);
    setPhase("idle");
    setPhaseLabel("");
    setThreadId(uuidv4());
    setPendingQueue([]);
    pendingQueueRef.current = [];
    resetAssistantState();
  }, [abort, resetAssistantState]);

  const removeQueuedMessage = useCallback((id: string) => {
    const next = pendingQueueRef.current.filter((item) => item.id !== id);
    pendingQueueRef.current = next;
    setPendingQueue(next);
  }, []);

  const clearQueue = useCallback(() => {
    pendingQueueRef.current = [];
    setPendingQueue([]);
  }, []);

  const stop = useCallback(() => {
    if (!streaming) return;
    abort();
    streamingRef.current = false;
    const wasResuming = resumePendingRef.current;
    setStreaming(false);
    setThinking(false);
    setResumePending(false);
    resumePendingRef.current = false;
    if (wasResuming) setInterrupted(true);
    setError("已停止接收响应。服务器端操作是否完成无法确认，请检查会话记录后再决定下一步。待发送消息仍保留在队列中。");
  }, [abort, streaming]);

  const loadThread = useCallback(
    (id: string, msgs: ChatMessage[], state?: { interrupted?: boolean; interrupt_data?: InterruptData | null }) => {
      abort();
      if (queueDispatchTimerRef.current) clearTimeout(queueDispatchTimerRef.current);
      queueDispatchTimerRef.current = null;
      queueDispatchPendingRef.current = false;
      streamingRef.current = false;
      setThreadId(id);
      setMessages(msgs);
      setStreaming(false);
      setThinking(false);
      setInterrupted(Boolean(state?.interrupted));
      setResumePending(false);
      resumePendingRef.current = false;
      setInterruptData(state?.interrupt_data ?? null);
      setError(null);
      setTodoItems([]);
      setTodoVisible(false);
      setPhase("idle");
      setPhaseLabel("");
      setPendingQueue([]);
      pendingQueueRef.current = [];
      resetAssistantState();
    },
    [abort, resetAssistantState]
  );

  return {
    messages,
    streaming,
    thinking,
    interrupted,
    resumePending,
    interruptData,
    threadId,
    error,
    todoItems,
    todoVisible,
    pendingQueue,
    removeQueuedMessage,
    clearQueue,
    phase,
    phaseLabel,
    sendMessage,
    resumeWith,
    newChat,
    loadThread,
    abort,
    stop,
  };
}
