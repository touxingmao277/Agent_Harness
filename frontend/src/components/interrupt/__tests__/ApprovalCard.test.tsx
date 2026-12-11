/** 审批卡测试：验证批准、拒绝、收起和终止交互。 */

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ApprovalCard from "../ApprovalCard";

describe("ApprovalCard", () => {
  it("can collapse and expand and terminate a pending approval", () => {
    const onReject = vi.fn();
    render(<ApprovalCard data={{ interrupt_type: "hitl_approval" }} onApprove={vi.fn()} onReject={onReject} />);
    fireEvent.click(screen.getByRole("button", { name: "收起审批" }));
    expect(screen.queryByRole("button", { name: "批准执行" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "展开审批" }));
    expect(screen.getByRole("button", { name: "批准执行" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "关闭并终止任务" }));
    expect(onReject).toHaveBeenCalledTimes(1);
  });
  it("summarizes order fields and safely shows nested and unknown values", () => {
    render(
      <ApprovalCard
        data={{ interrupt_type: "hitl_approval", tool_name: "order_create", order_data: { orderNumber: "PO-10", supplierName: "Supplier A", orderDetail: [{ partName: "制动片", quantity: 2, unitPrice: 12 }], customField: { nested: true } } }}
        onApprove={vi.fn()}
        onReject={vi.fn()}
      />,
    );
    expect(screen.getByText("订单编号")).toBeInTheDocument();
    expect(screen.getByText("供应商")).toBeInTheDocument();
    expect(screen.getByText("制动片")).toBeInTheDocument();
    expect(screen.getByText("其他字段")).toBeInTheDocument();
    expect(screen.queryByText("[object Object]")).not.toBeInTheDocument();
  });

  it("prevents duplicate decisions while pending and reports an unconfirmed result", () => {
    const onApprove = vi.fn();
    render(<ApprovalCard data={{ interrupt_type: "hitl_approval" }} onApprove={onApprove} onReject={vi.fn()} resumePending resumeError="审批结果未确认" />);
    expect(screen.getByRole("alert")).toHaveTextContent("审批结果未确认");
    expect(screen.getByRole("button", { name: "批准执行" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "批准执行" }));
    expect(onApprove).not.toHaveBeenCalled();
  });
});
