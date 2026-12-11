"use client";

/** 新会话欢迎区域，提供常用采购任务入口。 */
import { CapabilityCard } from "@/lib/types";
import CapabilityCardComponent from "@/components/common/CapabilityCard";

const CARDS: CapabilityCard[] = [
  {
    icon: "📊",
    title: "供应商分析",
    description: "对供应商进行多维度数据分析，生成可视化图表报告",
    prompt: "帮我对所有供应商进行综合分析，生成对比图表",
  },
  {
    icon: "🛒",
    title: "采购下单",
    description: "智能创建采购订单，支持数据补充和审批流程",
    prompt: "帮我新增一个采购订单",
  },
  {
    icon: "📦",
    title: "库存预警",
    description: "实时监控库存水位，及时发现低库存零部件",
    prompt: "查看当前库存预警信息",
  },
  {
    icon: "🔍",
    title: "零部件查询",
    description: "快速检索零部件信息、价格及供应商关联",
    prompt: "查询所有零部件的库存和价格信息",
  },
];

interface Props {
  onPromptClick: (prompt: string) => void;
}

export default function WelcomeScreen({ onPromptClick }: Props) {
  return (
    <div className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-5 py-8 md:px-8">
      <div className="w-full max-w-2xl text-center">
        {/* 标题 */}
        <h2 className="mb-2 text-xl font-semibold text-[var(--ink)]">
          智能采购工作台
        </h2>
        <p className="mb-7 text-sm text-[var(--muted)]">
          供应商、零部件、库存与订单
        </p>

        {/* 功能卡片 2x2 */}
        <div className="grid grid-cols-2 gap-4">
          {CARDS.map((card) => (
            <CapabilityCardComponent
              key={card.title}
              card={card}
              onClick={onPromptClick}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
