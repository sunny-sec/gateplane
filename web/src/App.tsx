/**
 * GatePlane 企业控制台主外壳 — 深色侧边导航 + 顶部工作空间切换器 + 待审提醒 + 一键重置沙箱
 */
import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  GitBranch,
  LayoutDashboard,
  Plus,
  RotateCcw,
  ScrollText,
  ShieldCheck,
  Wrench,
  X,
} from "lucide-react";
import { api } from "./api";
import { ApprovalsAndToolsTab } from "./components/ApprovalsAndToolsTab";
import { AuditLedgerTab } from "./components/AuditLedgerTab";
import { KnowledgeReleaseTab } from "./components/KnowledgeReleaseTab";
import { OverviewTab } from "./components/OverviewTab";
import { PlaygroundTab } from "./components/PlaygroundTab";
import type { OverviewResponse, TabKey, Workspace } from "./types";

interface ToastState {
  message: string;
  tone: "success" | "error" | "info";
}

export default function App() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [activeWsId, setActiveWsId] = useState<string>("ws-medical");
  const [activeTab, setActiveTab] = useState<TabKey>("overview");
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [resetting, setResetting] = useState<boolean>(false);
  const [showCreateWs, setShowCreateWs] = useState<boolean>(false);
  const [newWsForm, setNewWsForm] = useState({ name: "", industry: "", description: "" });
  const [toast, setToast] = useState<ToastState | null>(null);

  const showToast = useCallback((message: string, tone: "success" | "error" | "info" = "info") => {
    setToast({ message, tone });
    window.setTimeout(() => {
      setToast((prev) => (prev?.message === message ? null : prev));
    }, 4200);
  }, []);

  const refreshWorkspaces = useCallback(async () => {
    const list = await api.listWorkspaces();
    setWorkspaces(list);
    return list;
  }, []);

  const refreshOverview = useCallback(async (wsId: string) => {
    setLoading(true);
    try {
      const ov = await api.getOverview(wsId);
      setOverview(ov);
    } catch (e) {
      showToast((e as Error).message, "error");
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    refreshWorkspaces().catch((e) => showToast((e as Error).message, "error"));
  }, [refreshWorkspaces, showToast]);

  useEffect(() => {
    refreshOverview(activeWsId);
  }, [activeWsId, refreshOverview]);

  const handleStateChanged = useCallback(() => {
    refreshOverview(activeWsId);
    refreshWorkspaces().catch(() => {});
  }, [activeWsId, refreshOverview, refreshWorkspaces]);

  const handleReset = async () => {
    if (!window.confirm("确认重置当前工作空间的演示沙箱？将同步还原知识库与上游 8901 状态。")) {
      return;
    }
    setResetting(true);
    try {
      await api.resetWorkspace(activeWsId);
      await refreshOverview(activeWsId);
      await refreshWorkspaces();
      showToast("当前工作空间演示沙箱已还原至干净初始态。", "success");
    } catch (e) {
      showToast((e as Error).message, "error");
    } finally {
      setResetting(false);
    }
  };

  const handleCreateWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const created = await api.createWorkspace({
        name: newWsForm.name.trim(),
        industry: newWsForm.industry.trim(),
        description: newWsForm.description.trim() || undefined,
      });
      setShowCreateWs(false);
      setNewWsForm({ name: "", industry: "", description: "" });
      await refreshWorkspaces();
      setActiveWsId(created.workspace_id);
      setActiveTab("knowledge");
      showToast(`已创建真实工作空间「${created.name}」，请直接上传 Word/PDF/MD 文档体验！`, "success");
    } catch (err) {
      showToast((err as Error).message, "error");
    }
  };

  const isSeededWs = activeWsId === "ws-medical" || activeWsId === "ws-manufacturing";

  // 切换侧边栏模块时自动回到顶部，防止从长页面切入时头部被遮挡
  const handleSelectTab = useCallback((tab: TabKey) => {
    setActiveTab(tab);
    window.scrollTo({ top: 0, behavior: "auto" });
  }, []);

  const pendingCount = overview?.metrics.pending_approvals || 0;
  const activeWs = overview?.workspace || workspaces.find((w) => w.workspace_id === activeWsId);

  const navItems: Array<{ key: TabKey; label: string; icon: React.ComponentType<{ className?: string }>; badge?: number }> = [
    { key: "overview", label: "治理态势与拓扑", icon: LayoutDashboard },
    {
      key: "knowledge",
      label: "知识发版与冲突台",
      icon: GitBranch,
      badge: overview?.metrics.p0_pending_conflicts || 0,
    },
    { key: "playground", label: "多身份演练台", icon: Activity },
    {
      key: "approvals",
      label: "审批与工具准入",
      icon: Wrench,
      badge: pendingCount,
    },
    { key: "audit", label: "防篡改审计账本", icon: ScrollText },
  ];

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      {/* 深色侧边导航栏 */}
      <aside className="sticky top-0 flex h-screen w-60 shrink-0 flex-col bg-slate-900 text-slate-200">
        <div className="flex items-center gap-2.5 border-b border-slate-800 px-5 py-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight text-white">GatePlane</div>
            <div className="text-[10px] text-slate-400">KnowledgeOps &amp; Sidecar</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-4">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.key;
            return (
              <button
                key={item.key}
                onClick={() => handleSelectTab(item.key)}
                className={`flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-left text-xs font-medium transition ${
                  active
                    ? "border-l-2 border-indigo-400 bg-indigo-600/20 text-indigo-200"
                    : "text-slate-400 hover:bg-slate-800/80 hover:text-slate-100"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
                {item.badge && item.badge > 0 ? (
                  <span className="rounded-full bg-rose-500 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                    {item.badge}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>

        <div className="border-t border-slate-800 px-4 py-3 text-[11px] text-slate-400">
          <div className="flex items-center gap-1.5">
            <span
              className={`h-2 w-2 rounded-full ${
                overview?.upstream_reachable ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
            <span>控制面 :8900 · 上游 :8901</span>
          </div>
          <div className="mt-1 font-mono text-[10px] text-slate-500">v0.1.0 · MIT Open Source</div>
        </div>
      </aside>

      {/* 右侧主内容区 */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* 顶部工作空间切换栏 */}
        <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white/95 px-6 py-3 backdrop-blur">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-slate-500">工作空间：</span>
            {workspaces.map((ws) => {
              const selected = ws.workspace_id === activeWsId;
              return (
                <button
                  key={ws.workspace_id}
                  onClick={() => setActiveWsId(ws.workspace_id)}
                  className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                    selected
                      ? "border-indigo-500 bg-indigo-50 text-indigo-800"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  {ws.industry}
                </button>
              );
            })}
            <button
              onClick={() => setShowCreateWs(true)}
              className="inline-flex items-center gap-1 rounded-lg border border-dashed border-indigo-300 bg-indigo-50/50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100/70"
            >
              <Plus className="h-3.5 w-3.5" />
              新建空间
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => handleSelectTab("approvals")}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                pendingCount > 0
                  ? "border-amber-300 bg-amber-50 text-amber-800"
                  : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              <Bell className={`h-3.5 w-3.5 ${pendingCount > 0 ? "text-amber-600" : "text-slate-400"}`} />
              待审批 {pendingCount}
            </button>

            {isSeededWs && (
              <button
                onClick={handleReset}
                disabled={resetting}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                <RotateCcw className={`h-3.5 w-3.5 ${resetting ? "animate-spin" : ""}`} />
                重置演示沙箱
              </button>
            )}
          </div>
        </header>

        {/* 页面主体 */}
        <main className="mx-auto w-full max-w-7xl flex-1 p-6">
          {activeTab === "overview" && (
            <OverviewTab
              overview={overview}
              loading={loading}
              onNavigate={handleSelectTab}
              onRefresh={handleStateChanged}
            />
          )}
          {activeTab === "knowledge" && (
            <KnowledgeReleaseTab
              workspaceId={activeWsId}
              onToast={showToast}
              onStateChanged={handleStateChanged}
            />
          )}
          {activeTab === "playground" && (
            <PlaygroundTab
              workspaceId={activeWsId}
              identities={overview?.identities || []}
              onToast={showToast}
              onStateChanged={handleStateChanged}
            />
          )}
          {activeTab === "approvals" && activeWs && (
            <ApprovalsAndToolsTab
              workspace={activeWs}
              onToast={showToast}
              onStateChanged={handleStateChanged}
            />
          )}
          {activeTab === "audit" && (
            <AuditLedgerTab
              workspaceId={activeWsId}
              onToast={showToast}
              onStateChanged={handleStateChanged}
            />
          )}
        </main>
      </div>

      {/* 新建自定义真实工作空间弹窗 */}
      {showCreateWs && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-xl bg-white p-5 shadow-xl">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900">新建真实企业治理工作空间</h3>
              <button onClick={() => setShowCreateWs(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleCreateWorkspace} className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-medium text-slate-700">空间/企业名称</label>
                <input
                  required
                  value={newWsForm.name}
                  onChange={(e) => setNewWsForm({ ...newWsForm, name: e.target.value })}
                  placeholder="例如：晨曦连锁零售运营库"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-700">业务领域标签（显示在顶栏）</label>
                <input
                  required
                  value={newWsForm.industry}
                  onChange={(e) => setNewWsForm({ ...newWsForm, industry: e.target.value })}
                  placeholder="例如：零售门店 / SaaS客服 / 法务合规"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-700">空间说明（可选）</label>
                <textarea
                  rows={2}
                  value={newWsForm.description}
                  onChange={(e) => setNewWsForm({ ...newWsForm, description: e.target.value })}
                  placeholder="自动初始化 3 级标准企业角色与工具准入基线，支持上传真实 .docx / .pdf / .md 文档。"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCreateWs(false)}
                  className="rounded-lg border border-slate-200 px-3 py-1.5 text-slate-600"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white hover:bg-indigo-700"
                >
                  创建并进入上传
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* 全局轻量 Toast 提示 */}
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 max-w-md rounded-xl border px-4 py-3 text-xs font-medium shadow-lg ${
            toast.tone === "success"
              ? "border-emerald-300 bg-emerald-50 text-emerald-900"
              : toast.tone === "error"
                ? "border-rose-300 bg-rose-50 text-rose-900"
                : "border-indigo-200 bg-white text-slate-800"
          }`}
        >
          {toast.message}
        </div>
      )}
    </div>
  );
}
