/**
 * SSE 增量解析器：将网络流分块还原为完整事件。
 * 一条事件或一行数据可能跨越多个分块，因此需要保留未完成的行和事件状态。
 */
import { SSEEvent } from "./types";

/**
 * SSE 流解析器
 * 将原始文本块解析为结构化的 SSE 事件
 */
export class SSEParser {
  private buffer: string = "";
  private currentEvent: string = "";
  private dataLines: string[] = [];

  /**
   * 输入原始文本块，返回解析出的事件数组
   */
  parse(chunk: string): SSEEvent[] {
    this.buffer += chunk;
    const events: SSEEvent[] = [];
    const lines = this.buffer.split("\n");

    // 保留最后一个可能不完整的行
    this.buffer = lines.pop() || "";

    for (const line of lines) {
      if (line.startsWith("event:")) {
        this.currentEvent = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        this.dataLines.push(line.slice(5).trim());
      } else if (line === "" && this.currentEvent && this.dataLines.length > 0) {
        // 空行表示事件结束
        const currentData = this.dataLines.join("\n");
        try {
          const parsed = JSON.parse(currentData);
          const event: SSEEvent = {
            type: this.currentEvent,
            ...(this.currentEvent === "interrupt" && parsed.data === undefined
              ? { data: parsed }
              : parsed),
          } as SSEEvent;
          events.push(event);
        } catch {
          // 非 JSON data，构造简单事件
          if (this.currentEvent === "token") {
            events.push({
              type: "token",
              content: currentData,
              source: "main",
            });
          }
        }
        this.currentEvent = "";
        this.dataLines = [];
      }
    }

    return events;
  }

  reset(): void {
    this.buffer = "";
    this.currentEvent = "";
    this.dataLines = [];
  }
}
