"use client";

/**
 * 人工审批卡片：展示待执行的订单字段，并允许批准、拒绝或收起详情。
 * 关闭按钮复用拒绝回调，提交期间禁用操作，避免重复提交审批决定。
 */
import { useState } from "react";
import { ShieldCheck, Check, X, ChevronDown, ChevronUp } from "lucide-react";
import { InterruptData } from "@/lib/types";

interface Props {
  data: InterruptData;
  onApprove: () => void;
  onReject: () => void;
  resumePending?: boolean;
  resumeError?: string | null;
}

const FIELD_LABELS: Record<string, string> = {
  orderNumber: "订单编号",
  order_number: "订单编号",
  supplierName: "供应商",
  supplier_name: "供应商",
  supplierId: "供应商编号",
  supplier_id: "供应商编号",
  orderDetail: "零件明细",
  order_detail: "零件明细",
  quantity: "数量",
  unitPrice: "单价",
  unit_price: "单价",
  remark: "备注",
};

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "未提供";
  return typeof value === "object" ? JSON.stringify(value, null, 2) : String(value);
}

export default function ApprovalCard({ data, onApprove, onReject, resumePending = false, resumeError }: Props) {
  const [collapsed, setCollapsed] = useState(false);
  const orderData = data.order_data || data.tool_args || {};
  const knownFields = Object.entries(orderData).filter(([key]) => key in FIELD_LABELS);
  const otherFields = Object.entries(orderData).filter(([key]) => !(key in FIELD_LABELS));
  const detailEntry = knownFields.find(([key]) => key === "orderDetail" || key === "order_detail");
  let details: Record<string, unknown>[] = [];
  if (Array.isArray(detailEntry?.[1])) details = detailEntry[1].filter((row): row is Record<string, unknown> => Boolean(row) && typeof row === "object");

  return (
    <div className="mx-6 mb-3 animate-fade-in">
      <div className="mx-auto max-w-3xl rounded-md border border-[var(--warning)]/30 bg-amber-50 p-4">
        <div className="flex items-center gap-2 mb-3">
          <ShieldCheck size={16} className="text-[var(--warning)]" />
          <span className="text-sm font-medium text-[var(--ink)]">
            订单审批确认
          </span>
          <button type="button" onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? "展开审批" : "收起审批"} aria-expanded={!collapsed} className="ml-auto icon-button">
            {collapsed ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
          </button>
          <button type="button" onClick={onReject} disabled={resumePending} aria-label="关闭并终止任务" title="关闭并终止任务" className="icon-button disabled:opacity-50">
            <X size={16} />
          </button>
        </div>

        {!collapsed && <>
        <p className="mb-3 text-xs text-[var(--body)]">
          以下操作需要您的审批确认：
          {data.tool_name && (
            <span className="font-medium"> {data.tool_name}</span>
          )}
        </p>

        {/* 订单详情 */}
        <div className="mb-4 rounded-md border border-[var(--hairline)] bg-[var(--surface)] p-3">
          <dl className="grid grid-cols-1 gap-x-4 gap-y-2 text-xs sm:grid-cols-2">
            {["orderNumber", "supplierName", "supplierId", "remark"].map((key) => {
              const entry = knownFields.find(([field]) => field === key || FIELD_LABELS[field] === FIELD_LABELS[key]);
              return <div key={key} className="min-w-0"><dt className="text-[var(--muted)]">{FIELD_LABELS[key]}</dt><dd className="break-words text-[var(--ink)]">{displayValue(entry?.[1])}</dd></div>;
            })}
          </dl>
          {details.length > 0 && <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[360px] text-left text-xs"><thead><tr className="border-b border-[var(--hairline)] text-[var(--muted)]"><th className="py-2 pr-3">零件</th><th className="py-2 pr-3">数量</th><th className="py-2">单价</th></tr></thead><tbody>{details.map((row, index) => <tr key={index} className="border-b border-[var(--hairline)] last:border-0"><td className="break-words py-2 pr-3 text-[var(--ink)]">{displayValue(row.partName ?? row.part_name ?? row.partId ?? row.part_id)}</td><td className="py-2 pr-3 text-[var(--body)]">{displayValue(row.quantity)}</td><td className="py-2 text-[var(--body)]">{displayValue(row.unitPrice ?? row.unit_price)}</td></tr>)}</tbody></table></div>}
          {otherFields.length > 0 && <details className="mt-3 border-t border-[var(--hairline)] pt-2"><summary className="cursor-pointer text-xs text-[var(--info)]">其他字段</summary><pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words text-xs text-[var(--body)]">{JSON.stringify(Object.fromEntries(otherFields), null, 2)}</pre></details>}
        </div>

        {resumeError && <p role="alert" className="mb-3 rounded bg-red-50 px-3 py-2 text-xs text-[var(--error)]">审批结果未确认：{resumeError}</p>}
        {resumePending && <p role="status" className="mb-3 text-xs text-[var(--info)]">正在提交审批决定…</p>}

        {/* 审批按钮 */}
        <div className="flex flex-col gap-2 sm:flex-row">
          <button
            onClick={onApprove}
            disabled={resumePending}
            className="flex min-h-11 items-center justify-center gap-1.5 rounded-md bg-[var(--success)] px-4 py-2 text-sm font-medium text-white transition-colors hover:brightness-90 disabled:opacity-50"
          >
            <Check size={14} />
            批准执行
          </button>
          <button
            onClick={onReject}
            disabled={resumePending}
            className="flex min-h-11 items-center justify-center gap-1.5 rounded-md bg-[var(--error)] px-4 py-2 text-sm font-medium text-white transition-colors hover:brightness-90 disabled:opacity-50"
          >
            <X size={14} />
            拒绝
          </button>
        </div>
        </>}
      </div>
    </div>
  );
}
