/** 前后端共享的 TypeScript 数据类型，约束 SSE、会话、附件和审批状态。 */

// ===== SSE 事件类型 =====
export interface SSETokenEvent {
  type: "token";
  content: string;
  source: "main" | "analyst" | "order";
}

export interface SSEToolStartEvent {
  type: "tool_start";
  name: string;
  id: string;
}

export interface SSEToolArgsEvent {
  type: "tool_args";
  args: string;
}

export interface SSEToolResultEvent {
  type: "tool_result";
  name: string;
  content: string;
}

export interface SSEToolEndEvent {
  type: "tool_end";
  id: string;
}

export interface SSEInterruptEvent {
  type: "interrupt";
  interrupt_type: "hitl_approval" | "order_info_supplement";
  data: InterruptData;
}

export interface SSEDoneEvent {
  type: "done";
  thread_id: string;
  interrupted: boolean;
}

export interface SSEThinkingEvent {
  type: "thinking";
  status: "start" | "end";
}

export interface SSETodoUpdateEvent {
  type: "todo_update";
  phase?: string;
  todos?: { id: string; content: string; status: string }[];
  status_change?: string;
  // 兼容旧版本的字段。
  tool?: string;
  args?: string;
  result?: string;
}

export interface SSEPhaseEvent {
  type: "phase";
  phase: "thinking" | "planning" | "executing" | "reviewing" | "done";
  label: string;
}

export interface Attachment {
  id: string;
  kind: "image" | "document";
  title: string;
  fileName?: string;
  url: string;
  downloadUrl: string;
  mimeType: "image/png" | "image/jpeg" | "image/webp" | "text/markdown" | "text/html" | "text/csv" | "application/json" | "text/plain" | "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  size: number;
}

export interface ReviewInfo {
  status: "passed" | "warning" | "failed";
  summary: string;
}

export interface WebSource {
  id?: string;
  title: string;
  url: string;
  sourceKind?: string;
  officialDomainMatch?: boolean;
  fetchStatus?: "success" | "not_found" | "blocked" | "unavailable" | "error";
  fetchedAt?: string;
  publishedAt?: string;
  lastCrawledAt?: string;
  excerpt?: string;
}

export interface WebEvidence {
  query: string;
  searchedAt: string;
  provider: string;
  intent?: string;
  status?: string;
  sources: WebSource[];
  limitations: string[];
}

export interface WebEvidencePayload {
  query: string;
  searched_at: string;
  provider: string;
  intent?: string;
  status?: string;
  sources: Array<WebSource & {
    source_kind?: string;
    official_domain_match?: boolean;
    fetch_status?: "success" | "not_found" | "blocked" | "unavailable" | "error";
    fetched_at?: string;
    published_at?: string;
    last_crawled_at?: string;
  }>;
  limitations: string[];
}

export interface SkillOperation {
  operationId: string;
  type: string;
  status: string;
  summary: string;
  skillRef?: string;
  provider?: string;
  profile?: string;
  adapterRef?: string;
  adapterVersion?: string;
  errorCode?: string;
  errorId?: string;
  diagnosticCode?: string;
  executionStatus?: string;
  cleanupStatus?: string;
  nextAction?: string;
}

export interface SkillOperationPayload {
  operation_id: string;
  type: string;
  status: string;
  summary: string;
  skill_ref?: string | null;
  provider?: string | null;
  profile?: string | null;
  adapter_ref?: string | null;
  adapter_version?: string | null;
  error_code?: string | null;
  error_id?: string | null;
  diagnostic_code?: string | null;
  execution_status?: string | null;
  cleanup_status?: string | null;
  next_action?: string;
}

export function toWebEvidence(payload: WebEvidencePayload): WebEvidence {
  return {
    query: payload.query,
    searchedAt: payload.searched_at,
    provider: payload.provider,
    intent: payload.intent ?? "general",
    status: payload.status ?? "success",
    sources: Array.isArray(payload.sources) ? payload.sources.map((source) => ({
      id: source.id,
      title: source.title,
      url: source.url,
      sourceKind: source.source_kind ?? source.sourceKind,
      officialDomainMatch: source.official_domain_match ?? source.officialDomainMatch ?? false,
      fetchStatus: source.fetch_status ?? source.fetchStatus,
      fetchedAt: source.fetched_at ?? source.fetchedAt,
      publishedAt: source.published_at ?? source.publishedAt,
      lastCrawledAt: source.last_crawled_at ?? source.lastCrawledAt,
      excerpt: source.excerpt,
    })) : [],
    limitations: Array.isArray(payload.limitations) ? payload.limitations : [],
  };
}

