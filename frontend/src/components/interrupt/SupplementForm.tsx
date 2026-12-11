"use client";

/** 订单字段补充表单，支持收起、终止任务和提交补充内容。 */
import { useState } from "react";
import { AlertCircle, Send, X, ChevronDown, ChevronUp } from "lucide-react";
import { InterruptData } from "@/lib/types";

interface Props {
  data: InterruptData;
  onSubmit: (supplement: string) => void;
  onCancel: () => void;
  resumePending?: boolean;
  resumeError?: string | null;
}

function safeJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return "无法展示该数据";
  }
}

export default function SupplementForm({ data, onSubmit, onCancel, resumePending = false, resumeError }: Props) {
  const [text, setText] = useState("");
  const [collapsed, setCollapsed] = useState(false);

  const handleSubmit = () => {
    if (!text.trim() || resumePending) return;
    onSubmit(text.trim());
    setText("");
  };

  return (
    <div className="mx-6 mb-3 animate-fade-in">
      <div className="mx-auto max-w-3xl rounded-md border border-[var(--warning)]/30 bg-amber-50 p-4">
        <div className="flex items-center gap-2 mb-3">
          <AlertCircle size={16} className="text-amber-600" />
          <span className="text-sm font-medium text-amber-800">
            需要补充订单信息
          </span>
          <button type="button" onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? "展开补充信息" : "收起补充信息"} aria-expanded={!collapsed} className="ml-auto icon-button">
            {collapsed ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
          </button>
          <button type="button" onClick={onCancel} disabled={resumePending} aria-label="关闭并终止任务" title="关闭并终止任务" className="icon-button disabled:opacity-50">
            <X size={16} />
          </button>
        </div>

        {!collapsed && <>
        {data.message && (
          <p className="text-xs text-amber-700 mb-2">{data.message}</p>
        )}

        {data.validation_error && (
          <p role="alert" className="mb-3 rounded bg-red-50 px-3 py-2 text-xs text-[var(--error)]">{data.validation_error}</p>
        )}

        {data.missing_fields && data.missing_fields.length > 0 && (
          <div className="mb-3">
            <span className="text-xs text-amber-600 font-medium">缺少字段: </span>
            <div className="flex flex-wrap gap-1.5 mt-1">
              {data.missing_fields.map((f) => (
                <span
                  key={f}
                  className="px-2 py-0.5 bg-amber-100 text-amber-700 text-[11px] rounded-full border border-amber-200"
                >
                  {f}
                </span>
              ))}
            </div>
          </div>
        )}

        {data.extracted_data && Object.keys(data.extracted_data).length > 0 && (
          <div className="mb-3 p-2 bg-white/60 rounded-lg">
            <span className="text-[11px] text-amber-600 font-medium">已提取数据:</span>
            <pre className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap break-words text-[11px] text-gray-600">
              {safeJson(data.extracted_data)}
            </pre>
          </div>
        )}

        {resumeError && <p role="alert" className="mb-3 rounded bg-red-50 px-3 py-2 text-xs text-[var(--error)]">提交结果未确认：{resumeError}</p>}
        {resumePending && <p role="status" className="mb-3 text-xs text-[var(--info)]">正在提交补充信息…</p>}
        <div className="flex gap-2">
          <input
            type="text"
            aria-label="补充订单信息"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); handleSubmit(); } }}
            disabled={resumePending}
            placeholder="例如：订单号 PO-TEST-001，数量 2，单价 25.5"
            className="flex-1 px-3 py-2 text-sm border border-amber-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-amber-400/30 bg-white"
          />
          <button
            aria-label="发送补充信息"
            onClick={handleSubmit}
            disabled={!text.trim() || resumePending}
            className="min-h-11 min-w-11 px-3 py-2 bg-amber-600 hover:bg-amber-700 disabled:bg-gray-300 text-white text-sm rounded-lg transition-colors"
          >
            <Send size={14} />
          </button>
        </div>
        </>}
      </div>
    </div>
  );
}
