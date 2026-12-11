// 独立检查消息 Markdown 渲染结果和模块别名解析行为。
const assert = require("node:assert/strict");
const fs = require("node:fs");
const Module = require("node:module");
const path = require("node:path");
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

const frontendRoot = path.resolve(__dirname, "..");
const srcRoot = path.join(frontendRoot, "src");
const originalResolveFilename = Module._resolveFilename;

Module._resolveFilename = function resolveAlias(request, parent, isMain, options) {
  if (request.startsWith("@/")) {
    return originalResolveFilename.call(
      this,
      path.join(srcRoot, request.slice(2)),
      parent,
      isMain,
      options,
    );
  }
  return originalResolveFilename.call(this, request, parent, isMain, options);
};

function compileTypeScript(module, filename) {
  const source = fs.readFileSync(filename, "utf8");
  const output = ts.transpileModule(source, {
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
      esModuleInterop: true,
    },
    fileName: filename,
  });
  module._compile(output.outputText, filename);
}

Module._extensions[".ts"] = compileTypeScript;
Module._extensions[".tsx"] = compileTypeScript;

const MessageBubble = require("../src/components/chat/MessageBubble").default;
const markdownTable = [
  "| 供应商 | 信用评级 | 合作状态 |",
  "|---|---|---|",
  "| Supplier A | A | 合作中 |",
].join("\n");

const html = renderToStaticMarkup(
  React.createElement(MessageBubble, {
    message: {
      id: "assistant-1",
      role: "assistant",
      content: markdownTable,
      attachments: [],
      toolCalls: [],
      timestamp: 0,
    },
    showToolCalls: false,
  }),
);

assert.match(html, /<table/, "GFM 表格必须被渲染为 table 元素");
assert.match(html, /overflow-x-auto/, "宽表必须包含横向滚动容器");

console.log("MessageBubble GFM table rendering contract passed");
