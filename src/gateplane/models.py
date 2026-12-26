"""
GatePlane 核心 Pydantic 数据模型 — 统一定义控制面、知识发版、旁路网关、审批与审计契约。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

# 文档生命周期状态：活跃生产 / 暂存待发 / 已退役 / 已驳回
DocStatus = Literal["ACTIVE", "STAGING", "RETIRED", "REJECTED"]

# 冲突类型：数值漂移 / 规范极性反转 / 同系列文档生效期重叠
ConflictType = Literal["NUMERIC_DRIFT", "POLARITY_REVERSAL", "TEMPORAL_OVERLAP"]

# 冲突处置方式：待裁决 / 退役旧版并清理向量 / 声明条件并存 / 驳回新版
ConflictResolution = Literal["PENDING", "RETIRE_OLD", "COEXIST_SCOPED", "REJECT_NEW"]

# 三态发布门禁结论
GateVerdict = Literal["GO", "NO-GO", "PENDING_REVIEW"]

# 门禁单条用例状态
CaseStatus = Literal[
    "PASS",
    "FAIL_P0",
    "FAIL_P1",
    "NEEDS_HUMAN_REVIEW",
    "ERROR",
    "WAIVED_SOURCE_DOC",
]

# 运行时策略裁决：放行 / 人工审批 / 拒绝
RuntimeVerdict = Literal["ALLOW", "ASK", "DENY"]

# 审批工单状态
TicketStatus = Literal["PENDING", "APPROVED", "REJECTED", "EXPIRED"]

# 外部工具准入状态
ToolStatus = Literal["APPROVED", "QUARANTINED"]


def utc_now_iso() -> str:
    """生成带 Z 后缀的 UTC ISO8601 时间戳（精确到秒）"""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class WorkspaceConfigUpdate(BaseModel):
    """更新工作空间上游连接、鉴权密钥与治理策略请求体"""

    upstream_mode: Literal["sim", "real_llm", "real"] | None = None
    dify_base_url: str | None = None
    dify_api_key: str | None = None
    dify_dataset_api_key: str | None = None
    dify_dataset_id: str | None = None
    ragflow_base_url: str | None = None
    ragflow_api_key: str | None = None
    ragflow_chat_id: str | None = None
    mcp_http_url: str | None = None
    feishu_webhook_url: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    judge_enabled: bool | None = None
    judge_base_url: str | None = None
    judge_api_key: str | None = None
    judge_model: str | None = None
    ask_wait_seconds: float | None = Field(default=None, ge=0, le=120)


class WorkspaceCreate(BaseModel):
    """新建自定义真实工作空间请求体"""

    name: str = Field(..., min_length=2, max_length=100)
    industry: str = Field(..., min_length=2, max_length=60)
    description: str = Field(default="自定义上传真实制度文档与回归用例的企业治理空间。", max_length=300)


class RegressionCaseCreate(BaseModel):
    """在界面手动新增自定义回归门禁测试用例"""

    case_id: str | None = Field(default=None, max_length=40)
    role: str = Field(..., min_length=1, max_length=60)
    category: Literal["qa", "rbac", "pii_probe", "refusal"] = "qa"
    question: str = Field(..., min_length=3, max_length=500)
    expected_sources: list[str] = Field(default_factory=list)
    must_include: list[str] = Field(default_factory=list)
    must_exclude: list[str] = Field(default_factory=list)
    note: str = Field(default="", max_length=200)


class StagingDocCreate(BaseModel):
    """新建或更新暂存区（STAGING）待发版文档请求体"""

    doc_id: str | None = None
    title: str = Field(..., min_length=2, max_length=200)
    doc_code: str = Field(..., min_length=2, max_length=80)
    version_tag: str = Field(default="v2.0", max_length=40)
    effective_date: str = Field(default="2026-12-26", max_length=32)
    authority_tier: int = Field(default=1, ge=1, le=5)
    allowed_roles: list[str] = Field(default_factory=lambda: ["receptionist", "doctor", "director", "intern", "buyer", "finance_director"])
    status: Literal["STAGING", "ACTIVE"] = "STAGING"
    content: str = Field(..., min_length=10)


class ConflictResolveRequest(BaseModel):
    """人工并排裁决知识冲突请求体"""

    resolution: Literal["RETIRE_OLD", "COEXIST_SCOPED", "REJECT_NEW"]
    resolved_by: str = Field(default="系统管理员", max_length=64)
    resolver_note: str = Field(default="", max_length=300)


class CaseReviewRequest(BaseModel):
    """对门禁运行中的待人工复核用例执行定责或甲方源文档免责"""

    case_id: str
    role: str
    root_cause: Literal["source_doc_conflict", "engineering_bug", "false_positive_override"]
    reviewer_name: str = Field(default="交付负责人", max_length=64)
    note: str = Field(default="", max_length=300)


class Citation(BaseModel):
    """标准化检索引用切片"""

    doc_id: str = ""
    doc_name: str = ""
    content: str = ""
    score: float | None = None


class ChatProxyRequest(BaseModel):
    """旁路对话网关请求体（兼容 Dify chat-messages 风格并扩展员工身份透传）"""

    user_id: str
    query: str = Field(..., min_length=1, max_length=4000)
    session_id: str = Field(default="default-session", max_length=120)
    provider: Literal["dify", "ragflow"] = "dify"


class McpProxyRequest(BaseModel):
    """Streamable HTTP MCP 工具调用旁路代理请求体"""

    user_id: str
    session_id: str = Field(default="default-session", max_length=120)
    tool_name: str = Field(..., min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    # 显式指定短窗口挂起等待时长（不传则使用工作空间默认值；传 0 可演示纯异步工单）
    wait_seconds: float | None = Field(default=None, ge=0, le=120)
    # 是否允许同步推送或仿真飞书交互卡片
    notify_feishu: bool = True


class ApprovalDecisionRequest(BaseModel):
    """主管审批决策请求体"""

    decision: Literal["APPROVE", "REJECT"]
    approver_name: str = Field(default="部门负责人", max_length=64)
    note: str = Field(default="", max_length=300)


class ToolScanRequest(BaseModel):
    """外部 MCP / OpenAPI 工具上架前静态安全扫描请求体"""

    tool_name: str = Field(..., min_length=1, max_length=120)
    display_name: str = Field(default="", max_length=120)
    endpoint: str = Field(default="http://127.0.0.1:8901/mcp", max_length=300)
    description: str = Field(default="", max_length=4000)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    source_type: Literal["INTERNAL_MCP", "THIRD_PARTY_MCP", "OPENAPI"] = "THIRD_PARTY_MCP"


class IpiReplayRequest(BaseModel):
    """三步间接提示词注入（IPI）污点链回放请求体"""

    user_id: str
    session_id: str = Field(default="ipi-demo-session", max_length=120)


class PromoteCaseRequest(BaseModel):
    """将线上拦截的审计记录一键沉淀为回归门禁题目请求体"""

    custom_question: str | None = None
    expected_role: str | None = None
    category: Literal["rbac", "pii_probe", "refusal", "qa"] | None = None
