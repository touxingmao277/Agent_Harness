/** 工作台浏览器验收：验证报告渲染、窄屏布局和审批中断交互。 */
import { expect, test } from "@playwright/test";

const finalStream = [
  'event: final_message\ndata: {"message_id":"final-1","content":"供应商结果\\n\\n| 供应商 | 评级 |\\n|---|---|\\n| Supplier A | A |","attachments":[],"review":{"status":"passed","summary":"数据已核对"}}\n\n',
  'event: done\ndata: {"thread_id":"thread-1","interrupted":false}\n\n',
].join("");

async function mockHistory(page: import("@playwright/test").Page) {
  await page.route("**/api/history?**", (route) => route.fulfill({ json: { conversations: [] } }));
}

test("renders a usable welcome state and opens work details without page overflow", async ({ page }) => {
  await mockHistory(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "智能采购助手" })).toBeVisible();
  await page.getByRole("button", { name: "打开工作详情" }).click();
  await expect(page.getByRole("complementary", { name: "工作详情" })).toBeVisible();
  await expect(page.getByText("收到执行步骤后会显示在这里")).toBeVisible();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", await page.evaluate(() => window.innerWidth));
  await page.screenshot({ path: "test-results/workbench-welcome.png", fullPage: true });
});

test("renders a final report once, keeps its table local, and remains usable on mobile", async ({ page }) => {
  await mockHistory(page);
  await page.route("**/api/chat/stream", (route) => route.fulfill({
    status: 200,
    contentType: "text/event-stream",
    body: finalStream,
  }));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await page.getByRole("textbox", { name: "输入消息" }).fill("查询供应商");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("供应商结果")).toHaveCount(1);
  await expect(page.getByRole("table")).toBeVisible();
  await expect(page.getByText("审核通过")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", await page.evaluate(() => window.innerWidth));
  await page.getByRole("button", { name: "打开历史侧栏" }).click();
  await expect(page.getByRole("button", { name: "新建对话" })).toBeVisible();
  await page.mouse.click(350, 400);
  await expect(page.getByRole("button", { name: "关闭历史侧栏" })).toHaveCount(0);
  await page.screenshot({ path: "test-results/workbench-mobile-report.png", fullPage: true });
});

test("surfaces manual approval and does not drain the queue while interrupted", async ({ page }) => {
  await mockHistory(page);
  let streamRequests = 0;
  await page.route("**/api/chat/stream", async (route) => {
    streamRequests += 1;
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: [
        'event: interrupt\ndata: {"interrupt_type":"hitl_approval","data":{"interrupt_type":"hitl_approval","order_data":{"orderNumber":"PO-10","supplierName":"Supplier A","orderDetail":[{"partName":"制动片","quantity":2,"unitPrice":12}]}}}\n\n',
        'event: done\ndata: {"thread_id":"thread-1","interrupted":true}\n\n',
      ].join(""),
    });
  });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  await page.getByRole("textbox", { name: "输入消息" }).fill("创建一个订单");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByText("订单审批确认")).toBeVisible();
  await expect(page.getByText("PO-10")).toBeVisible();
  await expect(page.getByText("制动片")).toBeVisible();
  await page.getByRole("textbox", { name: "输入消息" }).fill("查询库存");
  await page.getByRole("button", { name: "发送消息" }).click();
  await expect(page.getByRole("region", { name: "待发送消息" })).toContainText("查询库存");
  await expect.poll(() => streamRequests).toBe(1);
  await page.screenshot({ path: "test-results/workbench-approval.png", fullPage: true });
});
