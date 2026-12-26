/**
 * GatePlane 前端 API 请求封装（V2）— 统一处理 JSON/Multipart 上传、错误信息提取与类型安全
 */
import type {
  ApprovalTicket,
  AuditRecord,
  AuditVerifyResult,
  ChatProxyResult,
  IpiReplayResult,
  KbConflict,
  KbDocument,
  McpProxyResult,
  OverviewResponse,
  RegressionCaseItem,
  ReleaseRun,
  TaintSnapshot,
  ToolEntry,
  Workspace,
} from "./types";

async function req<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options?.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    let msg = `请求失败 (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) msg = String(errBody.detail);
    } catch {
      // 忽略非 JSON 错误体
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  // 工作空间与态势概览
  listWorkspaces: () => req<Workspace[]>("/api/v1/workspaces"),
  createWorkspace: (body: { name: string; industry: string; description?: string }) =>
    req<Workspace>("/api/v1/workspaces", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getOverview: (wsId: string) => req<OverviewResponse>(`/api/v1/workspaces/${wsId}/overview`),
  updateConfig: (wsId: string, body: Partial<Workspace>) =>
    req<Workspace>(`/api/v1/workspaces/${wsId}/config`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  testConnection: (wsId: string, target: "upstream" | "feishu") =>
    req<{ ok: boolean; target: string; message: string; latency_ms?: number }>(
      `/api/v1/workspaces/${wsId}/test-connection`,
      { method: "POST", body: JSON.stringify({ target }) }
    ),
  resetWorkspace: (wsId: string) =>
    req<{ ok: boolean }>(`/api/v1/workspaces/${wsId}/reset`, { method: "POST" }),

  // 知识发版、真实文件上传、回归题库与冲突仲裁
  getDocuments: (wsId: string) =>
    req<{ documents: KbDocument[]; conflicts: KbConflict[]; release_runs: ReleaseRun[] }>(
      `/api/v1/workspaces/${wsId}/documents`
    ),
  saveStagingDoc: (wsId: string, body: Record<string, unknown>) =>
    req<KbDocument>(`/api/v1/workspaces/${wsId}/documents/staging`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  uploadDocument: async (wsId: string, formData: FormData): Promise<KbDocument> => {
    // FormData 上传不得手动设定 Content-Type，交由浏览器自动生成 boundary
    const res = await fetch(`/api/v1/workspaces/${wsId}/documents/upload`, {
      method: "POST",
      body: formData,
    });
    if (!res.ok) {
      let msg = `文件上传失败 (${res.status})`;
      try {
        const errBody = await res.json();
        if (errBody?.detail) msg = String(errBody.detail);
      } catch {
        // 忽略非 JSON 错误体
      }
      throw new Error(msg);
    }
    return res.json() as Promise<KbDocument>;
  },
  deleteDocument: (wsId: string, docId: string) =>
    req<{ ok: boolean }>(`/api/v1/workspaces/${wsId}/documents/${docId}`, { method: "DELETE" }),
  scanConflicts: (wsId: string) =>
    req<{ conflicts: KbConflict[]; meta: Record<string, unknown> }>(
      `/api/v1/workspaces/${wsId}/conflicts/scan`,
      { method: "POST" }
    ),
  resolveConflict: (wsId: string, conflictId: string, resolution: string, note = "") =>
    req<KbConflict>(`/api/v1/workspaces/${wsId}/conflicts/${conflictId}/resolve`, {
      method: "POST",
      body: JSON.stringify({ resolution, resolved_by: "业务审批主管", resolver_note: note }),
    }),
  listCases: (wsId: string) => req<RegressionCaseItem[]>(`/api/v1/workspaces/${wsId}/cases`),
  createCase: (wsId: string, body: Record<string, unknown>) =>
    req<{ ok: boolean; case_id: string }>(`/api/v1/workspaces/${wsId}/cases`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteCase: (wsId: string, caseId: string, role: string) =>
    req<{ ok: boolean }>(`/api/v1/workspaces/${wsId}/cases/${caseId}/${role}`, {
      method: "DELETE",
    }),
  runGate: (wsId: string) =>
    req<ReleaseRun>(`/api/v1/workspaces/${wsId}/releases/run-gate`, { method: "POST" }),
  reviewCase: (
    wsId: string,
    runId: string,
    body: { case_id: string; role: string; root_cause: string; reviewer_name: string; note: string }
  ) =>
    req<ReleaseRun>(`/api/v1/workspaces/${wsId}/releases/${runId}/review-case`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  publishRelease: (wsId: string, runId: string) =>
    req<{ published: boolean; retired_docs: string[]; published_docs: string[] }>(
      `/api/v1/workspaces/${wsId}/releases/${runId}/publish`,
      { method: "POST" }
    ),

  // 在线演练与旁路代理
  chatProxy: (wsId: string, body: { user_id: string; query: string; session_id: string; provider: "dify" | "ragflow" }) =>
    req<ChatProxyResult>(`/v1/proxy/${wsId}/dify/chat-messages`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  mcpProxy: (
    wsId: string,
    body: {
      user_id: string;
      session_id: string;
      tool_name: string;
      arguments: Record<string, unknown>;
      wait_seconds?: number;
    }
  ) =>
    req<McpProxyResult>(`/v1/proxy/${wsId}/mcp`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  resumeTicket: (wsId: string, ticketId: string) =>
    req<{ idempotent_hit: boolean; ticket: ApprovalTicket; result: Record<string, unknown> }>(
      `/v1/proxy/${wsId}/mcp/resume/${ticketId}`,
      { method: "POST" }
    ),
  replayIpi: (wsId: string, userId: string, sessionId: string) =>
    req<IpiReplayResult>(`/api/v1/workspaces/${wsId}/playground/replay-ipi`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId, session_id: sessionId }),
    }),
  getTaint: (wsId: string, sessionId: string) =>
    req<TaintSnapshot>(`/api/v1/workspaces/${wsId}/sessions/${sessionId}/taint`),

  // 审批中心与外部工具准入
  listApprovals: (wsId: string) => req<ApprovalTicket[]>(`/api/v1/workspaces/${wsId}/approvals`),
  decideApproval: (wsId: string, ticketId: string, decision: "APPROVE" | "REJECT", approverName: string, note: string) =>
    req<{ ticket: ApprovalTicket; live_waiter_woken: boolean }>(
      `/api/v1/workspaces/${wsId}/approvals/${ticketId}/decide`,
      {
        method: "POST",
        body: JSON.stringify({ decision, approver_name: approverName, note }),
      }
    ),
  listTools: (wsId: string) => req<ToolEntry[]>(`/api/v1/workspaces/${wsId}/tools`),
  scanTool: (wsId: string, body: Record<string, unknown>) =>
    req<ToolEntry>(`/api/v1/workspaces/${wsId}/tools/scan`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // 防篡改审计与飞轮
  listAudit: (wsId: string) => req<AuditRecord[]>(`/api/v1/workspaces/${wsId}/audit?limit=120`),
  verifyAudit: (wsId: string) => req<AuditVerifyResult>(`/api/v1/workspaces/${wsId}/audit/verify`),
  simulateTamper: (wsId: string) =>
    req<AuditVerifyResult>(`/api/v1/workspaces/${wsId}/audit/simulate-tamper`, { method: "POST" }),
  promoteCase: (wsId: string, seqId: number) =>
    req<{ ok: boolean; case_id: string; role: string; question: string }>(
      `/api/v1/workspaces/${wsId}/audit/${seqId}/promote-case`,
      { method: "POST", body: JSON.stringify({}) }
    ),
};
