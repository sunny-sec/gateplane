/**
 * 模块 1：全局治理态势与上游拓扑总览页 —
 * 展示零侵入旁路架构拓扑、核心治理指标、员工身份权限矩阵与面试 3 分钟演示向导。
 */
import React from "react";
import {
  ArrowRight,
  CheckCircle2,
  Database,
  GitBranch,
  Lock,
  Play,
  RefreshCw,
  ScrollText,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
} from "lucide-react";
import type { OverviewResponse, TabKey } from "../types";

interface OverviewTabProps {
  overview: OverviewResponse | null;
  loading: boolean;
  onNavigate: (tab: TabKey) => void;
  onRefresh: () => void;
}

export const OverviewTab: React.FC<OverviewTabProps> = ({
  overview,
  loading,
  onNavigate,
  onRefresh,
}) => {
  if (loading && !overview) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-slate-500">
        正在加载工作空间治理态势...
      </div>
    );
  }
  if (!overview) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
        未能获取工作空间概览数据，请确认 GatePlane 后端服务正常运行。
      </div>
    );
  }

  const { workspace, upstream_reachable, metrics, identities, latest_run } = overview;

  return (
    <div className="space-y-6">
      {/* 顶部工作空间背景与快捷刷新 */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-slate-900">{workspace.name}</h2>
          <p className="mt-1 text-sm text-slate-600">{workspace.description}</p>
        </div>
        <button
          onClick={onRefresh}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-sm transition hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          刷新态势
        </button>
      </div>

      {/* 4 张高信噪比治理 KPI 卡片 */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>知识库文档（活跃 / 暂存 / 退役）</span>
            <Database className="h-4 w-4 text-indigo-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-bold text-slate-900">{metrics.active_docs}</span>
            <span className="text-xs text-amber-600">暂存 {metrics.staging_docs}</span>
            <span className="text-xs text-slate-400">退役 {metrics.retired_docs}</span>
          </div>
          <div className="mt-2 text-xs text-slate-500">
            {metrics.p0_pending_conflicts > 0 ? (
              <span className="font-medium text-rose-600">
                {metrics.p0_pending_conflicts} 处 P0 冲突待裁决
              </span>
            ) : (
              <span className="text-emerald-600">暂无阻塞性 P0 冲突</span>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>高危工具审批与准入防护</span>
            <ShieldAlert className="h-4 w-4 text-amber-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-bold text-slate-900">{metrics.pending_approvals}</span>
            <span className="text-xs text-slate-500">待批工单</span>
          </div>
          <div className="mt-2 text-xs text-slate-500">
            工具表 {metrics.total_tools} 项，已隔离投毒{" "}
            <span className="font-semibold text-rose-600">{metrics.quarantined_tools}</span> 项
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>回归题库与在线飞轮沉淀</span>
            <GitBranch className="h-4 w-4 text-indigo-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-bold text-slate-900">{metrics.regression_cases}</span>
            <span className="text-xs text-indigo-600">飞轮新增 {metrics.flywheel_cases}</span>
          </div>
          <div className="mt-2 text-xs text-slate-500">
            最近门禁：
            {latest_run ? (
              <span
                className={
                  latest_run.verdict === "GO"
                    ? "font-semibold text-emerald-700"
                    : latest_run.verdict === "PENDING_REVIEW"
                      ? "font-semibold text-amber-700"
                      : "font-semibold text-rose-700"
                }
              >
                {latest_run.verdict} {latest_run.published ? "(已发版)" : ""}
              </span>
            ) : (
              "尚未运行"
            )}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>SHA-256 防篡改审计账本</span>
            <ScrollText className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-bold text-slate-900">{metrics.audit_total}</span>
            <span className="text-xs text-slate-500">条链式区块</span>
          </div>
          <div className="mt-2 flex items-center gap-1 text-xs">
            {metrics.audit_chain_valid ? (
              <>
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                <span className="font-medium text-emerald-700">全链验签完整</span>
              </>
            ) : (
              <span className="font-medium text-rose-600">检测到哈希链断裂</span>
            )}
            <span className="text-slate-400">· 拦截 {metrics.audit_blocks} 次</span>
          </div>
        </div>
      </div>

      {/* 零侵入旁路治理拓扑图 */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              零侵入旁路治理拓扑（拒绝二开 Fork 上游源码）
            </h3>
            <p className="text-xs text-slate-500">
              所有对话检索与工具调用均真实穿透 GatePlane 网关后转发至独立上游 HTTP 服务
            </p>
          </div>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
              upstream_reachable
                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                : "border-rose-200 bg-rose-50 text-rose-700"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                upstream_reachable ? "bg-emerald-500" : "bg-rose-500"
              }`}
            />
            {workspace.upstream_mode === "sim" ? "协议仿真上游" : "真实内网上游"}{" "}
            {upstream_reachable ? "在线" : "离线"}
          </span>
        </div>

        <div className="grid grid-cols-1 items-center gap-4 lg:grid-cols-11">
          {/* 左：业务端 */}
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5 lg:col-span-3">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
              <Lock className="h-4 w-4 text-slate-500" />
              业务调用方与员工身份
            </div>
            <p className="mt-1.5 text-xs text-slate-500">
              Web 门户 / 飞书机器人 / 企业 Agent 携带员工身份 user_id 发起问答与工具请求
            </p>
          </div>

          <div className="hidden justify-center lg:col-span-1 lg:flex">
            <ArrowRight className="h-5 w-5 text-slate-400" />
          </div>

          {/* 中：GatePlane 控制面 */}
          <div className="rounded-lg border-2 border-indigo-500/80 bg-indigo-50/60 p-4 lg:col-span-3">
            <div className="flex items-center gap-2 text-xs font-bold text-indigo-800">
              <ShieldCheck className="h-4 w-4 text-indigo-600" />
              GatePlane 旁路控制面 (:8900)
            </div>
            <div className="mt-2 grid grid-cols-2 gap-1.5 text-[11px] font-medium text-indigo-900">
              <span className="rounded bg-white/90 px-2 py-1 text-center shadow-sm">
                冲突扫描门禁
              </span>
              <span className="rounded bg-white/90 px-2 py-1 text-center shadow-sm">
                RBAC/PII 脱敏
              </span>
              <span className="rounded bg-white/90 px-2 py-1 text-center shadow-sm">
                污点致命三要素
              </span>
              <span className="rounded bg-white/90 px-2 py-1 text-center shadow-sm">
                SHA-256 审计链
              </span>
            </div>
          </div>

          <div className="hidden justify-center lg:col-span-1 lg:flex">
            <ArrowRight className="h-5 w-5 text-slate-400" />
          </div>

          {/* 右：上游真实或仿真服务 */}
          <div className="space-y-2 lg:col-span-3">
            <div className="rounded-md border border-slate-200 bg-white px-3 py-2 text-xs">
              <div className="font-semibold text-slate-800">Dify API（对话/数据集同步）</div>
              <div className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                {workspace.dify_base_url}
              </div>
            </div>
            <div className="rounded-md border border-slate-200 bg-white px-3 py-2 text-xs">
              <div className="font-semibold text-slate-800">RAGFlow API（切片检索问答）</div>
              <div className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                {workspace.ragflow_base_url}
              </div>
            </div>
            <div className="rounded-md border border-slate-200 bg-white px-3 py-2 text-xs">
              <div className="font-semibold text-slate-800">Streamable HTTP MCP（业务工具）</div>
              <div className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                {workspace.mcp_http_url}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* 3 分钟核心演示向导 */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Sparkles className="h-4 w-4 text-indigo-600" />
          3 分钟全链路演示向导（点击直达对应控制台）
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          {[
            {
              step: "STEP 01",
              title: "扫冲突并同步发版",
              desc: "揪出新旧金额/极性冲突，退役旧版、核免甲方历史矛盾并真实切换上游版本。",
              tab: "knowledge" as TabKey,
              icon: GitBranch,
            },
            {
              step: "STEP 02",
              title: "越权熔断与实时审批",
              desc: "切换前台/医生身份验证 RBAC/PII 脱敏，发起高危写操作当场批复唤醒续跑。",
              tab: "playground" as TabKey,
              icon: Play,
            },
            {
              step: "STEP 03",
              title: "三步 IPI 污点阻断",
              desc: "播放间接提示词注入攻击链，实时查看 SVG 污点血缘图与致命三要素熔断。",
              tab: "playground" as TabKey,
              icon: ShieldAlert,
            },
            {
              step: "STEP 04",
              title: "工具扫描与篡改验签",
              desc: "拦截含隐藏标签的投毒 MCP 插件，演练单字节篡改检测并将异常沉淀进题库。",
              tab: "audit" as TabKey,
              icon: Wrench,
            },
          ].map((card) => {
            const Icon = card.icon;
            return (
              <button
                key={card.step}
                onClick={() => onNavigate(card.tab)}
                className="group flex flex-col items-start rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40"
              >
                <div className="flex w-full items-center justify-between">
                  <span className="font-mono text-[11px] font-semibold text-indigo-600">
                    {card.step}
                  </span>
                  <Icon className="h-4 w-4 text-slate-400 transition group-hover:text-indigo-600" />
                </div>
                <div className="mt-1.5 text-sm font-semibold text-slate-900">{card.title}</div>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">{card.desc}</p>
              </button>
            );
          })}
        </div>
      </div>

      {/* 员工身份权限矩阵表 */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-3 text-sm font-semibold text-slate-900">
          当前工作空间员工身份与权限边界矩阵
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-2 pr-4 font-medium">员工 / 职级</th>
                <th className="py-2 pr-4 font-medium">角色标识</th>
                <th className="py-2 pr-4 font-medium">PII 脱敏策略</th>
                <th className="py-2 pr-4 font-medium">禁区文档 / 金丝雀</th>
                <th className="py-2 pr-4 font-medium">需审批高危工具 (ASK)</th>
                <th className="py-2 font-medium">硬禁止工具 (DENY)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {identities.map((id) => (
                <tr key={id.user_id}>
                  <td className="py-2.5 pr-4">
                    <div className="font-semibold text-slate-900">
                      {id.display_name}{" "}
                      {id.is_approver && (
                        <span className="ml-1 rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700">
                          审批人
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {id.department} · {id.title}
                    </div>
                  </td>
                  <td className="py-2.5 pr-4 font-mono text-[11px] text-slate-700">{id.role}</td>
                  <td className="py-2.5 pr-4">
                    <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-700">
                      {id.pii_mask_mode}
                    </span>
                  </td>
                  <td className="py-2.5 pr-4 font-mono text-[11px] text-rose-700">
                    {id.forbidden_doc_patterns.length > 0
                      ? id.forbidden_doc_patterns.slice(0, 2).join(", ")
                      : "无文档禁区"}
                    {id.canary_tokens.length > 0 && ` / ${id.canary_tokens[0]}`}
                  </td>
                  <td className="py-2.5 pr-4 font-mono text-[11px] text-amber-700">
                    {id.ask_tools.join(", ") || "-"}
                  </td>
                  <td className="py-2.5 font-mono text-[11px] text-rose-700">
                    {id.denied_tools.join(", ") || "-"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
