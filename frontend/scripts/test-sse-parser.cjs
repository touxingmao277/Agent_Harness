// 独立验证 SSE 解析器处理跨块数据和附件事件的契约。
const assert = require("node:assert/strict");
const { SSEParser } = require("../.sse-parser-test/sse-parser.js");

const parser = new SSEParser();

assert.deepEqual(parser.parse("event: artifact\n"), []);
assert.deepEqual(
  parser.parse('data: {"attachment":{"id":"chart-1"}}\n\n'),
  [
    {
      type: "artifact",
      attachment: { id: "chart-1" },
    },
  ]
);

console.log("SSE parser split-event contract passed");
