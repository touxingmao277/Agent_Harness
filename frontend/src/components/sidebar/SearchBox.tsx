"use client";

/** 会话标题搜索框。 */
import { Search } from "lucide-react";

interface Props {
  value: string;
  onChange: (v: string) => void;
}

export default function SearchBox({ value, onChange }: Props) {
  return (
    <div className="px-4 mb-3">
      <div className="relative">
        <Search
          size={14}
          className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
        />
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="搜索对话..."
          aria-label="搜索对话"
          className="w-full rounded-md border border-[var(--hairline)] bg-[var(--surface)] py-2 pl-9 pr-3 text-sm text-[var(--ink)] transition-colors placeholder:text-[var(--muted)] focus:border-[var(--info)] focus:outline-none focus:ring-2 focus:ring-[var(--info)]/15"
        />
      </div>
    </div>
  );
}
