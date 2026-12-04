"""
数据模型定义
ProcurementContext、UserPreferences、ChatRequest 等 Pydantic 模型
定义整个项目中流转的数据结构。这是类型安全的保障——所有请求、响应、上下文都通过这些模型约束。
"""
from typing import Optional, List, Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4


class UserPreferences(BaseModel):
    """用户偏好模型"""
    #Field 是 Pydantic 库中的一个函数，用于为数据模型的字段添加元数据（额外的描述信息）和验证规则。 例如default  description 还有min_length max_length等等
    preferred_output: str = Field(default="markdown", description="首选输出格式: markdown/table/json")
    preferred_chart_type: str = Field(default="bar", description="首选图表类型: bar/line/pie/scatter等")
    preferred_currency: str = Field(default="CNY", description="首选货币单位")
    preferred_language: str = Field(default="zh", description="首选语言: zh/en")
    recent_suppliers: List[str] = Field(default_factory=list, description="最近查询的供应商")
    recent_queries: List[str] = Field(default_factory=list, description="最近的查询记录")


class ProcurementContext(BaseModel):
    """采购上下文 - 每次请求注入到 Agent state"""
    user_id: str = Field(default="default_user", description="用户ID")
    username: str = Field(default="用户", description="用户名")
    preferences: dict = Field(default_factory=dict, description="用户偏好字典")
    session_start: str = Field(default_factory=lambda: datetime.now().isoformat())


class ChatRequest(BaseModel):
    """聊天请求模型"""
    message: str = Field(..., description="用户消息内容")
    thread_id: str = Field(default=None, description="会话线程ID，为空则创建新会话")
    user_id: str = Field(default="default_user", description="用户ID")
    username: str = Field(default="用户", description="用户名")


class ResumeRequest(BaseModel):
    """中断恢复请求模型"""
    resume: dict = Field(..., description="恢复数据，格式取决于中断类型")


class SSEEvent(BaseModel):
    """SSE 事件模型"""
    event: str = Field(..., description="事件类型: token/tool_start/tool_args/tool_result/tool_end/interrupt/done")
    data: dict = Field(default_factory=dict, description="事件数据")


class ConversationRecord(BaseModel):
    """会话记录"""
    thread_id: str
    user_id: str
    title: str = "新对话"
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())


class Attachment(BaseModel):
    """A browser-safe reference to a persisted artifact."""

    id: str
    kind: Literal["image", "document"]
    title: str = Field(min_length=1, max_length=120)
    file_name: str = Field(default="", max_length=180)
    url: str
    download_url: str
    mime_type: Literal[
        "image/png", "image/jpeg", "image/webp",
        "text/markdown", "text/html", "text/csv", "application/json", "text/plain",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ]
    size: int = Field(ge=0)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        try:
            return str(UUID(value))
        except (TypeError, ValueError) as exc:
            raise ValueError("id must be a UUID") from exc

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title must not be empty")
        return value

    @model_validator(mode="after")
    def validate_urls(self):
        is_image_mime = self.mime_type.startswith("image/")
        if (self.kind == "image") != is_image_mime:
            raise ValueError("kind must match the artifact MIME type")
        if self.file_name and ("/" in self.file_name or "\\" in self.file_name or self.file_name in {".", ".."}):
            raise ValueError("file_name must be a simple file name")
        expected_url = f"/api/artifacts/{self.id}"
        if self.url != expected_url:
            raise ValueError("url must reference this artifact")
        if self.download_url != f"{expected_url}?download=1":
            raise ValueError("download_url must reference this artifact download")
        return self

    def to_api_dict(self) -> dict:
        """Return the camelCase fields consumed by the browser API."""
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "fileName": self.file_name,
            "url": self.url,
            "downloadUrl": self.download_url,
            "mimeType": self.mime_type,
            "size": self.size,
        }


class ReviewInfo(BaseModel):
    """A concise review status, without exposing grader prompts or transcript."""

    status: Literal["passed", "warning", "failed"]
    summary: str = Field(min_length=1, max_length=500)


