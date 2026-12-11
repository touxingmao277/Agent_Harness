"use client";

/** 将工具调用名称、参数和结果以可展开形式呈现在对话记录中。 */

import { useEffect, useId, useState } from "react";
import { ChevronDown, ChevronRight, Wrench, Loader2, CircleAlert, Reply } from "lucide-react";
import { ToolCallInfo } from "@/lib/types";

export default function ToolCallDisplay({ toolCalls }: { toolCalls: ToolCallInfo[] }) {
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();
  const runningCount = toolCalls.filter((tool) => tool.status === "running").length;
  const errorCount = toolCalls.filter((tool) => tool.status === "error").length;
  useEffect(() => {
    setExpanded(runningCount > 0);
  }, [runningCount]);
  if (!toolCalls.length) return null;
  const returnedCount = toolCalls.filter((tool) => tool.status === "done").length;
  const status = runningCount ? `${runningCount} 项执行中${errorCount ? `，${errorCount} 项失败` : ""}` : errorCount ? `${errorCount} 项失败` : `${returnedCount} 项已返回`;
  return (
    <div className="mt-3 border-t border-gray-100 pt-2 text-xs">
      <button type="button" onClick={() => setExpanded(!expanded)} aria-expanded={expanded} aria-controls={detailsId} className="flex w-full items-center gap-2 rounded py-1.5 text-left text-gray-500 hover:text-gray-800 focus-visible:outline-2 focus-visible:outline-blue-500">
        {expanded ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
        <Wrench size={13} aria-hidden="true" />
        <span>{toolCalls.length} 项工具操作</span>
        <span className="ml-auto flex items-center gap-1.5" role="status">
          {runningCount ? <Loader2 size={13} className="animate-spin text-[var(--info)]" aria-hidden="true" /> : errorCount ? <CircleAlert size={13} className="text-[var(--error)]" aria-hidden="true" /> : <Reply size={13} className="text-[var(--muted)]" aria-hidden="true" />}
          {status}
        </span>
      </button>
      <div id={detailsId} hidden={!expanded} className="mt-1 divide-y divide-gray-100">
        {toolCalls.map((tool) => (
          <details key={tool.id} className="py-2">
            <summary className="cursor-pointer text-gray-600">
              <span className="font-medium">{tool.name}</span>
              <span className={`ml-2 ${tool.status === "error" ? "text-[var(--error)]" : "text-[var(--muted)]"}`}>{tool.status === "running" ? "执行中" : tool.status === "error" ? "失败" : "已返回"}</span>
            </summary>
            {tool.args && <ToolData label="参数" value={tool.args} />}
            {tool.result && <ToolData label="结果" value={tool.result} />}
          </details>
        ))}
      </div>
    </div>
  );
}

function ToolData({ label, value }: { label: string; value: string }) {
  let formatted = value;
  try { formatted = JSON.stringify(JSON.parse(value), null, 2); } catch { /* 保留普通文本工具输出。 */ }
  return (
    <div className="mt-2">
      <span className="text-gray-400">{label}:</span>
      <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded bg-gray-50 p-2 font-mono text-[11px] text-gray-600">{formatted}</pre>
    </div>
  );
}
