"use client";

/** 单条消息展示组件，负责正文、工具调用、来源和附件的组合渲染。 */
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ComponentPropsWithoutRef } from "react";
import { Bot, User, CheckCircle, CircleAlert, TriangleAlert } from "lucide-react";
import { ChatMessage } from "@/lib/types";
import ToolCallDisplay from "./ToolCallDisplay";
import StreamingText from "./StreamingText";
import AttachmentGallery from "./AttachmentGallery";
import SkillOperationPanel from "./SkillOperationPanel";
import WebEvidencePanel from "./WebEvidencePanel";

interface Props {
  message: ChatMessage;
  isStreaming?: boolean;
  showToolCalls?: boolean;
}

function MarkdownTable({ children, ...props }: ComponentPropsWithoutRef<"table">) {
  return (
    <div className="my-3 overflow-x-auto">
      <table {...props}>{children}</table>
    </div>
  );
}

export default function MessageBubble({
  message,
  isStreaming,
  showToolCalls = true,
}: Props) {
  const isUser = message.role === "user";

  return (
    <div
      className={`flex gap-3 animate-fade-in ${isUser ? "justify-end" : "justify-start"}`}
    >
      {!isUser && (
        <div className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--surface-muted)]">
          <Bot size={16} className="text-[var(--info)]" />
        </div>
      )}

      <div
        className={`max-w-[min(85%,800px)] rounded-md px-4 py-3 ${
          isUser
            ? "bg-[var(--info)] text-white"
            : "border border-[var(--hairline)] bg-[var(--surface)] text-[var(--ink)]"
        }`}
      >
        {!isUser && message.status === "failed" && (
          <div role="alert" className="mb-2 flex items-start gap-1.5 text-xs text-red-700">
            <TriangleAlert size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
            <span>本轮执行失败{message.errorId ? `（错误 ID：${message.errorId}）` : ""}</span>
          </div>
        )}

        {!isUser && message.review && (
          <div role="status" className={`mb-2 flex items-start gap-1.5 text-xs ${message.review.status === "passed" ? "text-green-700" : message.review.status === "warning" ? "text-amber-700" : "text-red-700"}`}>
            {message.review.status === "passed" ? <CheckCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" /> : <CircleAlert size={14} className="mt-0.5 shrink-0" aria-hidden="true" />}
            <span>{message.review.status === "passed" ? "审核通过" : message.review.status === "warning" ? "审核提醒" : "审核未通过"}{message.review.summary ? `：${message.review.summary}` : ""}</span>
          </div>
        )}

        {/* 消息内容 */}
        {isUser ? (
          <p className="text-sm whitespace-pre-wrap">{message.content}</p>
        ) : isStreaming && !message.content ? (
          <StreamingText text="" />
        ) : isStreaming ? (
          <div className="text-sm markdown-body">
            <StreamingText text={message.content} />
          </div>
        ) : (
          <div className="text-sm markdown-body">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ table: MarkdownTable }}>
              {message.content}
            </ReactMarkdown>
          </div>
        )}

        {!isUser && <WebEvidencePanel evidence={message.webEvidence ?? []} />}

        {!isUser && <SkillOperationPanel operations={message.skillOperations ?? []} />}

        {!isUser && message.attachments && (
          <AttachmentGallery attachments={message.attachments} />
        )}

        {!isUser && showToolCalls && message.toolCalls && (
          <ToolCallDisplay toolCalls={message.toolCalls} />
        )}
      </div>

      {isUser && (
        <div className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--surface-muted)]">
          <User size={16} className="text-gray-600" />
        </div>
      )}
    </div>
  );
}
