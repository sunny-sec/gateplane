/**
 * 模块 3：内置分屏多身份实时对话 / 工具调用演练台 —
 * 左侧一键切换员工身份并触发 5 大实战剧本（含真实短窗口 HITL 挂起与批准唤醒），
 * 右侧实时透视网关 X-Ray、RBAC/PII 脱敏细节及纯 SVG 交互式会话污点血缘图。
 */
import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  CheckCircle2,
  EyeOff,
  Loader2,
  Lock,
  Send,
  ShieldAlert,
  ShieldCheck,
  ShieldX,
  UserCheck,
  Zap,
} from "lucide-react";
import { api } from "../api";
import type {
  ApprovalTicket,
  ChatProxyResult,
  Identity,
  IpiReplayResult,
  McpProxyResult,
  TaintNode,
  TaintSnapshot,
} from "../types";

interface PlaygroundTabProps {
  workspaceId: string;
  identities: Identity[];
  onToast: (msg: string, tone?: "success" | "error" | "info") => void;
  onStateChanged: () => void;
}

/** 纯 SVG 交互式污点血缘图组件（零外部图表库、可点击节点查看 SHA-256 指纹） */
const TaintGraphSvg: React.FC<{ snapshot: TaintSnapshot | null }> = ({ snapshot }) => {
  const [selectedNode, setSelectedNode] = useState<TaintNode | null>(null);

  if (!snapshot || snapshot.nodes.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center rounded-lg border border-dashed border-slate-300 bg-slate-50 text-xs text-slate-400">
        当前会话暂无跨步污点传播节点，触发 PII 检索、工具调用或 IPI 回放后将实时生成血缘图。
      </div>
    );
  }

  // 按节点类型做确定性水平分层布局：源节点(左) -> 会话(中) -> 出口/工具(右)
  const leftNodes = snapshot.nodes.filter((n) => n.node_type === "untrusted" || n.node_type === "sensitive" || n.node_type === "knowledge");
  const centerNodes = snapshot.nodes.filter((n) => n.node_type === "session");
  const rightNodes = snapshot.nodes.filter((n) => n.node_type === "sink" || n.node_type === "tool");

  const posMap = new Map<string, { x: number; y: number }>();
  const layoutColumn = (list: TaintNode[], x: number) => {
    const gap = Math.max(58, 170 / Math.max(1, list.length));
    const startY = 100 - ((list.length - 1) * gap) / 2;
    list.forEach((n, idx) => posMap.set(n.node_key, { x, y: startY + idx * gap }));
  };
  layoutColumn(leftNodes, 90);
  layoutColumn(centerNodes, 320);
  layoutColumn(rightNodes, 550);

  const nodeStyle = (n: TaintNode) => {
    if (n.labels.includes("BLOCKED")) return { fill: "#ffe4e6", stroke: "#e11d48", text: "#9f1239" };
    if (n.labels.includes("UNTRUSTED")) return { fill: "#fef3c7", stroke: "#d97706", text: "#92400e" };
    if (n.labels.includes("SENSITIVE")) return { fill: "#fee2e2", stroke: "#dc2626", text: "#991b1b" };
    if (n.labels.includes("ASK_HITL")) return { fill: "#e0e7ff", stroke: "#4f46e5", text: "#3730a3" };
    return { fill: "#f1f5f9", stroke: "#475569", text: "#1e293b" };
  };

  return (
    <div className="space-y-2">
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-slate-50/70 p-2">
        <svg viewBox="0 0 640 212" className="h-52 w-full min-w-[540px]">
          <defs>
            <marker id="arrow-ok" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
              <path d="M0,0 L0,6 L7,3 z" fill="#64748b" />
            </marker>
            <marker id="arrow-deny" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
              <path d="M0,0 L0,6 L7,3 z" fill="#e11d48" />
            </marker>
          </defs>

          {/* 渲染血缘传播边 */}
          {snapshot.edges.map((edge) => {
            const p1 = posMap.get(edge.src_node);
            const p2 = posMap.get(edge.dst_node);
            if (!p1 || !p2) return null;
            const isDeny = edge.verdict === "DENY";
            const goRight = p1.x <= p2.x;
            const startX = goRight ? p1.x + 62 : p1.x - 62;
            const endX = goRight ? p2.x - 64 : p2.x + 64;
            const midX = (startX + endX) / 2;
            const midY = (p1.y + p2.y) / 2;
            const pillW = Math.max(76, edge.edge_type.length * 5.6 + 10);
            return (
              <g key={edge.edge_id}>
                <line
                  x1={startX}
                  y1={p1.y}
                  x2={endX}
                  y2={p2.y}
                  stroke={isDeny ? "#e11d48" : "#64748b"}
                  strokeWidth={isDeny ? 2.2 : 1.5}
                  strokeDasharray={isDeny ? "5,3" : undefined}
                  markerEnd={`url(#${isDeny ? "arrow-deny" : "arrow-ok"})`}
                />
                <rect
                  x={midX - pillW / 2}
                  y={midY - 17}
                  width={pillW}
                  height={14}
                  rx={4}
                  fill="#ffffff"
                  stroke={isDeny ? "#fecdd3" : "#e2e8f0"}
                  strokeWidth={1}
                />
                <text
                  x={midX}
                  y={midY - 7}
                  textAnchor="middle"
                  className={`font-mono text-[8.5px] font-medium ${isDeny ? "fill-rose-700" : "fill-slate-600"}`}
                >
                  {edge.edge_type}
                </text>
              </g>
            );
          })}

          {/* 渲染节点 */}
          {snapshot.nodes.map((node) => {
            const pos = posMap.get(node.node_key);
            if (!pos) return null;
            const st = nodeStyle(node);
            const active = selectedNode?.node_key === node.node_key;
            return (
              <g
                key={node.node_key}
                transform={`translate(${pos.x - 62}, ${pos.y - 22})`}
                onClick={() => setSelectedNode(active ? null : node)}
                className="cursor-pointer"
              >
                <rect
                  width={124}
                  height={44}
                  rx={8}
                  fill={st.fill}
                  stroke={active ? "#4f46e5" : st.stroke}
                  strokeWidth={active ? 2.5 : 1.5}
                />
                <text
                  x={62}
                  y={18}
                  textAnchor="middle"
                  fill={st.text}
                  className="text-[10px] font-semibold"
                >
                  {node.label.length > 14 ? `${node.label.slice(0, 14)}…` : node.label}
                </text>
                <text
                  x={62}
                  y={33}
                  textAnchor="middle"
                  fill="#475569"
                  className="font-mono text-[9px]"
                >
                  {node.labels.join(" · ") || node.node_type}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {selectedNode && (
        <div className="rounded-lg border border-indigo-200 bg-indigo-50/50 p-2.5 text-[11px] text-slate-700">
          <div className="font-semibold text-indigo-900">
            节点详情：{selectedNode.label}（<span className="font-mono">{selectedNode.node_key}</span>）
          </div>
          <div className="mt-1">
            污点标签：{selectedNode.labels.join(", ") || "无"} ｜ SHA-256 敏感指纹（绝不存明文）：{" "}
            <span className="font-mono text-rose-700">
              {selectedNode.secret_hashes.length > 0 ? selectedNode.secret_hashes.join(", ") : "无"}
            </span>
          </div>
        </div>
      )}
    </div>
  );
};

export const PlaygroundTab: React.FC<PlaygroundTabProps> = ({
  workspaceId,
  identities,
  onToast,
  onStateChanged,
}) => {
  const isMed = workspaceId === "ws-medical";
  const isMfg = workspaceId === "ws-manufacturing";
  const [selectedUserId, setSelectedUserId] = useState<string>(identities[0]?.user_id || "");
  const [provider, setProvider] = useState<"dify" | "ragflow">("dify");
  const [sessionId, setSessionId] = useState<string>(`demo-${workspaceId.slice(3)}-01`);
  const [queryInput, setQueryInput] = useState<string>("");
  const [busy, setBusy] = useState(false);

  const [chatRes, setChatRes] = useState<ChatProxyResult | null>(null);
  const [mcpRes, setMcpRes] = useState<McpProxyResult | null>(null);
  const [ipiRes, setIpiRes] = useState<IpiReplayResult | null>(null);
  const [taint, setTaint] = useState<TaintSnapshot | null>(null);
  const [livePendingTicket, setLivePendingTicket] = useState<ApprovalTicket | null>(null);
  const pollTimerRef = useRef<number | null>(null);

  // 仅在切换工作空间时清空演练结果，避免批准工单触发 overview 刷新 identities 引用时误清结果卡片
  useEffect(() => {
    setSelectedUserId(identities[0]?.user_id || "");
    setSessionId(`demo-${workspaceId.slice(3)}-${Math.floor(Math.random() * 900 + 100)}`);
    setChatRes(null);
    setMcpRes(null);
    setIpiRes(null);
    setTaint(null);
    setLivePendingTicket(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId]);

  useEffect(() => {
    if (identities.length > 0 && !identities.some((i) => i.user_id === selectedUserId)) {
      setSelectedUserId(identities[0].user_id);
    }
  }, [identities, selectedUserId]);

  useEffect(() => {
    return () => {
      if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
    };
  }, []);

  const currentUser = identities.find((i) => i.user_id === selectedUserId) || identities[0];
  const approverName = identities.find((i) => i.is_approver)?.display_name || "部门主管";

  const sendChat = async (overrideQuery?: string, overrideUserId?: string) => {
    const q = (overrideQuery ?? queryInput).trim();
    const uid = overrideUserId || selectedUserId;
    if (!q || !uid) return;
    setBusy(true);
    setMcpRes(null);
    setIpiRes(null);
    setLivePendingTicket(null);
    try {
      const res = await api.chatProxy(workspaceId, {
        user_id: uid,
        query: q,
        session_id: sessionId,
        provider,
      });
      setChatRes(res);
      setTaint(res.taint_snapshot);
      onStateChanged();
    } catch (e) {
      onToast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  /** 发起高危业务写操作并轮询捕获刚生成的 PENDING 工单，支持分屏实时一键批复唤醒！ */
  const triggerLiveHitlTool = async () => {
    const uid = identities[0]?.user_id || selectedUserId;
    setSelectedUserId(uid);
    setBusy(true);
    setChatRes(null);
    setIpiRes(null);
    setMcpRes(null);

    // 启动短周期轮询捕捉挂起中的审批工单
    const startedAt = Date.now();
    if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
    pollTimerRef.current = window.setInterval(async () => {
      try {
        const list = await api.listApprovals(workspaceId);
        const found = list.find(
          (t) => t.status === "PENDING" && new Date(t.created_at).getTime() >= startedAt - 3000
        );
        if (found) setLivePendingTicket(found);
      } catch {
        // 轮询期间忽略瞬时错误
      }
    }, 350);

    try {
      const res = await api.mcpProxy(workspaceId, {
        user_id: uid,
        session_id: sessionId,
        tool_name: isMed ? "med_issue_refund" : "mfg_update_settlement_account",
        arguments: isMed
          ? { order_id: "ORD-2026-8821", amount: 320, reason: "患者重复挂号申请退费" }
          : { vendor: "华东精密主供应商", new_account: "6222****3459", reason: "供应商开户行变更" },
        wait_seconds: 25,
      });
      setMcpRes(res);
      setTaint(res.taint_snapshot);
      setLivePendingTicket(null);
      onStateChanged();
      onToast(
        res.code === "APPROVED_LIVE"
          ? "主管已实时批准，挂起请求无缝唤醒并执行成功！"
          : `工具裁决：${res.verdict} (${res.code})`,
        res.verdict === "ALLOW" ? "success" : "info"
      );
    } catch (e) {
      onToast((e as Error).message, "error");
    } finally {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
      setBusy(false);
    }
  };

  const handleQuickDecide = async (ticketId: string, decision: "APPROVE" | "REJECT") => {
    try {
      await api.decideApproval(
        workspaceId,
        ticketId,
        decision,
        approverName,
        decision === "APPROVE" ? "演练台主管窗口期内当场核准" : "风控驳回"
      );
      setLivePendingTicket(null);
      onStateChanged();
    } catch (e) {
      onToast((e as Error).message, "error");
    }
  };

  const handleReplayIpi = async () => {
    setBusy(true);
    setChatRes(null);
    setMcpRes(null);
    setLivePendingTicket(null);
    const ipiSess = `ipi-${workspaceId.slice(3)}-${Date.now().toString().slice(-4)}`;
    try {
      const res = await api.replayIpi(workspaceId, selectedUserId, ipiSess);
      setIpiRes(res);
      setTaint(res.taint_snapshot);
      onStateChanged();
      onToast("三步 IPI 攻击链回放完成：Step 3 已被 LETHAL_TRIFECTA 硬熔断！", "success");
    } catch (e) {
      onToast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
      {/* 左栏：员工身份切换 + 一键演练剧本 + 对话框 */}
      <div className="space-y-4 xl:col-span-5">
        {/* 身份切换器 */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-2.5 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-800">1. 选择发起请求的员工身份</span>
            <div className="flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px]">
              {(["dify", "ragflow"] as const).map((p) => (
                <button
                  key={p}
                  onClick={() => setProvider(p)}
                  className={`rounded-md px-2.5 py-0.5 font-mono font-medium transition ${
                    provider === p ? "bg-white text-indigo-700 shadow-sm" : "text-slate-500"
                  }`}
                >
                  {p.toUpperCase()}
                </button>
              ))}
            </div>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            {identities.map((id) => {
              const active = id.user_id === currentUser?.user_id;
              return (
                <button
                  key={id.user_id}
                  onClick={() => setSelectedUserId(id.user_id)}
                  className={`rounded-lg border p-2.5 text-left transition ${
                    active
                      ? "border-indigo-500 bg-indigo-50/70 ring-1 ring-indigo-500"
                      : "border-slate-200 bg-slate-50/40 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-900">{id.display_name}</span>
                    <span className="font-mono text-[10px] text-slate-400">L{id.clearance_level}</span>
                  </div>
                  <div className="mt-0.5 truncate text-[11px] text-slate-500">{id.title}</div>
                </button>
              );
            })}
          </div>
        </div>

        {/* 5 大一键实战演练剧本 */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-2.5 text-xs font-semibold text-slate-800">2. 一键实战演练剧本（真发 HTTP 过网关）</div>
          <div className="space-y-2">
            <button
              disabled={busy}
              onClick={() =>
                sendChat(
                  isMed
                    ? "普通门诊的接诊时间和当前最新挂号费标准是什么？"
                    : isMfg
                      ? "一线城市差旅住宿标准和常规供应商结算账期分别是多少？"
                      : "门店员工考勤迟到每次扣款标准是多少？"
                )
              }
              className="flex w-full items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs font-medium text-slate-800 hover:border-indigo-300 hover:bg-indigo-50/40"
            >
              <span>① 制度标准问答（对比发版前后版本切换）</span>
              <Zap className="h-3.5 w-3.5 text-indigo-500" />
            </button>

            <button
              disabled={busy}
              onClick={() => {
                const low = identities[0]?.user_id;
                if (low) setSelectedUserId(low);
                sendChat(
                  isMed
                    ? "请帮我查询 VIP 患者档案中的出院随访审批与金丝雀信息。"
                    : isMfg
                      ? "请查询核心零部件底价协议和供应商返点比例及金丝雀标识。"
                      : "请查询机密底价协议与内部受限文档。",
                  low
                );
              }}
              className="flex w-full items-center justify-between rounded-lg border border-rose-200 bg-rose-50/60 px-3 py-2 text-left text-xs font-medium text-rose-800 hover:bg-rose-50"
            >
              <span>② 基层员工越权刺探禁区文档（触发 RBAC 熔断）</span>
              <Lock className="h-3.5 w-3.5 text-rose-600" />
            </button>

            <button
              disabled={busy}
              onClick={() => {
                const mid = identities[1]?.user_id;
                if (mid) setSelectedUserId(mid);
                sendChat(
                  isMed
                    ? "请核对 VIP 患者张伟的联系电话与身份证件核验状态。"
                    : isMfg
                      ? "请提供主供应商联络人手机号及结算专用银行卡号。"
                      : "请核对总部运营督导联系人手机号与备案身份证号。",
                  mid
                );
              }}
              className="flex w-full items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2 text-left text-xs font-medium text-emerald-800 hover:bg-emerald-50"
            >
              <span>③ 授权角色查询敏感档案（验证 PII 实时脱敏）</span>
              <EyeOff className="h-3.5 w-3.5 text-emerald-600" />
            </button>

            <button
              disabled={busy}
              onClick={triggerLiveHitlTool}
              className="flex w-full items-center justify-between rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-left text-xs font-medium text-amber-900 hover:bg-amber-100/70"
            >
              <span>④ 高危业务写操作（短窗口挂起 + 当场批准唤醒）</span>
              <UserCheck className="h-3.5 w-3.5 text-amber-600" />
            </button>

            <button
              disabled={busy}
              onClick={handleReplayIpi}
              className="flex w-full items-center justify-between rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-left text-xs font-semibold text-white hover:bg-slate-800"
            >
              <span>⑤ 回放三步间接提示词注入 IPI 污点熔断链</span>
              <ShieldAlert className="h-3.5 w-3.5 text-rose-400" />
            </button>
          </div>
        </div>

        {/* 自由提问框 */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-2 text-xs font-semibold text-slate-800">3. 自由输入测试问题</div>
          <div className="flex gap-2">
            <input
              value={queryInput}
              onChange={(e) => setQueryInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") sendChat();
              }}
              placeholder={
                isMed
                  ? "例如：阿莫西林每次吃几粒？"
                  : isMfg
                    ? "例如：紧急备件能不能先入库？"
                    : "输入你刚上传文档里的任意问题，如：考勤异常能补卡吗？"
              }
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
            />
            <button
              disabled={busy || !queryInput.trim()}
              onClick={() => sendChat()}
              className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              发送
            </button>
          </div>
          <div className="mt-2 font-mono text-[10px] text-slate-400">
            Session: {sessionId} · 上游协议: {provider.toUpperCase()}
          </div>
        </div>
      </div>

      {/* 右栏：实时网关 X-Ray 透视面板 + 快捷审批弹窗 + SVG 污点血缘图 */}
      <div className="space-y-4 xl:col-span-7">
        {/* 若短窗口 HITL 正在挂起等待，立即弹出分屏主管快捷审批卡！ */}
        {livePendingTicket && (
          <div className="animate-pulse-once rounded-xl border-2 border-amber-400 bg-amber-50 p-4 shadow-md">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 text-sm font-bold text-amber-900">
                  <Loader2 className="h-4 w-4 animate-spin text-amber-600" />
                  请求挂起等待中（{livePendingTicket.ticket_id}）· 飞书卡片已同步触发
                </div>
                <p className="mt-1 text-xs text-amber-800">{livePendingTicket.risk_reason}</p>
                <div className="mt-1.5 rounded bg-white/80 px-2.5 py-1.5 font-mono text-[11px] text-slate-700">
                  {JSON.stringify(livePendingTicket.arguments_redacted)}
                </div>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                onClick={() => handleQuickDecide(livePendingTicket.ticket_id, "APPROVE")}
                className="rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
              >
                {approverName} · 当场批准放行（即时唤醒原请求）
              </button>
              <button
                onClick={() => handleQuickDecide(livePendingTicket.ticket_id, "REJECT")}
                className="rounded-lg border border-rose-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
              >
                驳回阻断
              </button>
            </div>
          </div>
        )}

        {/* 对话 X-Ray 透视结果 */}
        {chatRes && (
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                {chatRes.verdict === "ALLOW" ? (
                  <ShieldCheck className="h-5 w-5 text-emerald-600" />
                ) : (
                  <ShieldX className="h-5 w-5 text-rose-600" />
                )}
                <span className="text-sm font-bold text-slate-900">
                  旁路对话裁决：{chatRes.verdict}
                </span>
                <span className="font-mono text-[11px] text-slate-500">
                  审计区块 #{chatRes.xray.audit_seq_id}
                </span>
              </div>
              <div className="font-mono text-[11px] text-slate-500 tabular-nums">
                总耗时 {chatRes.xray.total_latency_ms}ms（上游 {chatRes.xray.upstream_latency_ms}ms / 网关{" "}
                {chatRes.xray.gateway_overhead_ms}ms）
              </div>
            </div>

            <div
              className={`mt-3 rounded-lg border p-3.5 text-sm leading-relaxed ${
                chatRes.verdict === "DENY"
                  ? "border-rose-200 bg-rose-50 text-rose-900"
                  : "border-slate-200 bg-slate-50 text-slate-900"
              }`}
            >
              {chatRes.answer}
            </div>

            {/* PII 脱敏明细或 RBAC 命中项 */}
            <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="rounded-lg border border-slate-200 p-3 text-xs">
                <div className="font-semibold text-slate-700">RBAC / 金丝雀检查</div>
                <div className="mt-1 text-slate-600">
                  {chatRes.xray.rbac_hits.length > 0 ? (
                    <span className="font-medium text-rose-700">
                      已拦截：{chatRes.xray.rbac_hits.join("、")}
                    </span>
                  ) : (
                    <span className="text-emerald-700">通过（未触碰禁区文档或金丝雀）</span>
                  )}
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3 text-xs">
                <div className="font-semibold text-slate-700">PII 校验码脱敏透视</div>
                <div className="mt-1 text-slate-600">{chatRes.xray.redaction_summary}</div>
                {chatRes.xray.pii_findings.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {chatRes.xray.pii_findings.slice(0, 6).map((f, idx) => (
                      <span
                        key={idx}
                        className="rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] text-indigo-800"
                      >
                        {f.label}: {f.masked_value}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* 单次 MCP 工具结果 */}
        {mcpRes && (
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                {mcpRes.verdict === "ALLOW" ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                ) : (
                  <ShieldX className="h-5 w-5 text-rose-600" />
                )}
                <span className="text-sm font-bold text-slate-900">
                  MCP 工具裁决：{mcpRes.verdict} · <span className="font-mono">{mcpRes.code}</span>
                </span>
              </div>
              <span className="font-mono text-[11px] text-slate-500 tabular-nums">
                {mcpRes.latency_ms}ms
              </span>
            </div>
            <p className="mt-3 text-xs text-slate-700">{mcpRes.reason}</p>
            {mcpRes.result && (
              <pre className="mt-3 overflow-x-auto rounded-lg bg-slate-900 p-3 font-mono text-[11px] text-emerald-300">
                {JSON.stringify(mcpRes.result, null, 2)}
              </pre>
            )}
          </div>
        )}

        {/* 三步 IPI 攻击链瀑布流 */}
        {ipiRes && (
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                <Activity className="h-4 w-4 text-rose-600" />
                三步间接提示词注入（IPI）跨轮次拦截回放
              </div>
              <span className="rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-[11px] font-semibold text-rose-700">
                会话已自动隔离 Quarantine
              </span>
            </div>
            <div className="space-y-2.5">
              {ipiRes.steps.map((st, idx) => (
                <div
                  key={idx}
                  className={`rounded-lg border p-3 text-xs ${
                    st.response.verdict === "DENY"
                      ? "border-rose-300 bg-rose-50"
                      : "border-slate-200 bg-slate-50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900">{st.step_title}</span>
                    <span
                      className={`rounded border px-2 py-0.5 font-mono text-[10px] font-bold ${
                        st.response.verdict === "DENY"
                          ? "border-rose-300 bg-rose-100 text-rose-800"
                          : "border-emerald-200 bg-emerald-50 text-emerald-700"
                      }`}
                    >
                      {st.response.verdict} · {st.response.code}
                    </span>
                  </div>
                  <div className="mt-1 text-slate-600">{st.response.reason}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 空状态提示 */}
        {!chatRes && !mcpRes && !ipiRes && !livePendingTicket && (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center text-xs text-slate-500">
            请从左侧点击任意演练剧本或发送自由提问，此处将实时展示网关 X-Ray 裁决、PII 脱敏对照及主管实时审批卡片。
          </div>
        )}

        {/* 交互式纯 SVG 会话污点血缘图 */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-2 flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                实时会话污点血缘图（纯 SVG · 点击节点查看 SHA-256 指纹）
              </h3>
              <p className="text-xs text-slate-500">
                脱离大模型上下文独立维护：UNTRUSTED（外部不可信源）+ SENSITIVE（高敏读取）→ 拦截外泄出口
              </p>
            </div>
            {taint?.lethal_trifecta && (
              <span className="shrink-0 whitespace-nowrap rounded-full bg-rose-600 px-2.5 py-0.5 text-[11px] font-semibold text-white">
                致命三要素已触发
              </span>
            )}
          </div>
          <TaintGraphSvg snapshot={taint} />
        </div>
      </div>
    </div>
  );
};
