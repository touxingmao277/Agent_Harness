/** 工作台品牌标识组件。 */
"use client";

export default function Logo() {
  return (
    <div className="flex items-center gap-3 px-4 py-5">
      <div className="flex h-9 w-9 items-center justify-center rounded-md bg-[var(--info)]">
        <span className="text-sm font-bold text-white">采</span>
      </div>
      <div className="flex flex-col">
        <span className="text-sm font-semibold text-[var(--ink)]">智能采购助手</span>
        <span className="text-[11px] text-[var(--muted)]">ERP Agent</span>
      </div>
    </div>
  );
}
