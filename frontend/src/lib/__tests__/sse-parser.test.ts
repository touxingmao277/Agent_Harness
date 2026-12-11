/** SSE 解析器测试：验证跨分块事件和数据还原。 */

import { describe, expect, it } from "vitest";
import { SSEParser } from "../sse-parser";

describe("SSE interrupt events", () => {
  it("preserves a flat backend approval payload as interrupt data", () => {
    const parser = new SSEParser();
    const events = parser.parse('event: interrupt\ndata: {"interrupt_type":"hitl_approval","tool_name":"order_create","order_data":{"orderNumber":"PO-MANUAL-001"}}\n\n');
    expect(events[0]).toMatchObject({ type: "interrupt", data: {
      interrupt_type: "hitl_approval", tool_name: "order_create", order_data: { orderNumber: "PO-MANUAL-001" },
    } });
  });
  it("continues to accept nested interrupt data", () => {
    const parser = new SSEParser();
    const events = parser.parse('event: interrupt\ndata: {"interrupt_type":"hitl_approval","data":{"interrupt_type":"hitl_approval","tool_name":"order_create"}}\n\n');
    expect(events[0]).toMatchObject({ type: "interrupt", data: { tool_name: "order_create" } });
  });
});
