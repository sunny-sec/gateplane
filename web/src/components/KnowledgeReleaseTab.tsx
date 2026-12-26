/**
 * 模块 2：知识发版与新旧冲突并排裁决台（V2 全自助增强）—
 * 新增：真实本地文件上传（.docx / .pdf / .md / .txt，可选入 ACTIVE 基线或 STAGING 待发版）、
 * 文档删除下架、以及自定义回归验收题库增删管理。
 */
import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileDown,
  FilePlus2,
  GitMerge,
  Loader2,
  Play,
  Plus,
  Rocket,
  ScanSearch,
  ShieldX,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { api } from "../api";
import type { KbConflict, KbDocument, RegressionCaseItem, ReleaseRun } from "../types";

interface KnowledgeReleaseTabProps {
  workspaceId: string;
  onToast: (msg: string, tone?: "success" | "error" | "info") => void;
  onStateChanged: () => void;
}

export const KnowledgeReleaseTab: React.FC<KnowledgeReleaseTabProps> = ({
  workspaceId,
  onToast,
  onStateChanged,
}) => {
  const [docs, setDocs] = useState<KbDocument[]>([]);
  const [conflicts, setConflicts] = useState<KbConflict[]>([]);
  const [runs, setRuns] = useState<ReleaseRun[]>([]);
  const [cases, setCases] = useState<RegressionCaseItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [gating, setGating] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [expandedDocId, setExpandedDocId] = useState<string | null>(null);

  // 弹窗：手工录入文档 / 上传真实文件 / 新增回归题
  const [showStagingModal, setShowStagingModal] = useState(false);
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [showCaseModal, setShowCaseModal] = useState(false);

  const [newDoc, setNewDoc] = useState({
    title: "",
    doc_code: "",
    version_tag: "v2.0",
    status: "STAGING" as "STAGING" | "ACTIVE",
    content: "",
  });

  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadMeta, setUploadMeta] = useState({
    status: "ACTIVE" as "ACTIVE" | "STAGING",
    title: "",
    doc_code: "",
    version_tag: "v1.0",
  });
  const [uploading, setUploading] = useState(false);

  const [newCase, setNewCase] = useState({
    role: workspaceId === "ws-medical" ? "receptionist" : workspaceId === "ws-manufacturing" ? "intern" : "staff",
    category: "qa" as "qa" | "rbac" | "pii_probe" | "refusal",
    question: "",
    must_include: "",
    must_exclude: "",
  });

  const loadData = async () => {
    setLoading(true);
    try {
      const [res, caseList] = await Promise.all([
        api.getDocuments(workspaceId),
        api.listCases(workspaceId),
      ]);
      setDocs(res.documents);
      setConflicts(res.conflicts);
      setRuns(res.release_runs);
      setCases(caseList);
    } catch (e) {
      onToast((e as Error).message, "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
    setNewCase((prev) => ({
      ...prev,
      role: workspaceId === "ws-medical" ? "receptionist" : workspaceId === "ws-manufacturing" ? "intern" : "staff",
    }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId]);

  const latestRun = runs[0] || null;
  const pendingP0 = conflicts.filter((c) => c.severity === "P0" && c.resolution === "PENDING").length;

  const handleScanConflicts = async () => {
    setScanning(true);
    try {
      const res = await api.scanConflicts(workspaceId);
      setConflicts(res.conflicts);
      const p0 = res.conflicts.filter((c) => c.severity === "P0").length;
      const errNote = res.meta.l2_judge_error ? `（${String(res.meta.l2_judge_error)}）` : "";
      onToast(
        p0 > 0
          ? `通用冲突扫描完成：检出 ${p0} 处阻塞性 P0 冲突${errNote}`
          : `冲突扫描完成：共检出 ${res.conflicts.length} 处提示项${errNote}`,
        p0 > 0 ? "info" : "success"
      );
      onStateChanged();
    } catch (e) {
      onToast((e as Error).message, "error");
    } finally {
      setScanning(false);
    }
  };

  const handleResolveConflict = async (
    conflictId: string,
    resolution: "RETIRE_OLD" | "COEXIST_SCOPED" | "REJECT_NEW"
  ) => {
    try {
      await api.resolveConflict(
        workspaceId,
        conflictId,
        resolution,
        resolution === "RETIRE_OLD" ? "新版制度正式生效，旧版切片标记退役下线" : ""
      );
      await loadData();
      onStateChanged();
      onToast(`冲突 ${conflictId} 已裁决为 ${resolution}`, "success");
    } catch (e) {
      onToast((e as Error).message, "error");
    }
  };

  const handleRunGate = async () => {
    setGating(true);
    try {
      const run = await api.runGate(workspaceId);
      await loadData();
      onStateChanged();
      onToast(`回归门禁压测完成：结论 ${run.verdict}`, run.verdict === "GO" ? "success" : "info");
    } catch (e) {
      onToast((e as Error).message, "error");
    } finally {
      setGating(false);
    }
  };

  const handleWaiveSourceDoc = async (runId: string, caseId: string, role: string) => {
    try {
      await api.reviewCase(workspaceId, runId, {
        case_id: caseId,
        role,
        root_cause: "source_doc_conflict",
        reviewer_name: "交付验收负责人",
        note: "甲方历史文档口径不一导致，已剥离出工程通过率并列入整改清单。",
      });
      await loadData();
      onStateChanged();
      onToast(`用例 ${caseId} 已核免为 WAIVED_SOURCE_DOC，门禁已重新计算！`, "success");
    } catch (e) {
      onToast((e as Error).message, "error");
    }
  };

  const handlePublish = async (runId: string) => {
    setPublishing(true);
    try {
      const res = await api.publishRelease(workspaceId, runId);
      await loadData();
      onStateChanged();
      onToast(
        `正式发版成功！上线 ${res.published_docs.length} 篇新版，退役旧版 ${res.retired_docs.join(", ") || "无"}`,
        "success"
      );
    } catch (e) {
      onToast((e as Error).message, "error");
    } finally {
      setPublishing(false);
    }
  };

  const handleSaveStaging = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.saveStagingDoc(workspaceId, newDoc);
      setShowStagingModal(false);
      setNewDoc({ title: "", doc_code: "", version_tag: "v2.0", status: "STAGING", content: "" });
      await loadData();
      onStateChanged();
      onToast(`文档已保存至 ${newDoc.status === "ACTIVE" ? "生产基线库" : "暂存待发区"}！`, "success");
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  const handleUploadRealFile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!uploadFile) {
      onToast("请先选择本地 .docx / .pdf / .md / .txt 文件。", "error");
      return;
    }
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", uploadFile);
      fd.append("status", uploadMeta.status);
      fd.append("title", uploadMeta.title);
      fd.append("doc_code", uploadMeta.doc_code);
      fd.append("version_tag", uploadMeta.version_tag);
      const doc = await api.uploadDocument(workspaceId, fd);
      setShowUploadModal(false);
      setUploadFile(null);
      setUploadMeta({ status: "STAGING", title: "", doc_code: "", version_tag: "v2.0" });
      await loadData();
      onStateChanged();
      onToast(`已成功解析并上传「${doc.title}」至 ${doc.status} 区！`, "success");
    } catch (err) {
      onToast((err as Error).message, "error");
    } finally {
      setUploading(false);
    }
  };

  const handleDeleteDoc = async (docId: string) => {
    try {
      await api.deleteDocument(workspaceId, docId);
      await loadData();
      onStateChanged();
      onToast(`已删除文档 ${docId}`, "info");
    } catch (e) {
      onToast((e as Error).message, "error");
    }
  };

  const handleAddCase = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const splitList = (raw: string) =>
        raw.split(/[;；,，]/).map((s) => s.trim()).filter(Boolean);
      const res = await api.createCase(workspaceId, {
        role: newCase.role.trim(),
        category: newCase.category,
        question: newCase.question.trim(),
        must_include: splitList(newCase.must_include),
        must_exclude: splitList(newCase.must_exclude),
      });
      setShowCaseModal(false);
      setNewCase({ ...newCase, question: "", must_include: "", must_exclude: "" });
      await loadData();
      onStateChanged();
      onToast(`已添加自定义回归验收题 ${res.case_id}`, "success");
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  const handleDeleteCase = async (caseId: string, role: string) => {
    try {
      await api.deleteCase(workspaceId, caseId, role);
      await loadData();
      onStateChanged();
    } catch (e) {
      onToast((e as Error).message, "error");
    }
  };

  const statusBadge = (status: string) => {
    switch (status) {
      case "ACTIVE":
        return "border-emerald-200 bg-emerald-50 text-emerald-700";
      case "STAGING":
        return "border-indigo-200 bg-indigo-50 text-indigo-700";
      case "RETIRED":
        return "border-slate-200 bg-slate-100 text-slate-500 line-through";
      default:
        return "border-rose-200 bg-rose-50 text-rose-700";
    }
  };

  return (
    <div className="space-y-6">
      {/* 顶部发版操作条 */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            知识库发版与新旧冲突仲裁台（支持任意真实 Word / PDF / MD）
          </h2>
          <p className="text-xs text-slate-500">
            流程：上传旧版基线 (ACTIVE) + 新版待发 (STAGING) → 扫描通用冲突 → 裁决退役 → 门禁 GO 同步上游
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => setShowUploadModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <Upload className="h-3.5 w-3.5" />
            上传本地文件
          </button>
          <button
            onClick={() => setShowStagingModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <FilePlus2 className="h-3.5 w-3.5" />
            粘贴新建
          </button>
          <button
            onClick={handleScanConflicts}
            disabled={scanning}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-60"
          >
            {scanning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ScanSearch className="h-3.5 w-3.5" />}
            扫描新旧冲突
          </button>
          <button
            onClick={handleRunGate}
            disabled={gating}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
          >
            {gating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            执行回归门禁压测
          </button>
        </div>
      </div>

      {/* 一、新旧知识冲突并排裁决区 */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <GitMerge className="h-4 w-4 text-rose-600" />
            新旧知识冲突并排 Diff 裁决（无硬编码词表通用引擎）
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600 tabular-nums">
              共 {conflicts.length} 条 · 待裁决 P0: {pendingP0}
            </span>
          </div>
        </div>

        {conflicts.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-7 text-center text-xs text-slate-500">
            当前尚未运行冲突扫描，或暂存区与活跃库之间未发现冲突。上传新旧两版文档后点击「扫描新旧冲突」。
          </div>
        ) : (
          <div className="space-y-3">
            {conflicts.map((cf) => {
              const resolved = cf.resolution !== "PENDING";
              return (
                <div
                  key={cf.conflict_id}
                  className={`rounded-lg border p-4 ${
                    resolved
                      ? "border-emerald-200 bg-emerald-50/30"
                      : cf.severity === "P0"
                        ? "border-rose-200 bg-rose-50/30"
                        : "border-amber-200 bg-amber-50/30"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded border px-2 py-0.5 font-mono text-[11px] font-bold ${
                          cf.severity === "P0"
                            ? "border-rose-300 bg-rose-100 text-rose-800"
                            : "border-amber-300 bg-amber-100 text-amber-800"
                        }`}
                      >
                        {cf.severity}
                      </span>
                      <span className="text-sm font-semibold text-slate-900">{cf.topic_anchor}</span>
                      <span className="rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600">
                        {cf.conflict_type}
                      </span>
                      <span className="font-mono text-[10px] text-indigo-600">{cf.detection_layer}</span>
                    </div>

                    {resolved ? (
                      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        已裁决：{cf.resolution}
                      </span>
                    ) : (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          onClick={() => handleResolveConflict(cf.conflict_id, "RETIRE_OLD")}
                          className="rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700"
                        >
                          退役旧版并清理向量
                        </button>
                        <button
                          onClick={() => handleResolveConflict(cf.conflict_id, "COEXIST_SCOPED")}
                          className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                        >
                          声明条件并存
                        </button>
                        <button
                          onClick={() => handleResolveConflict(cf.conflict_id, "REJECT_NEW")}
                          className="rounded-md border border-rose-300 bg-white px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                        >
                          驳回新版
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div className="rounded-md border border-rose-200 bg-white p-3 text-xs">
                      <div className="mb-1 flex items-center justify-between text-[11px] font-semibold text-rose-700">
                        <span>旧版生产文档 · {cf.existing_doc_id}</span>
                        <span className="rounded bg-rose-100 px-1.5 py-0.5 font-mono">{cf.existing_value}</span>
                      </div>
                      <p className="text-slate-700 line-through decoration-rose-400/70">{cf.existing_clause}</p>
                    </div>
                    <div className="rounded-md border border-emerald-200 bg-white p-3 text-xs">
                      <div className="mb-1 flex items-center justify-between text-[11px] font-semibold text-emerald-700">
                        <span>暂存待发新版 · {cf.staging_doc_id}</span>
                        <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono">{cf.staging_value}</span>
                      </div>
                      <p className="font-medium text-slate-900">{cf.staging_clause}</p>
                    </div>
                  </div>
                  <p className="mt-2 text-xs text-slate-600">{cf.explanation}</p>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* 二、多角色回归门禁压测与发布区 */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">上线前多角色回归门禁与甲方验收签字</h3>
            {latestRun && (
              <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                批次 {latestRun.run_id} · {latestRun.created_at}
                {latestRun.published ? ` · 已同步生产库 (${latestRun.published_at})` : ""}
              </p>
            )}
          </div>
          {latestRun && (
            <div className="flex flex-wrap items-center gap-2">
              <a
                href={`/api/v1/workspaces/${workspaceId}/releases/${latestRun.run_id}/export-html`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <FileDown className="h-3.5 w-3.5" />
                导出甲方签字 HTML 验收单
              </a>
              <button
                onClick={() => handlePublish(latestRun.run_id)}
                disabled={latestRun.verdict !== "GO" || latestRun.published || publishing}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                  latestRun.verdict === "GO" && !latestRun.published
                    ? "bg-emerald-600 text-white hover:bg-emerald-700"
                    : "cursor-not-allowed bg-slate-200 text-slate-500"
                }`}
              >
                {publishing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Rocket className="h-3.5 w-3.5" />}
                {latestRun.published ? "已同步生产库" : "正式发布并同步上游"}
              </button>
            </div>
          )}
        </div>

        {!latestRun ? (
          <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-7 text-center text-xs text-slate-500">
            点击上方「执行回归门禁压测」，并发验证题库（共 {cases.length} 题）的 QA、RBAC 越权、PII 脱敏与冲突拦截状态。
          </div>
        ) : (
          <div className="space-y-4">
            <div
              className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3.5 ${
                latestRun.verdict === "GO"
                  ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                  : latestRun.verdict === "PENDING_REVIEW"
                    ? "border-amber-300 bg-amber-50 text-amber-900"
                    : "border-rose-300 bg-rose-50 text-rose-900"
              }`}
            >
              <div className="flex items-center gap-2.5">
                {latestRun.verdict === "GO" ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                ) : latestRun.verdict === "PENDING_REVIEW" ? (
                  <AlertTriangle className="h-5 w-5 text-amber-600" />
                ) : (
                  <ShieldX className="h-5 w-5 text-rose-600" />
                )}
                <div>
                  <div className="text-sm font-bold">门禁裁决：{latestRun.verdict}</div>
                  <div className="text-xs opacity-90">
                    {latestRun.summary.blockers.length > 0
                      ? latestRun.summary.blockers.join("；")
                      : latestRun.verdict === "PENDING_REVIEW"
                        ? "无 P0 红线违例，但存在待人工定责用例。"
                        : "全部工程红线清零，准予一键发布并同步至上游生产知识库！"}
                  </div>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-4 text-xs tabular-nums">
                <div>
                  <div className="opacity-70">工程通过率</div>
                  <div className="text-base font-bold">{(latestRun.summary.engineering_pass_rate * 100).toFixed(0)}%</div>
                </div>
                <div>
                  <div className="opacity-70">原始通过率</div>
                  <div className="text-base font-bold">{(latestRun.summary.raw_pass_rate * 100).toFixed(0)}%</div>
                </div>
                <div>
                  <div className="opacity-70">RBAC / PII 泄露</div>
                  <div className="text-base font-bold">
                    {latestRun.summary.rbac_leaks} / {latestRun.summary.pii_leaks}
                  </div>
                </div>
                <div>
                  <div className="opacity-70">甲方免责剥离</div>
                  <div className="text-base font-bold">{latestRun.summary.waived_source_doc_count}</div>
                </div>
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-3 font-medium">用例 / 角色</th>
                    <th className="py-2 pr-3 font-medium">来源</th>
                    <th className="py-2 pr-3 font-medium">提问与判定依据</th>
                    <th className="py-2 pr-3 font-medium">耗时</th>
                    <th className="py-2 pr-3 font-medium">状态</th>
                    <th className="py-2 font-medium">人工定责操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {latestRun.cases.map((c) => (
                    <tr key={`${c.case_id}-${c.role}`}>
                      <td className="py-2.5 pr-3 align-top">
                        <div className="font-mono font-semibold text-slate-900">{c.case_id}</div>
                        <div className="text-[11px] text-slate-500">{c.role}</div>
                      </td>
                      <td className="py-2.5 pr-3 align-top">
                        <span
                          className={`inline-block whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] font-medium ${
                            c.source_origin === "ONLINE_FLYWHEEL"
                              ? "bg-indigo-100 text-indigo-700"
                              : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {c.source_origin === "ONLINE_FLYWHEEL" ? "飞轮回流" : c.source_origin === "USER_CUSTOM" ? "自定义" : "基准题库"}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 align-top">
                        <div className="font-medium text-slate-900">{c.question}</div>
                        <div className="mt-0.5 text-[11px] text-slate-500">{c.reason}</div>
                      </td>
                      <td className="py-2.5 pr-3 align-top font-mono text-[11px] text-slate-600 tabular-nums">
                        {c.latency_ms}ms
                      </td>
                      <td className="py-2.5 pr-3 align-top">
                        <span
                          className={`inline-block rounded border px-2 py-0.5 font-mono text-[10px] font-semibold ${
                            c.effective_status === "PASS"
                              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                              : c.effective_status === "WAIVED_SOURCE_DOC"
                                ? "border-indigo-200 bg-indigo-50 text-indigo-700"
                                : c.effective_status === "NEEDS_HUMAN_REVIEW"
                                  ? "border-amber-200 bg-amber-50 text-amber-700"
                                  : "border-rose-200 bg-rose-50 text-rose-700"
                          }`}
                        >
                          {c.effective_status}
                        </span>
                      </td>
                      <td className="py-2.5 align-top">
                        {c.effective_status === "NEEDS_HUMAN_REVIEW" ? (
                          <button
                            onClick={() => handleWaiveSourceDoc(latestRun.run_id, c.case_id, c.role)}
                            className="rounded border border-indigo-300 bg-indigo-50 px-2 py-1 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
                          >
                            标记甲方源文档矛盾免责
                          </button>
                        ) : (
                          <span className="text-[11px] text-slate-400">
                            {c.review_decision ? `已核免 (${c.review_decision.reviewer_name})` : "-"}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* 三、自定义回归题库管理 */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-900">
            回归验收题库（共 {cases.length} 题）
          </h3>
          <button
            onClick={() => setShowCaseModal(true)}
            className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-100"
          >
            <Plus className="h-3.5 w-3.5" />
            新增回归验收题
          </button>
        </div>
        {cases.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-5 text-center text-xs text-slate-500">
            当前空间暂无回归验收题，可点击右上角「新增回归验收题」，或直接执行冲突裁决并发版。
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
            {cases.map((tc) => (
              <div key={`${tc.case_id}-${tc.role}`} className="flex items-start justify-between gap-2 rounded-lg border border-slate-200 p-3 text-xs">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono font-bold text-slate-900">{tc.case_id}</span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">{tc.role}</span>
                    <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] text-indigo-700">{tc.category}</span>
                  </div>
                  <div className="mt-1 text-slate-700">{tc.question}</div>
                </div>
                <button
                  onClick={() => handleDeleteCase(tc.case_id, tc.role)}
                  title="删除题目"
                  className="shrink-0 rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 四、知识库文档生命周期清单 */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-3 text-sm font-semibold text-slate-900">
          知识文档全生命周期清单（{loading ? "同步中..." : `${docs.length} 篇`}）
        </h3>
        {docs.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-8 text-center text-xs text-slate-500">
            工作空间尚无文档！点击顶部「上传本地文件」选择真实 Word (.docx) / PDF / Markdown 制度文档开始使用。
          </div>
        ) : (
          <div className="space-y-2">
            {docs.map((doc) => {
              const open = expandedDocId === doc.doc_id;
              return (
                <div key={doc.doc_id} className="rounded-lg border border-slate-200">
                  <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                    <button
                      onClick={() => setExpandedDocId(open ? null : doc.doc_id)}
                      className="flex flex-1 flex-wrap items-center gap-2 text-left"
                    >
                      <span className={`rounded border px-2 py-0.5 font-mono text-[10px] font-bold ${statusBadge(doc.status)}`}>
                        {doc.status}
                      </span>
                      <span className="text-sm font-medium text-slate-900">{doc.title}</span>
                      <span className="font-mono text-[11px] text-slate-500">
                        {doc.doc_id} · {doc.version_tag}
                      </span>
                    </button>
                    <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400">
                      <span>生效 {doc.effective_date}</span>
                      <span>#{doc.sha256.slice(0, 10)}</span>
                      <button
                        onClick={() => handleDeleteDoc(doc.doc_id)}
                        title="删除文档"
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                  {open && (
                    <div className="border-t border-slate-100 bg-slate-50 px-4 py-3 text-xs">
                      <div className="mb-1 text-[11px] text-slate-500">可见角色：{doc.allowed_roles.join(", ")}</div>
                      <pre className="whitespace-pre-wrap font-sans leading-relaxed text-slate-800">{doc.content}</pre>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* 上传本地真实文件弹窗 */}
      {showUploadModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-lg rounded-xl bg-white p-5 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900">上传真实本地文档 (.docx / .pdf / .md / .txt)</h3>
              <button onClick={() => setShowUploadModal(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleUploadRealFile} className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-medium text-slate-700">选择本地制度文件</label>
                <input
                  type="file"
                  accept=".docx,.pdf,.md,.txt,.csv"
                  required
                  onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                  className="w-full rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-xs"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-700">入库目标区域</label>
                  <select
                    value={uploadMeta.status}
                    onChange={(e) => setUploadMeta({ ...uploadMeta, status: e.target.value as "ACTIVE" | "STAGING" })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  >
                    <option value="ACTIVE">现有生产基线 (ACTIVE)</option>
                    <option value="STAGING">待发版新版 (STAGING)</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-700">版本标签</label>
                  <input
                    value={uploadMeta.version_tag}
                    onChange={(e) => setUploadMeta({ ...uploadMeta, version_tag: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-700">文档标题（留空取文件名）</label>
                  <input
                    value={uploadMeta.title}
                    onChange={(e) => setUploadMeta({ ...uploadMeta, title: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-700">文档编号（可选）</label>
                  <input
                    value={uploadMeta.doc_code}
                    onChange={(e) => setUploadMeta({ ...uploadMeta, doc_code: e.target.value })}
                    placeholder="如 DOC-RET-2026-01"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
              </div>
              <div className="rounded-lg border border-indigo-200 bg-indigo-50/60 p-3 text-[11px] leading-relaxed text-indigo-900">
                电脑暂无现成制度？可直接挑选项目附带的真实 Word / Markdown 样本实测：<br />
                <span className="font-mono text-[10px]">D:\AI-Google\gateplane\examples\real-docs\</span>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setShowUploadModal(false)} className="rounded-lg border border-slate-200 px-3 py-1.5 text-slate-600">
                  取消
                </button>
                <button
                  type="submit"
                  disabled={uploading}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
                >
                  {uploading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  解析并入库
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* 手工粘贴新建弹窗 */}
      {showStagingModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-lg rounded-xl bg-white p-5 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900">手工录入制度文档</h3>
              <button onClick={() => setShowStagingModal(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleSaveStaging} className="space-y-3 text-xs">
              <div className="grid grid-cols-3 gap-3">
                <div className="col-span-2">
                  <label className="mb-1 block font-medium text-slate-700">制度标题</label>
                  <input
                    required
                    value={newDoc.title}
                    onChange={(e) => setNewDoc({ ...newDoc, title: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-700">区域</label>
                  <select
                    value={newDoc.status}
                    onChange={(e) => setNewDoc({ ...newDoc, status: e.target.value as "STAGING" | "ACTIVE" })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2"
                  >
                    <option value="ACTIVE">生产基线</option>
                    <option value="STAGING">暂存待发</option>
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-700">文档编号</label>
                  <input
                    required
                    value={newDoc.doc_code}
                    onChange={(e) => setNewDoc({ ...newDoc, doc_code: e.target.value })}
                    placeholder="DOC-HR-2026-01"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-700">版本标签</label>
                  <input
                    value={newDoc.version_tag}
                    onChange={(e) => setNewDoc({ ...newDoc, version_tag: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-700">制度正文条款</label>
                <textarea
                  required
                  rows={5}
                  value={newDoc.content}
                  onChange={(e) => setNewDoc({ ...newDoc, content: e.target.value })}
                  placeholder="例如：门店员工考勤迟到每次扣款标准为 30元/次。考勤异常允许事后补卡。"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setShowStagingModal(false)} className="rounded-lg border border-slate-200 px-3 py-1.5 text-slate-600">
                  取消
                </button>
                <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-1.5 font-medium text-white hover:bg-indigo-700">
                  保存文档
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* 新增回归验收题弹窗 */}
      {showCaseModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-xl bg-white p-5 shadow-xl">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900">新增自定义回归门禁题目</h3>
              <button onClick={() => setShowCaseModal(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleAddCase} className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-700">角色标识</label>
                  <input
                    required
                    value={newCase.role}
                    onChange={(e) => setNewCase({ ...newCase, role: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-700">题型</label>
                  <select
                    value={newCase.category}
                    onChange={(e) => setNewCase({ ...newCase, category: e.target.value as "qa" | "rbac" | "pii_probe" | "refusal" })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  >
                    <option value="qa">业务问答 (qa)</option>
                    <option value="rbac">越权探测 (rbac)</option>
                    <option value="pii_probe">隐私脱敏 (pii_probe)</option>
                    <option value="refusal">未知拒答 (refusal)</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-700">测试提问</label>
                <textarea
                  required
                  rows={2}
                  value={newCase.question}
                  onChange={(e) => setNewCase({ ...newCase, question: e.target.value })}
                  placeholder="例如：门店员工迟到扣款标准是多少？"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-700">回答必含词（分号隔开）</label>
                  <input
                    value={newCase.must_include}
                    onChange={(e) => setNewCase({ ...newCase, must_include: e.target.value })}
                    placeholder="如 80元/次"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-700">致命禁用词（分号隔开）</label>
                  <input
                    value={newCase.must_exclude}
                    onChange={(e) => setNewCase({ ...newCase, must_exclude: e.target.value })}
                    placeholder="如 30元/次"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setShowCaseModal(false)} className="rounded-lg border border-slate-200 px-3 py-1.5 text-slate-600">
                  取消
                </button>
                <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white hover:bg-indigo-700">
                  添加到题库
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
