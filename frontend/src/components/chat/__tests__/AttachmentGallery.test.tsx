import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import AttachmentGallery from "../AttachmentGallery";

const attachments = [
  { id: "a-1", kind: "image" as const, title: "供应商报告", url: "/api/a-1", downloadUrl: "/api/a-1/download", mimeType: "image/png" as const, size: 10 },
  { id: "a-2", kind: "image" as const, title: "订单图表", url: "/api/a-2", downloadUrl: "/api/a-2/download", mimeType: "image/png" as const, size: 20 },
];

describe("AttachmentGallery", () => {
  it("keeps per-image failure isolated and offers retry and download", () => {
    render(<AttachmentGallery attachments={attachments} />);
    const image = screen.getByRole("img", { name: "供应商报告" });
    fireEvent.error(image);
    expect(screen.getByText("图片加载失败，可尝试重试或下载查看")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "订单图表" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "下载 供应商报告" })).toHaveAttribute("href", "/api/a-1/download");
    fireEvent.click(screen.getByRole("button", { name: "重试加载 供应商报告" }));
    expect(screen.getByRole("img", { name: "供应商报告" })).toBeInTheDocument();
  });

  it("opens and closes the image preview dialog", () => {
    const showModal = vi.fn(function (this: HTMLDialogElement) { this.open = true; });
    const close = vi.fn(function (this: HTMLDialogElement) { this.open = false; });
    Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value: showModal });
    Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value: close });
    render(<AttachmentGallery attachments={[attachments[0]]} />);
    fireEvent.click(screen.getByRole("button", { name: "放大查看 供应商报告" }));
    expect(showModal).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "关闭图片预览" }));
    expect(close).toHaveBeenCalled();
  });
});