export function toSkillOperation(payload: SkillOperationPayload): SkillOperation {
  return {
    operationId: payload.operation_id,
    type: payload.type,
    status: payload.status,
    summary: payload.summary,
    skillRef: payload.skill_ref ?? undefined,
    provider: payload.provider ?? undefined,
    profile: payload.profile ?? undefined,
    adapterRef: payload.adapter_ref ?? undefined,
    adapterVersion: payload.adapter_version ?? undefined,
    errorCode: payload.error_code ?? undefined,
    errorId: payload.error_id ?? undefined,
    diagnosticCode: payload.diagnostic_code ?? undefined,
    executionStatus: payload.execution_status ?? undefined,
    cleanupStatus: payload.cleanup_status ?? undefined,
    nextAction: payload.next_action ?? undefined,
  };
}

export interface SSEArtifactEvent { type: "artifact"; attachment: Attachment; }
export interface SSEWebEvidenceEvent { type: "web_evidence"; evidence: WebEvidencePayload; }
export interface SSESkillOperationEvent { type: "skill_operation"; operation: SkillOperationPayload; }
export interface SSEFinalMessageEvent {
  type: "final_message";
  message_id: string;
  content: string;
  attachments: Attachment[];
  review?: ReviewInfo;
  web_evidence?: WebEvidencePayload[];
  skill_operations?: SkillOperationPayload[];
}

export interface SSEErrorEvent {
  type: "error";
  message: string;
  error_id?: string;
  error_code?: string;
}

export type SSEEvent =
  | SSETokenEvent
  | SSEToolStartEvent
  | SSEToolArgsEvent
  | SSEToolResultEvent
  | SSEToolEndEvent
  | SSEInterruptEvent
  | SSEDoneEvent
  | SSEThinkingEvent
  | SSETodoUpdateEvent
  | SSEPhaseEvent
  | SSEArtifactEvent
  | SSEWebEvidenceEvent
  | SSESkillOperationEvent
  | SSEFinalMessageEvent
  | SSEErrorEvent;

// ===== 中断数据 =====
export interface InterruptData {
  interrupt_type: string;
  // 订单信息补充中断。
  extracted_data?: Record<string, unknown>;
  missing_fields?: string[];
  validation_error?: string;
  message?: string;
  // 人工审批中断。
  order_data?: Record<string, unknown>;
  tool_name?: string;
  tool_args?: Record<string, unknown>;
}

// ===== 消息类型 =====
export interface ToolCallInfo {
  id: string;
  name: string;
  args: string;
  result?: string;
  status: "running" | "done" | "error";
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  source?: string;
  toolCalls?: ToolCallInfo[];
  attachments?: Attachment[];
  review?: ReviewInfo;
  webEvidence?: WebEvidence[];
  skillOperations?: SkillOperation[];
  status?: "failed";
  errorId?: string;
  errorCode?: string;
  timestamp: number;
}

// ===== TODO 任务列表 =====
export interface TodoItem {
  id: string;
  content: string;
  status: "pending" | "in_progress" | "complete" | "cancelled";
}

export interface TodoState {
  items: TodoItem[];
  visible: boolean;
}

export interface PendingMessage {
  id: string;
  text: string;
}

// ===== 会话历史 =====
export interface Conversation {
  thread_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

// ===== 请求/响应 =====
export interface ChatRequest {
  message: string;
  thread_id: string;
  user_id: string;
  username: string;
}

export interface ResumeRequest {
  thread_id: string;
  resume_data: Record<string, unknown>;
}

// ===== 功能卡片 =====
export interface CapabilityCard {
  icon: string;
  title: string;
  description: string;
  prompt: string;
}
