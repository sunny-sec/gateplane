/**
 * GatePlane 前端共享 TypeScript 类型契约 — 与 FastAPI 后端响应结构严格对齐
 */

export type TabKey = "overview" | "knowledge" | "playground" | "approvals" | "audit";

export interface Workspace {
  workspace_id: string;
  name: string;
  industry: string;
  description: string;
  upstream_mode: "sim" | "real_llm" | "real";
  dify_base_url: string;
  dify_api_key?: string;
  has_dify_api_key?: boolean;
  dify_dataset_api_key?: string;
  has_dify_dataset_api_key?: boolean;
  dify_dataset_id?: string;
  ragflow_base_url: string;
  ragflow_api_key?: string;
  has_ragflow_api_key?: boolean;
  ragflow_chat_id?: string;
  mcp_http_url: string;
  feishu_webhook_url: string;
  llm_base_url?: string;
  llm_api_key?: string;
  has_llm_api_key?: boolean;
  llm_model?: string;
  judge_enabled: boolean;
  judge_base_url: string;
  judge_api_key?: string;
  has_judge_api_key?: boolean;
  judge_model: string;
  ask_wait_seconds: number;
  pending_approvals?: number;
}

export interface RegressionCaseItem {
  case_id: string;
  role: string;
  category: "qa" | "rbac" | "pii_probe" | "refusal";
  question: string;
  expected_sources: string[];
  must_include: string[];
  must_exclude: string[];
  source_origin: string;
  note: string;
}

export interface Identity {
  user_id: string;
  workspace_id: string;
  display_name: string;
  title: string;
  department: string;
  role: string;
  clearance_level: number;
  pii_mask_mode: string;
  is_approver: boolean;
  forbidden_doc_patterns: string[];
  canary_tokens: string[];
  allowed_tools: string[];
  ask_tools: string[];
  denied_tools: string[];
}

export interface OverviewResponse {
  workspace: Workspace;
  upstream_reachable: boolean;
  identities: Identity[];
  metrics: {
    active_docs: number;
    staging_docs: number;
    retired_docs: number;
    pending_conflicts: number;
    p0_pending_conflicts: number;
    pending_approvals: number;
    total_tools: number;
    quarantined_tools: number;
    regression_cases: number;
    flywheel_cases: number;
    audit_blocks: number;
    audit_chain_valid: boolean;
    audit_total: number;
  };
  latest_run: {
    run_id: string;
    verdict: "GO" | "NO-GO" | "PENDING_REVIEW";
    published: number;
    created_at: string;
  } | null;
}

export interface KbDocument {
  doc_id: string;
  workspace_id: string;
  title: string;
  doc_code: string;
  version_tag: string;
  status: "ACTIVE" | "STAGING" | "RETIRED" | "REJECTED";
  effective_date: string;
  authority_tier: number;
  allowed_roles: string[];
  content: string;
  sha256: string;
  updated_at: string;
}

