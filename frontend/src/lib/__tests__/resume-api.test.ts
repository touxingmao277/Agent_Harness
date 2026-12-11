/** 审批恢复 API 测试：验证请求格式和响应错误处理。 */

import { afterEach, describe, expect, it, vi } from "vitest";
import { resumeChat } from "../api";

describe("resumeChat request contract", () => {
  afterEach(() => vi.unstubAllGlobals());

  it.each([
    { decisions: [{ type: "reject" }] },
    { decisions: [{ type: "approve" }] },
    { supplement: "数量 2" },
  ])("sends the resume payload accepted by the backend: %j", async (resumeData) => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await resumeChat({ thread_id: "thread-123", resume_data: resumeData }, () => {});
    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toContain("/chat/thread-123/resume");
    expect(JSON.parse(options.body)).toEqual({ resume: resumeData });
  });
});
