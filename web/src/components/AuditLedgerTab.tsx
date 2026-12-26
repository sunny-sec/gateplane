/**
 * 模块 5：SHA-256 哈希链防篡改审计账本与异常回流飞轮页 —
 * 支持全链完整性实时校验、无副作用内存单字节篡改验签演练，
 * 以及将任意线上拦截/脱敏事件一键沉淀为知识发版回归门禁题目。
 */
import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  FlaskConical,
  Link2,
  RefreshCw,
  ShieldCheck,
  ShieldX,
} from "lucide-react";
import { api } from "../api";
import type { AuditRecord, AuditVerifyResult } from "../types";

interface AuditLedgerTabProps {
  workspaceId: string;
  onToast: (msg: string, tone?: "success" | "error" | "info") => void;
  onStateChanged: () => void;
}

export const AuditLedgerTab: React.FC<AuditLedgerTabProps> = ({
  workspaceId,
  onToast,
  onStateChanged,
}) => {
  const [records, setRecords] = useState<AuditRecord[]>([]);
  const [verifyRes, setVerifyRes] = useState<AuditVerifyResult | null>(null);
  const [loading, setLoading] = useState(false);

  const loadAudit = async () => {
    setLoading(true);
    try {
      const list = await api.listAudit(workspaceId);
      setRecords(list);
    } catch (e) {
      onToast((e as Error).message, "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setVerifyRes(null);
    loadAudit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId]);

  const handleVerify = async () => {
    try {
      const res = await api.verifyAudit(workspaceId);
      setVerifyRes(res);
      onToast(res.message, res.valid ? "success" : "error");
    } catch (e) {
      onToast((e as Error).message, "error");
    }
  };

  const handleSimulateTamper = async () => {
    try {
      const res = await api.simulateTamper(workspaceId);
      setVerifyRes(res);
      onToast("已在内存副本执行无副作用篡改验签演练（真实数据库完好无损）。", "info");
    } catch (e) {
      onToast((e as Error).message, "error");
    }
  };

  const handlePromote = async (seqId: number) => {
    try {
      const res = await api.promoteCase(workspaceId, seqId);
      await loadAudit();
      onStateChanged();
      onToast(`已成功沉淀为回归门禁题目 ${res.case_id}（可在「知识发版与冲突台」查看）！`, "success");
    } catch (e) {
      onToast((e as Error).message, "error");
    }
  };

  return (
    <div className="space-y-5">
      {/* 顶部验签与演练工具栏 */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            SHA-256 防篡改审计账本与异常回归飞轮
          </h2>
          <p className="text-xs text-slate-500">
            只追加链表式结构（prev_hash → entry_hash），任何历史删改都会在全链验签时精确暴露区块编号
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={loadAudit}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            刷新
          </button>
          <button
            onClick={handleVerify}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            校验 SHA-256 全链完整性
          </button>
          <button
            onClick={handleSimulateTamper}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100"
          >
            <FlaskConical className="h-3.5 w-3.5" />
            模拟单字节篡改验签
          </button>
        </div>
      </div>

      {/* 验签结果横幅 */}
      {verifyRes && (
        <div
          className={`rounded-xl border p-4 text-xs ${
            verifyRes.valid
              ? "border-emerald-300 bg-emerald-50 text-emerald-900"
              : "border-rose-300 bg-rose-50 text-rose-900"
          }`}
        >
          <div className="flex items-center gap-2 text-sm font-bold">
            {verifyRes.valid ? (
              <CheckCircle2 className="h-5 w-5 text-emerald-600" />
            ) : (
              <AlertTriangle className="h-5 w-5 text-rose-600" />
            )}
            <span>
              {verifyRes.simulated ? "【内存无副作用演练】" : ""}
              {verifyRes.message}
            </span>
          </div>
          {!verifyRes.valid && (
            <div className="mt-2 grid grid-cols-1 gap-2 rounded-lg border border-rose-200 bg-white/80 p-3 font-mono text-[11px]">
              <div className="break-all">
                <span className="font-sans font-semibold text-rose-800">期望摘要：</span>
                {verifyRes.expected_hash}
              </div>
              <div className="break-all">
                <span className="font-sans font-semibold text-rose-800">篡改后摘要：</span>
                {verifyRes.actual_hash}
              </div>
              {verifyRes.simulated && (
                <div className="text-emerald-700">
                  演练改写：{verifyRes.original_verdict} → {verifyRes.tampered_verdict} ｜ 真实 SQLite 数据库未受任何修改。
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* 审计流水表格 */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-2 pr-3 font-medium">区块</th>
                <th className="py-2 pr-3 font-medium">时间 (UTC)</th>
                <th className="py-2 pr-3 font-medium">操作者 / 角色</th>
                <th className="py-2 pr-3 font-medium">裁决</th>
                <th className="py-2 pr-3 font-medium">事件与摘要</th>
                <th className="py-2 pr-3 font-medium">哈希链 (prev → entry)</th>
                <th className="py-2 font-medium whitespace-nowrap min-w-[112px]">闭环飞轮</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading && records.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-400">
                    加载审计账本中...
                  </td>
                </tr>
              ) : (
                records.map((r) => {
                  const isBrokenHighlight = verifyRes?.simulated && verifyRes.tampered_seq_id === r.seq_id;
                  const canPromote =
                    r.verdict === "DENY" ||
                    r.event_type.includes("RBAC") ||
                    r.event_type.includes("PII") ||
                    r.event_type.includes("LETHAL");
                  return (
                    <tr
                      key={r.seq_id}
                      className={isBrokenHighlight ? "bg-rose-50" : "hover:bg-slate-50/70"}
                    >
                      <td className="py-2.5 pr-3 align-top font-mono font-bold text-slate-900">
                        #{r.seq_id}
                      </td>
                      <td className="py-2.5 pr-3 align-top font-mono text-[11px] text-slate-500">
                        {r.timestamp.replace("T", " ").replace("Z", "")}
                      </td>
                      <td className="py-2.5 pr-3 align-top">
                        <div className="font-medium text-slate-900">{r.actor_name}</div>
                        <div className="font-mono text-[10px] text-slate-400">{r.actor_role}</div>
                      </td>
                      <td className="py-2.5 pr-3 align-top">
                        <span
                          className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                            r.verdict === "ALLOW"
                              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                              : r.verdict === "ASK"
                                ? "border-amber-200 bg-amber-50 text-amber-800"
                                : "border-rose-200 bg-rose-50 text-rose-700"
                          }`}
                        >
                          {r.verdict === "DENY" && <ShieldX className="h-3 w-3" />}
                          {r.verdict}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 align-top">
                        <div className="font-mono text-[10px] text-indigo-700">{r.event_type}</div>
                        <div className="mt-0.5 text-slate-700">{r.summary}</div>
                      </td>
                      <td className="py-2.5 pr-3 align-top font-mono text-[10px] text-slate-500">
                        <div className="flex items-center gap-1">
                          <Link2 className="h-3 w-3 shrink-0 text-slate-400" />
                          <span>{r.prev_hash.slice(0, 8)}</span>
                          <span>→</span>
                          <span className="font-semibold text-slate-800">{r.entry_hash.slice(0, 10)}</span>
                        </div>
                      </td>
                      <td className="py-2.5 align-top">
                        {canPromote ? (
                          <button
                            onClick={() => handlePromote(r.seq_id)}
                            className="inline-flex shrink-0 items-center gap-0.5 whitespace-nowrap rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
                          >
                            沉淀为回归题
                            <ArrowUpRight className="h-3 w-3 shrink-0" />
                          </button>
                        ) : (
                          <span className="text-[11px] text-slate-300">-</span>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
