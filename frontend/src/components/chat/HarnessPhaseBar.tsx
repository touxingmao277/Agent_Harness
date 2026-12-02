"use client";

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
 * Only the phase confirmed by the server is represented.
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
