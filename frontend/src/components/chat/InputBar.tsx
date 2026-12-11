"use client";

/** 对话输入框：提交文本消息、显示排队项并允许停止当前请求。 */
import { useState, useRef, useCallback } from "react";
import { Send, Square, X } from "lucide-react";
import { PendingMessage } from "@/lib/types";

interface Props {
  onSend: (message: string) => void;
  disabled?: boolean;
  queued?: number;
  queue?: PendingMessage[];
  onRemoveQueued?: (id: string) => void;
  onClearQueue?: () => void;
  onStop?: () => void;
  canStop?: boolean;
}

export default function InputBar({ onSend, disabled, queued = 0, queue = [], onRemoveQueued, onClearQueue, onStop, canStop = false }: Props) {
  const [input, setInput] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const handleSend = useCallback(() => {
    if (!input.trim()) return;
    onSend(input);
    setInput("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  }, [input, onSend]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInput = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    // 自动调整高度
    const el = e.target;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 120) + "px";
  };

  return (
    <div className="px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-2 md:px-6">
      <div className="max-w-3xl mx-auto">
        <div className="flex items-end gap-2 rounded-md border border-[var(--hairline)] bg-[var(--surface)] px-3 py-2.5 transition-colors focus-within:border-[var(--primary)] focus-within:ring-2 focus-within:ring-[var(--primary)]/10">
          <textarea
            ref={textareaRef}
            value={input}
            aria-label="输入消息"
            onChange={handleInput}
            onKeyDown={handleKeyDown}
            placeholder={disabled ? "AI 正在回答，输入后会自动排队..." : "输入消息，Enter 发送..."}
            rows={1}
            className="max-h-[120px] min-w-0 flex-1 resize-none bg-transparent text-sm text-[var(--ink)] outline-none placeholder:text-[var(--muted)]"
          />
          {queued > 0 && (
            <span className="shrink-0 whitespace-nowrap rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-[var(--warning)]">
              {queued} 条排队
            </span>
          )}
          <button
            type="button"
            onClick={handleSend}
            aria-label="发送消息"
            title="发送消息"
            disabled={!input.trim()}
            className="icon-button shrink-0 bg-[var(--primary)] text-white hover:bg-[var(--primary-hover)] hover:text-white disabled:bg-gray-300"
          >
            <Send size={16} />
          </button>
          {canStop && <button type="button" onClick={onStop} aria-label="停止接收响应" title="停止接收响应" className="icon-button shrink-0 border border-[var(--hairline)]"><Square size={15} aria-hidden="true" /></button>}
        </div>
        {queue.length > 0 && <section aria-label="待发送消息" className="mt-2 rounded-md border border-[var(--hairline)] bg-[var(--surface)] p-2"><header className="mb-1 flex items-center justify-between"><span className="text-xs font-medium text-[var(--body)]">待发送 · {queue.length}</span><button type="button" onClick={onClearQueue} aria-label="清空排队消息" className="inline-flex min-h-9 items-center gap-1 px-2 text-xs text-[var(--muted)]"><X size={14} aria-hidden="true" />清空</button></header><ul className="space-y-1">{queue.map((item) => <li key={item.id} className="flex min-w-0 items-center gap-2 text-xs"><span className="min-w-0 flex-1 truncate text-[var(--body)]">{item.text}</span><button type="button" aria-label={`移除排队消息 ${item.text}`} title="移除此消息" onClick={() => onRemoveQueued?.(item.id)} className="icon-button min-h-9 min-w-9"><X size={14} aria-hidden="true" /></button></li>)}</ul></section>}
        <p className="text-center text-[11px] text-gray-400 mt-2">
          DeepAgent 智能采购助手 · 基于 Harness Engineering 架构 · Shift+Enter 换行
        </p>
      </div>
    </div>
  );
}
