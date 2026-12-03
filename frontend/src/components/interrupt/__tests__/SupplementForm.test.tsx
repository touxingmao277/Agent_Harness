import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import SupplementForm from "../SupplementForm";

describe("SupplementForm", () => {
  it("announces a validation error while allowing correction", () => {
    render(<SupplementForm data={{ interrupt_type: "order_info_supplement", validation_error: "订单号已存在，请重新填写。" }} onSubmit={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveTextContent("订单号已存在");
    expect(screen.getByRole("textbox", { name: "补充订单信息" })).toBeEnabled();
  });
  it("shows requested fields, submits natural language once, and guards empty input", () => {
    const onSubmit = vi.fn();
    render(<SupplementForm data={{ interrupt_type: "order_info_supplement", missing_fields: ["零件编号"], extracted_data: { quantity: 2 } }} onSubmit={onSubmit} />);
    expect(screen.getByText("零件编号")).toBeInTheDocument();
    expect(screen.getByText(/quantity/)).toBeInTheDocument();
    expect(screen.queryByText("[object Object]")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "发送补充信息" }));
    expect(onSubmit).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole("textbox", { name: "补充订单信息" }), { target: { value: "零件编号 P001" } });
    fireEvent.keyDown(screen.getByRole("textbox", { name: "补充订单信息" }), { key: "Enter" });
    expect(onSubmit).toHaveBeenCalledWith("零件编号 P001");
  });

  it("disables submission while resume is pending and shows an unknown result", () => {
    render(<SupplementForm data={{ interrupt_type: "order_info_supplement" }} onSubmit={vi.fn()} resumePending resumeError="提交结果未确认" />);
    expect(screen.getByRole("alert")).toHaveTextContent("提交结果未确认");
    expect(screen.getByRole("textbox", { name: "补充订单信息" })).toBeDisabled();
  });
});
