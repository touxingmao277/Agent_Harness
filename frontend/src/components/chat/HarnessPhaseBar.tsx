"use client";

/** 展示 Harness 当前规划、执行、审查和结果阶段。 */
import { Brain, ListChecks, Cog, SearchCheck, CheckCircle2 } from "lucide-react";

interface Props {
  phase: string;
  phaseLabel: string;
  visible: boolean;
  streaming?: boolean;
}

const PHASE_ICONS: Record<string, typeof Brain> = {
  thinking: Brain,
  planning: ListChecks,
  executing: Cog,
  reviewing: SearchCheck,
  done: CheckCircle2,
};

/**
 * Harness 工作流阶段指示器
 * 仅展示服务端确认的执行阶段。
 */
export default function HarnessPhaseBar({ phase, phaseLabel, visible, streaming = false }: Props) {
  if (!visible || phase === "idle") return null;

  const Icon = PHASE_ICONS[phase] ?? Cog;

  return (
    <div role="status" aria-live="polite" className="flex items-center gap-2 rounded-md bg-[var(--surface-muted)] px-3 py-2 text-xs text-[var(--body)]">
      <Icon size={15} className={streaming ? "animate-pulse text-[var(--info)]" : "text-[var(--muted)]"} aria-hidden="true" />
      <span>{phaseLabel || phase}</span>
    </div>
  );
}
