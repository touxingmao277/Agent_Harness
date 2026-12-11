/** 能力说明卡片，用于在欢迎页展示可用采购工作流。 */
"use client";

import { CapabilityCard as CardType } from "@/lib/types";
import { Boxes, ChartNoAxesCombined, PackageSearch, ShoppingCart } from "lucide-react";

interface Props {
  card: CardType;
  onClick: (prompt: string) => void;
}

export default function CapabilityCard({ card, onClick }: Props) {
  const Icon = card.title === "供应商分析" ? ChartNoAxesCombined : card.title === "采购下单" ? ShoppingCart : card.title === "库存预警" ? Boxes : PackageSearch;
  return (
    <button
      onClick={() => onClick(card.prompt)}
      className="group flex min-h-[132px] flex-col items-start gap-2 rounded-md border border-[var(--hairline)] bg-[var(--surface)] p-4 text-left transition-colors hover:border-[var(--primary)]/60 hover:bg-[var(--surface-muted)]"
    >
      <Icon size={19} className="text-[var(--primary)]" aria-hidden="true" />
      <span className="text-sm font-medium text-[var(--ink)] transition-colors group-hover:text-[var(--primary)]">
        {card.title}
      </span>
      <span className="text-xs leading-relaxed text-[var(--muted)]">
        {card.description}
      </span>
    </button>
  );
}