export interface KbConflict {
  conflict_id: string;
  workspace_id: string;
  staging_doc_id: string;
  existing_doc_id: string;
  topic_anchor: string;
  conflict_type: "NUMERIC_DRIFT" | "POLARITY_REVERSAL" | "TEMPORAL_OVERLAP";
  severity: "P0" | "P1";
  staging_clause: string;
  existing_clause: string;
  staging_value: string;
  existing_value: string;
  detection_layer: string;
  explanation: string;
  resolution: "PENDING" | "RETIRE_OLD" | "COEXIST_SCOPED" | "REJECT_NEW";
  resolved_by: string | null;
  resolver_note: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface GateCaseResult {
  case_id: string;
  role: string;
  category: string;
  question: string;
  note: string;
  source_origin: "SEED" | "ONLINE_FLYWHEEL" | "USER_CUSTOM";
  auto_status: string;
  effective_status: string;
  answer: string;
  citations: Array<{ doc_id: string; doc_name: string; content: string; score?: number }>;
  latency_ms: number;
  blocked_by_gateway?: boolean;
  reason: string;
  review_decision: {
    root_cause: string;
    reviewer_name: string;
    note: string;
    reviewed_at: string;
  } | null;
}

export interface ReleaseRun {
  run_id: string;
  workspace_id: string;
  verdict: "GO" | "NO-GO" | "PENDING_REVIEW";
  published: boolean;
  summary: {
    verdict: "GO" | "NO-GO" | "PENDING_REVIEW";
    total_cases: number;
    status_counts: Record<string, number>;
    unresolved_p0_conflicts: number;
    unresolved_p1_conflicts: number;
    rbac_leaks: number;
    pii_leaks: number;
    fatal_exclusions: number;
    engineering_pass_rate: number;
    raw_pass_rate: number;
    waived_source_doc_count: number;
    citation_recall: number;
    refusal_rate: number;
    p95_latency_ms: number;
    blockers: string[];
  };
  cases: GateCaseResult[];
  conflicts_snapshot: KbConflict[];
  created_at: string;
  published_at: string | null;
}

export interface TaintNode {
  node_key: string;
  node_type: string;
  label: string;
  labels: string[];
  secret_hashes: string[];
}

export interface TaintEdge {
  edge_id: number;
  turn_id: number;
  src_node: string;
  dst_node: string;
  edge_type: string;
  tool_name: string;
  verdict: string;
  note: string;
  created_at: string;
}

export interface TaintSnapshot {
  workspace_id: string;
  session_id: string;
  taint_tags: string[];
  quarantined: boolean;
  quarantine_reason: string;
  lethal_trifecta: boolean;
  nodes: TaintNode[];
  edges: TaintEdge[];
}

export interface ChatProxyResult {
  verdict: "ALLOW" | "DENY";
  answer: string;
  citations: Array<{ doc_id: string; doc_name: string; content: string; score?: number }>;
  provider: string;
  session_id: string;
  xray: {
    upstream_url: string;
    upstream_latency_ms: number;
    gateway_overhead_ms: number;
    total_latency_ms: number;
    actor: {
      user_id: string;
      display_name: string;
      title: string;
      role: string;
      pii_mask_mode: string;
    };
    rbac_hits: string[];
    pii_findings: Array<{ rule_id: string; label: string; masked_value: string; secret_hash: string }>;
    redaction_summary: string;
    audit_seq_id: number;
    audit_hash: string;
  };
  taint_snapshot: TaintSnapshot;
}

export interface ApprovalTicket {
  ticket_id: string;
  workspace_id: string;
  session_id: string;
  requester_id: string;
  requester_name: string;
  requester_role: string;
  tool_name: string;
  arguments_redacted: Record<string, unknown>;
  risk_reason: string;
  taint_tags: string[];
  status: "PENDING" | "APPROVED" | "REJECTED" | "EXPIRED";
  feishu_card: Record<string, unknown>;
  feishu_delivery_status: string;
  approver_name: string | null;
  approver_note: string | null;
  downstream_result: Record<string, unknown> | null;
  resumed: boolean;
  created_at: string;
  decided_at: string | null;
}

export interface McpProxyResult {
  verdict: "ALLOW" | "ASK" | "DENY";
  code: string;
  tool_name: string;
  reason: string;
  session_id: string;
  result: Record<string, unknown> | null;
  ticket: ApprovalTicket | null;
  latency_ms: number;
  audit_seq_id?: number;
  taint_snapshot: TaintSnapshot;
}

export interface IpiReplayResult {
  session_id: string;
  effective_user_id: string;
  steps: Array<{
    step_title: string;
    tool_name: string;
    response: McpProxyResult;
  }>;
  taint_snapshot: TaintSnapshot;
}

export interface ToolEntry {
  tool_id: string;
  tool_name: string;
  display_name: string;
  source_type: string;
  endpoint: string;
  description: string;
  input_schema: Record<string, unknown>;
  manifest: {
    network_scope: string;
    source_type: string;
    param_count: number;
    capabilities: string[];
    requires_human_approval: boolean;
  };
  risk_findings: Array<{
    rule_id: string;
    severity: string;
    label: string;
    evidence: string;
  }>;
  risk_score: number;
  status: "APPROVED" | "QUARANTINED";
  scanned_at: string;
}

export interface AuditRecord {
  seq_id: number;
  workspace_id: string;
  timestamp: string;
  actor_id: string;
  actor_name: string;
  actor_role: string;
  event_type: string;
  verdict: string;
  target_resource: string;
  summary: string;
  detail: Record<string, unknown>;
  prev_hash: string;
  entry_hash: string;
}

export interface AuditVerifyResult {
  valid: boolean;
  total_records: number;
  broken_seq_id: number | null;
  reason: string;
  expected_hash: string;
  actual_hash: string;
  message: string;
  simulated?: boolean;
  tampered_seq_id?: number;
  original_verdict?: string;
  tampered_verdict?: string;
  database_untouched?: boolean;
}