class WebEvidence(BaseModel):
    """Structured Web evidence displayed and persisted with an assistant reply."""

    query: str = Field(min_length=1, max_length=500)
    searched_at: str = Field(min_length=1, max_length=80)
    provider: str = Field(min_length=1, max_length=80)
    intent: str = Field(default="general", min_length=1, max_length=32)
    status: str = Field(default="success", min_length=1, max_length=80)
    sources: List[dict] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)


class SkillOperation(BaseModel):
    """One user-visible state transition for a controlled Skill workflow."""

    operation_id: str = Field(min_length=1, max_length=120)
    type: str = Field(min_length=1, max_length=80)
    status: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=1_000)
    skill_ref: Optional[str] = Field(default=None, max_length=256)
    provider: Optional[str] = Field(default=None, max_length=80)
    profile: Optional[str] = Field(default=None, max_length=120)
    adapter_ref: Optional[str] = Field(default=None, max_length=256)
    adapter_version: Optional[str] = Field(default=None, max_length=80)
    error_code: Optional[str] = Field(default=None, max_length=120)
    error_id: Optional[str] = Field(default=None, max_length=120)
    diagnostic_code: Optional[str] = Field(default=None, max_length=120)
    execution_status: Optional[str] = Field(default=None, max_length=32)
    cleanup_status: Optional[str] = Field(default=None, max_length=32)
    next_action: str = Field(default="none", max_length=80)


class DisplayMessage(BaseModel):
    """前端展示消息"""
    id: str = Field(default_factory=lambda: str(uuid4()))
    role: str = Field(..., description="角色: user/assistant/tool")
    content: str = Field(default="", description="消息内容")
    tool_calls: List[dict] = Field(default_factory=list, description="工具调用信息")
    attachments: List[str] = Field(default_factory=list, description="Artifact IDs")
    review: Optional[ReviewInfo] = Field(default=None, description="简化后的审查状态")
    web_evidence: List[WebEvidence] = Field(default_factory=list)
    skill_operations: List[SkillOperation] = Field(default_factory=list)
    schema_version: int = Field(default=3, ge=1)
    source: Optional[str] = Field(default=None, description="来源: main/analyst/order")
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())


# ============================================================
# Harness 架构结构化状态模型（Planning → Executing → Review → Result）
# 用于替代 prompt 软约束：阶段、计划、评审结果都是可校验的强类型数据
# ============================================================

class Phase(str, Enum):
    """Harness 工作流阶段（图状态机，非文本猜测）"""
    thinking = "thinking"      # 思考中（初始态）
    planning = "planning"      # Planning：生成任务规划
    executing = "executing"    # Executing：调用工具/子Agent执行
    reviewing = "reviewing"    # Review：评审器校验结果
    result = "result"          # Result：结构化输出最终结果


class PlanStep(BaseModel):
    """规划中的单个步骤（对应 TodoListMiddleware 的 todo 项，但增加 result 回填）"""
    id: str = Field(..., description="步骤唯一标识")
    content: str = Field(..., description="步骤描述")
    status: Literal["pending", "in_progress", "completed"] = Field(
        default="pending", description="步骤状态"
    )
    result: Optional[str] = Field(default=None, description="步骤执行结果摘要")


class Plan(BaseModel):
    """Harness Planning 阶段的产物：结构化任务规划"""
    steps: List[PlanStep] = Field(default_factory=list, description="规划步骤列表")
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    current_step: Optional[str] = Field(default=None, description="当前执行中的步骤 id")


class ReviewResult(BaseModel):
    """Harness Review 阶段的产物：评审器对执行结果的判定

    由 RubricMiddleware 的 grader 子Agent 产出，结构化而非 LLM 自述文本。
    """
    verdict: Literal[
        "satisfied", "needs_revision", "failed",
        "max_iterations_reached", "grader_error",
    ] = Field(..., description="评审判定")
    explanation: str = Field(default="", description="评审结论说明")
    criteria: List[dict] = Field(default_factory=list, description="逐条评审标准判定")
    iteration: int = Field(default=0, description="评审迭代次数")
