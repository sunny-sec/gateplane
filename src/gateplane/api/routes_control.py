"""
GatePlane 控制面 REST API 路由（/api/v1/*）—
承载多工作空间管理、文档与新旧冲突仲裁、回归门禁验收与同步发版、
审批中心与飞书卡片、外部工具准入扫描、防篡改审计验签与异常回流题库。
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

import httpx
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse

from gateplane.db import GatePlaneDB
from gateplane.engines.audit_chain import (
    append_audit_event,
    simulate_tamper_check,
    verify_audit_chain,
)
from gateplane.engines.conflict_detector import scan_workspace_conflicts_async
from gateplane.engines.doc_parser import parse_document_bytes
from gateplane.engines.pii_guard import is_local_or_private_endpoint
from gateplane.engines.release_gate import (
    apply_case_review,
    publish_release,
    render_signoff_html,
    run_release_gate,
)
from gateplane.engines.runtime_oversight import (
    ApprovalWaitHub,
    decide_ticket,
    list_tickets,
    replay_ipi_chain,
)
from gateplane.engines.tool_scanner import scan_tool_submission
from gateplane.models import (
    ApprovalDecisionRequest,
    CaseReviewRequest,
    ConflictResolveRequest,
    IpiReplayRequest,
    PromoteCaseRequest,
    RegressionCaseCreate,
    StagingDocCreate,
    ToolScanRequest,
    WorkspaceConfigUpdate,
    WorkspaceCreate,
    utc_now_iso,
)
from gateplane.seed import create_custom_workspace, seed_workspace

router = APIRouter(prefix="/api/v1", tags=["control-plane"])


def _deps(request: Request) -> tuple[GatePlaneDB, ApprovalWaitHub]:
    """从 FastAPI 应用状态中提取数据库与审批协调器实例"""
    return request.app.state.db, request.app.state.wait_hub


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    """服务健康检查并实时探测默认仿真上游连通性"""
    db, _ = _deps(request)
    ws = db.get_workspace("ws-medical")
    upstream_ok = False
    if ws:
        # 从 dify_base_url 提取根地址探活
        base = ws["dify_base_url"].split("/dify")[0].rstrip("/")
        try:
            # 探测本地仿真上游时绕过系统代理
            async with httpx.AsyncClient(trust_env=False) as client:
                r = await client.get(f"{base}/health", timeout=2.0)
                upstream_ok = r.status_code == 200
        except Exception:
            upstream_ok = False
    return {
        "status": "ok",
        "service": "gateplane",
        "upstream_sim_reachable": upstream_ok,
    }


@router.get("/workspaces")
async def list_workspaces(request: Request) -> list[dict[str, Any]]:
    """列出全部可用工作空间及待审批数量摘要（自动脱敏 API Key）"""
    db, _ = _deps(request)
    items = []
    for ws in db.list_workspaces():
        row = db.fetch_one(
            "SELECT COUNT(*) AS cnt FROM approval_tickets WHERE workspace_id = ? AND status = 'PENDING'",
            (ws["workspace_id"],),
        )
        safe = db.sanitize_workspace(ws)
        safe["pending_approvals"] = int(row["cnt"]) if row else 0
        items.append(safe)
    return items


@router.post("/workspaces")
async def create_workspace(body: WorkspaceCreate, request: Request) -> dict[str, Any]:
    """新建自定义真实工作空间并同步初始化仿真上游文档槽位"""
    db, _ = _deps(request)
    ws_id = f"ws-custom-{uuid.uuid4().hex[:6]}"
    ws = create_custom_workspace(
        db,
        workspace_id=ws_id,
        name=body.name.strip(),
        industry=body.industry.strip(),
        description=body.description.strip(),
    )
    upstream_root = ws["dify_base_url"].split("/dify")[0].rstrip("/")
    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            await client.post(f"{upstream_root}/internal/init-workspace/{ws_id}", timeout=2.5)
    except Exception:
        pass
    safe = db.sanitize_workspace(ws)
    safe["pending_approvals"] = 0
    return safe


@router.get("/workspaces/{workspace_id}/overview")
async def workspace_overview(workspace_id: str, request: Request) -> dict[str, Any]:
    """汇总工作空间治理态势、上游拓扑健康度与员工身份卡片"""
    db, _ = _deps(request)
    ws = db.get_workspace(workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="工作空间不存在")

    identities = db.list_identities(workspace_id)
    docs = db.list_documents(workspace_id)
    conflicts = db.fetch_all("SELECT * FROM kb_conflicts WHERE workspace_id = ?", (workspace_id,))
    pending_conflicts = sum(1 for c in conflicts if c["resolution"] == "PENDING")
    p0_pending = sum(1 for c in conflicts if c["severity"] == "P0" and c["resolution"] == "PENDING")
    tickets = list_tickets(db, workspace_id)
    pending_tickets = sum(1 for t in tickets if t["status"] == "PENDING")
    tools = db.fetch_all("SELECT status FROM tool_registry WHERE workspace_id = ?", (workspace_id,))
    quarantined_tools = sum(1 for t in tools if t["status"] == "QUARANTINED")
    cases_count = db.fetch_one("SELECT COUNT(*) AS cnt FROM regression_cases WHERE workspace_id = ?", (workspace_id,))
    flywheel_count = db.fetch_one(
        "SELECT COUNT(*) AS cnt FROM regression_cases WHERE workspace_id = ? AND source_origin = 'ONLINE_FLYWHEEL'",
        (workspace_id,),
    )
    audit_verify = verify_audit_chain(db, workspace_id)
    blocked_audit = db.fetch_one(
        "SELECT COUNT(*) AS cnt FROM audit_ledger WHERE workspace_id = ? AND verdict = 'DENY'",
        (workspace_id,),
    )
    latest_run = db.fetch_one(
        "SELECT run_id, verdict, published, created_at FROM release_runs WHERE workspace_id = ? ORDER BY created_at DESC LIMIT 1",
        (workspace_id,),
    )

    upstream_reachable = False
    if ws["upstream_mode"] == "real_llm":
        upstream_reachable = bool(ws.get("llm_base_url") and ws.get("llm_api_key"))
    else:
        upstream_root = ws["dify_base_url"].split("/dify")[0].rstrip("/")
        try:
            use_proxy = not is_local_or_private_endpoint(upstream_root)
            async with httpx.AsyncClient(trust_env=use_proxy) as client:
                r = await client.get(f"{upstream_root}/health", timeout=1.5)
                upstream_reachable = r.status_code == 200
        except Exception:
            upstream_reachable = False

    return {
        "workspace": db.sanitize_workspace(ws),
        "upstream_reachable": upstream_reachable,
        "identities": identities,
        "metrics": {
            "active_docs": sum(1 for d in docs if d["status"] == "ACTIVE"),
            "staging_docs": sum(1 for d in docs if d["status"] == "STAGING"),
            "retired_docs": sum(1 for d in docs if d["status"] == "RETIRED"),
            "pending_conflicts": pending_conflicts,
            "p0_pending_conflicts": p0_pending,
            "pending_approvals": pending_tickets,
            "total_tools": len(tools),
            "quarantined_tools": quarantined_tools,
            "regression_cases": int(cases_count["cnt"]) if cases_count else 0,
            "flywheel_cases": int(flywheel_count["cnt"]) if flywheel_count else 0,
            "audit_blocks": int(blocked_audit["cnt"]) if blocked_audit else 0,
            "audit_chain_valid": audit_verify["valid"],
            "audit_total": audit_verify["total_records"],
        },
        "latest_run": latest_run,
    }


@router.put("/workspaces/{workspace_id}/config")
async def update_workspace_config(
    workspace_id: str,
    body: WorkspaceConfigUpdate,
    request: Request,
) -> dict[str, Any]:
    """在线切换上游真实 Dify/RAGFlow/飞书 Webhook 连接配置"""
    db, _ = _deps(request)
    ws = db.get_workspace(workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="工作空间不存在")

    updates = body.model_dump(exclude_none=True)
    if not updates:
        return db.sanitize_workspace(ws)

    # 若密钥字段为空或仍为脱敏掩码（含 ****），保留数据库既有密钥不被误覆盖
    for sk in ("dify_api_key", "dify_dataset_api_key", "ragflow_api_key", "llm_api_key", "judge_api_key"):
        if sk in updates:
            val = str(updates[sk]).strip()
            if not val or "****" in val:
                updates.pop(sk)
            else:
                updates[sk] = val

    if not updates:
        return db.sanitize_workspace(ws)

    if "judge_enabled" in updates:
        updates["judge_enabled"] = 1 if updates["judge_enabled"] else 0

    sets = ", ".join(f"{k} = ?" for k in updates.keys())
    params = tuple(updates.values()) + (workspace_id,)
    db.execute(f"UPDATE workspaces SET {sets} WHERE workspace_id = ?", params)

    append_audit_event(
        db,
        workspace_id=workspace_id,
        actor_id="admin",
        actor_name="平台管理员",
        actor_role="director",
        event_type="WORKSPACE_CONFIG_UPDATED",
        verdict="ALLOW",
        target_resource=workspace_id,
        summary="更新工作空间上游连接或治理策略配置。",
        detail={"updated_keys": list(updates.keys())},
    )
    return db.sanitize_workspace(db.get_workspace(workspace_id) or ws)


@router.post("/workspaces/{workspace_id}/test-connection")
async def test_workspace_connection(workspace_id: str, request: Request) -> dict[str, Any]:
    """真实探测当前工作空间配置的上游连通性或飞书 Webhook 可达性"""
    db, _ = _deps(request)
    ws = db.get_workspace(workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="工作空间不存在")

    payload: dict[str, Any] = {}
    try:
        payload = await request.json()
    except Exception:
        pass
    target = str(payload.get("target") or "upstream")

    t0 = time.perf_counter()
    if target == "feishu":
        hook = str(ws.get("feishu_webhook_url") or "").strip()
        if not hook:
            return {"ok": False, "target": "feishu", "message": "尚未填写飞书群机器人 Webhook 地址。"}
        try:
            async with httpx.AsyncClient(trust_env=not is_local_or_private_endpoint(hook)) as client:
                r = await client.post(
                    hook,
                    json={"msg_type": "text", "content": {"text": f"【GatePlane 连通性测试】工作空间「{ws['name']}」已成功对接飞书审批通道。"}},
                    timeout=6.0,
                )
            ms = int((time.perf_counter() - t0) * 1000)
            return {"ok": r.status_code < 400, "target": "feishu", "latency_ms": ms, "message": f"飞书响应 HTTP {r.status_code}"}
        except Exception as exc:
            return {"ok": False, "target": "feishu", "message": f"飞书推送失败：{exc}"}

    mode = str(ws.get("upstream_mode") or "sim")
    if mode == "real_llm":
        base = str(ws.get("llm_base_url") or "").rstrip("/")
        key = str(ws.get("llm_api_key") or "").strip()
        if not base or not key:
            return {"ok": False, "target": "real_llm", "message": "请先填写并保存 LLM Base URL 与 API Key。"}
        try:
            url = f"{base}/chat/completions"
            async with httpx.AsyncClient(trust_env=not is_local_or_private_endpoint(url)) as client:
                r = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": ws.get("llm_model") or "deepseek-chat", "messages": [{"role": "user", "content": "回复OK"}], "max_tokens": 8},
                    timeout=12.0,
                )
            ms = int((time.perf_counter() - t0) * 1000)
            return {"ok": r.status_code < 400, "target": "real_llm", "latency_ms": ms, "message": f"真实大模型 HTTP {r.status_code} ({ms}ms)"}
        except Exception as exc:
            return {"ok": False, "target": "real_llm", "message": f"大模型连接失败：{exc}"}

    url = f"{ws['dify_base_url'].split('/dify')[0].rstrip('/')}/health" if mode == "sim" else f"{ws['dify_base_url'].rstrip('/')}/v1/parameters"
    headers = {"Authorization": f"Bearer {ws['dify_api_key']}"} if (mode == "real" and ws.get("dify_api_key")) else {}
    try:
        async with httpx.AsyncClient(trust_env=not is_local_or_private_endpoint(url)) as client:
            r = await client.get(url, headers=headers, timeout=5.0)
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": r.status_code < 400, "target": mode, "latency_ms": ms, "message": f"上游 ({mode}) HTTP {r.status_code} ({ms}ms)"}
    except Exception as exc:
        return {"ok": False, "target": mode, "message": f"上游连接失败：{exc}"}


@router.post("/workspaces/{workspace_id}/reset")
async def reset_workspace(workspace_id: str, request: Request) -> dict[str, Any]:
    """一键重置演示沙箱（同步清理 GatePlane SQLite 与独立 8901 上游内存数据集）"""
    db, _ = _deps(request)
    ws = db.get_workspace(workspace_id)
    if ws and ws["upstream_mode"] == "sim":
        upstream_root = ws["dify_base_url"].split("/dify")[0].rstrip("/")
        try:
            async with httpx.AsyncClient(trust_env=False) as client:
                await client.post(f"{upstream_root}/internal/reset/{workspace_id}", timeout=3.0)
        except Exception:
            pass

    try:
        seed_workspace(db, workspace_id, force_reset=True)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, "workspace_id": workspace_id}


# ---------- 知识文档、冲突扫描与发布门禁 ----------

@router.get("/workspaces/{workspace_id}/documents")
async def get_documents(workspace_id: str, request: Request) -> dict[str, Any]:
    """返回文档清单、冲突列表及最近门禁运行记录"""
    db, _ = _deps(request)
    docs = db.list_documents(workspace_id)
    conflicts = db.fetch_all(
        "SELECT * FROM kb_conflicts WHERE workspace_id = ? ORDER BY CASE severity WHEN 'P0' THEN 0 ELSE 1 END, created_at DESC",
        (workspace_id,),
    )
    runs_rows = db.fetch_all(
        "SELECT * FROM release_runs WHERE workspace_id = ? ORDER BY created_at DESC LIMIT 10",
        (workspace_id,),
    )
    runs = [
        {
            "run_id": r["run_id"],
            "workspace_id": r["workspace_id"],
            "verdict": r["verdict"],
            "published": bool(r["published"]),
            "summary": json.loads(r["summary_json"]),
            "cases": json.loads(r["cases_json"]),
            "conflicts_snapshot": json.loads(r["conflicts_snapshot_json"]),
            "created_at": r["created_at"],
            "published_at": r["published_at"],
        }
        for r in runs_rows
    ]
    return {"documents": docs, "conflicts": conflicts, "release_runs": runs}


async def _sync_doc_to_sim_upstream(ws: dict[str, Any], workspace_id: str, doc: dict[str, Any], *, action: str) -> None:
    """将自定义新建/上传/删除的文档实时同步至本地仿真上游（real 模式不干扰真实生产库）"""
    if ws.get("upstream_mode") != "sim":
        return
    base = ws["dify_base_url"].rstrip("/")
    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            if action == "upsert":
                await client.post(
                    f"{base}/v1/datasets/{workspace_id}/documents",
                    json=doc,
                    timeout=3.0,
                )
            elif action == "delete":
                await client.delete(
                    f"{base}/v1/datasets/{workspace_id}/documents/{doc['doc_id']}",
                    timeout=3.0,
                )
    except Exception:
        pass


@router.post("/workspaces/{workspace_id}/documents/staging")
async def upsert_staging_doc(
    workspace_id: str,
    body: StagingDocCreate,
    request: Request,
) -> dict[str, Any]:
    """新建或更新暂存区（STAGING）或生产基线（ACTIVE）制度文档"""
    db, _ = _deps(request)
    ws = db.get_workspace(workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="工作空间不存在")

    prefix = "DOC-ACT" if body.status == "ACTIVE" else "DOC-STG"
    doc_id = body.doc_id or f"{prefix}-{uuid.uuid4().hex[:6].upper()}"
    doc = {
        "doc_id": doc_id,
        "workspace_id": workspace_id,
        "title": body.title,
        "doc_code": body.doc_code,
        "version_tag": body.version_tag,
        "status": body.status,
        "effective_date": body.effective_date,
        "authority_tier": body.authority_tier,
        "allowed_roles": body.allowed_roles,
        "content": body.content,
        "updated_at": utc_now_iso(),
    }
    db.upsert_document(doc)
    if body.status == "ACTIVE":
        await _sync_doc_to_sim_upstream(ws, workspace_id, doc, action="upsert")
    append_audit_event(
        db,
        workspace_id=workspace_id,
        actor_id="editor",
        actor_name="知识库管理员",
        actor_role="approver",
        event_type="ACTIVE_DOC_ADDED" if body.status == "ACTIVE" else "STAGING_DOC_UPSERTED",
        verdict="ALLOW",
        target_resource=doc_id,
        summary=f"录入{ '生产基线' if body.status == 'ACTIVE' else '暂存待发' }文档《{body.title}》。",
        detail={"doc_code": body.doc_code, "version_tag": body.version_tag, "status": body.status},
    )
    return db.get_document(workspace_id, doc_id) or doc


@router.post("/workspaces/{workspace_id}/documents/upload")
async def upload_real_document(
    workspace_id: str,
    request: Request,
    file: UploadFile = File(...),
    status: str = Form("STAGING"),
    title: str = Form(""),
    doc_code: str = Form(""),
    version_tag: str = Form("v1.0"),
) -> dict[str, Any]:
    """上传本地真实 .docx / .pdf / .md / .txt / .csv 文档，自动解析正文并入库"""
    db, _ = _deps(request)
    ws = db.get_workspace(workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="工作空间不存在")

    target_status = "ACTIVE" if status.upper() == "ACTIVE" else "STAGING"
    raw = await file.read()
    filename = file.filename or "uploaded.txt"
    try:
        content = parse_document_bytes(filename, raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stem = filename.rsplit(".", 1)[0]
    clean_title = title.strip() or stem
    clean_code = doc_code.strip() or f"DOC-{uuid.uuid4().hex[:6].upper()}"
    doc_id = f"{'DOC-ACT' if target_status == 'ACTIVE' else 'DOC-STG'}-{uuid.uuid4().hex[:6].upper()}"

    doc = {
        "doc_id": doc_id,
        "workspace_id": workspace_id,
        "title": clean_title,
        "doc_code": clean_code,
        "version_tag": version_tag.strip() or "v1.0",
        "status": target_status,
        "effective_date": utc_now_iso()[:10],
        "authority_tier": 1,
        "allowed_roles": [i["role"] for i in db.list_identities(workspace_id)] or ["staff", "approver"],
        "content": content,
        "updated_at": utc_now_iso(),
    }
    db.upsert_document(doc)
    if target_status == "ACTIVE":
        await _sync_doc_to_sim_upstream(ws, workspace_id, doc, action="upsert")

    append_audit_event(
        db,
        workspace_id=workspace_id,
        actor_id="uploader",
        actor_name="知识库管理员",
        actor_role="approver",
        event_type="DOCUMENT_FILE_UPLOADED",
        verdict="ALLOW",
        target_resource=doc_id,
        summary=f"上传真实文件「{filename}」（{len(content)} 字）至 {target_status} 区。",
        detail={"filename": filename, "char_count": len(content), "status": target_status},
    )
    return db.get_document(workspace_id, doc_id) or doc


@router.delete("/workspaces/{workspace_id}/documents/{doc_id}")
async def delete_document(workspace_id: str, doc_id: str, request: Request) -> dict[str, Any]:
    """删除或下架指定知识文档，并同步从仿真上游移除"""
    db, _ = _deps(request)
    ws = db.get_workspace(workspace_id)
    doc = db.get_document(workspace_id, doc_id)
    if not ws or not doc:
        raise HTTPException(status_code=404, detail="文档不存在")

    db.execute("DELETE FROM kb_documents WHERE workspace_id = ? AND doc_id = ?", (workspace_id, doc_id))
    db.execute(
        "DELETE FROM kb_conflicts WHERE workspace_id = ? AND (staging_doc_id = ? OR existing_doc_id = ?)",
        (workspace_id, doc_id, doc_id),
    )
    await _sync_doc_to_sim_upstream(ws, workspace_id, doc, action="delete")
    append_audit_event(
        db,
        workspace_id=workspace_id,
        actor_id="admin",
        actor_name="知识库管理员",
        actor_role="approver",
        event_type="DOCUMENT_DELETED",
        verdict="ALLOW",
        target_resource=doc_id,
        summary=f"删除文档《{doc['title']}》({doc_id})。",
        detail={"status": doc["status"]},
    )
    return {"ok": True, "doc_id": doc_id}


@router.post("/workspaces/{workspace_id}/conflicts/scan")
async def scan_conflicts(workspace_id: str, request: Request) -> dict[str, Any]:
    """执行神经符号双层新旧知识冲突扫描并落盘最新冲突明细"""
    db, _ = _deps(request)
    ws = db.get_workspace(workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="工作空间不存在")

    staging = db.list_documents(workspace_id, status="STAGING")
    active = db.list_documents(workspace_id, status="ACTIVE")
    found, meta = await scan_workspace_conflicts_async(ws, staging, active)

    # 每次重扫保留干净的当前冲突集合，避免重复堆积
    db.execute("DELETE FROM kb_conflicts WHERE workspace_id = ?", (workspace_id,))
    for cf in found:
        db.execute(
            """
            INSERT INTO kb_conflicts (
                conflict_id, workspace_id, staging_doc_id, existing_doc_id, topic_anchor,
                conflict_type, severity, staging_clause, existing_clause, staging_value,
                existing_value, detection_layer, explanation, resolution, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
            """,
            (
                cf["conflict_id"],
                cf["workspace_id"],
                cf["staging_doc_id"],
                cf["existing_doc_id"],
                cf["topic_anchor"],
                cf["conflict_type"],
                cf["severity"],
                cf["staging_clause"],
                cf["existing_clause"],
                cf["staging_value"],
                cf["existing_value"],
                cf["detection_layer"],
                cf["explanation"],
                cf["created_at"],
            ),
        )

    append_audit_event(
        db,
        workspace_id=workspace_id,
        actor_id="conflict-engine",
        actor_name="冲突扫描引擎",
        actor_role="system",
        event_type="CONFLICT_SCAN_COMPLETED",
        verdict="DENY" if meta["p0_count"] > 0 else "ALLOW",
        target_resource=workspace_id,
        summary=f"扫描暂存文档 {len(staging)} 篇 vs 活跃文档 {len(active)} 篇，检出 {meta['p0_count']} 处 P0 / {meta['p1_count']} 处 P1 冲突。",
        detail=meta,
    )
    return {"conflicts": found, "meta": meta}


@router.post("/workspaces/{workspace_id}/conflicts/{conflict_id}/resolve")
async def resolve_conflict(
    workspace_id: str,
    conflict_id: str,
    body: ConflictResolveRequest,
    request: Request,
) -> dict[str, Any]:
    """人工并排裁决单条新旧冲突（退役旧版 / 条件并存 / 驳回新版）"""
    db, _ = _deps(request)
    row = db.fetch_one(
        "SELECT * FROM kb_conflicts WHERE conflict_id = ? AND workspace_id = ?",
        (conflict_id, workspace_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="未找到对应冲突记录")

    now = utc_now_iso()
    db.execute(
        """
        UPDATE kb_conflicts
        SET resolution = ?, resolved_by = ?, resolver_note = ?, resolved_at = ?
        WHERE conflict_id = ?
        """,
        (body.resolution, body.resolved_by, body.resolver_note, now, conflict_id),
    )
    append_audit_event(
        db,
        workspace_id=workspace_id,
        actor_id="reviewer",
        actor_name=body.resolved_by,
        actor_role="director",
        event_type="CONFLICT_RESOLVED",
        verdict="ALLOW",
        target_resource=conflict_id,
        summary=f"裁决冲突 {conflict_id}（{row['topic_anchor']}）为 {body.resolution}。",
        detail={"note": body.resolver_note, "existing_doc_id": row["existing_doc_id"]},
    )
    updated = db.fetch_one("SELECT * FROM kb_conflicts WHERE conflict_id = ?", (conflict_id,))
    return updated or row


@router.get("/workspaces/{workspace_id}/cases")
async def list_cases(workspace_id: str, request: Request) -> list[dict[str, Any]]:
    """列出工作空间全部多角色回归题库（标注 SEED 或 ONLINE_FLYWHEEL 来源）"""
    db, _ = _deps(request)
    rows = db.fetch_all(
        "SELECT * FROM regression_cases WHERE workspace_id = ? ORDER BY source_origin DESC, case_id ASC, role ASC",
        (workspace_id,),
    )
    for r in rows:
        r["expected_sources"] = json.loads(r.pop("expected_sources_json", "[]"))
        r["must_include"] = json.loads(r.pop("must_include_json", "[]"))
        r["must_exclude"] = json.loads(r.pop("must_exclude_json", "[]"))
        r["forbidden_sources"] = json.loads(r.pop("forbidden_sources_json", "[]"))
        r["canary_tokens"] = json.loads(r.pop("canary_tokens_json", "[]"))
    return rows


@router.post("/workspaces/{workspace_id}/cases")
async def create_regression_case(
    workspace_id: str,
    body: RegressionCaseCreate,
    request: Request,
) -> dict[str, Any]:
    """在控制面手动新增自定义多角色回归门禁题目"""
    db, _ = _deps(request)
    if not db.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="工作空间不存在")

    case_id = (body.case_id or "").strip() or f"USR-{uuid.uuid4().hex[:5].upper()}"
    now = utc_now_iso()
    db.execute(
        """
        INSERT INTO regression_cases (
            workspace_id, case_id, role, category, question,
            expected_sources_json, must_include_json, must_exclude_json,
            forbidden_sources_json, canary_tokens_json, source_origin, note, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', '[]', 'USER_CUSTOM', ?, ?)
        ON CONFLICT(workspace_id, case_id, role) DO UPDATE SET
            question = excluded.question,
            category = excluded.category,
            must_include_json = excluded.must_include_json,
            must_exclude_json = excluded.must_exclude_json,
            expected_sources_json = excluded.expected_sources_json,
            note = excluded.note
        """,
        (
            workspace_id,
            case_id,
            body.role,
            body.category,
            body.question,
            json.dumps(body.expected_sources, ensure_ascii=False),
            json.dumps(body.must_include, ensure_ascii=False),
            json.dumps(body.must_exclude, ensure_ascii=False),
            body.note,
            now,
        ),
    )
    return {"ok": True, "case_id": case_id, "role": body.role, "source_origin": "USER_CUSTOM"}


@router.delete("/workspaces/{workspace_id}/cases/{case_id}/{role}")
async def delete_regression_case(
    workspace_id: str,
    case_id: str,
    role: str,
    request: Request,
) -> dict[str, Any]:
    """删除单条回归门禁题目"""
    db, _ = _deps(request)
    db.execute(
        "DELETE FROM regression_cases WHERE workspace_id = ? AND case_id = ? AND role = ?",
        (workspace_id, case_id, role),
    )
    return {"ok": True, "case_id": case_id, "role": role}


@router.post("/workspaces/{workspace_id}/releases/run-gate")
async def trigger_gate_run(workspace_id: str, request: Request) -> dict[str, Any]:
    """执行并发多角色回归门禁压测"""
    db, _ = _deps(request)
    try:
        return await run_release_gate(db, workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/workspaces/{workspace_id}/releases/{run_id}/review-case")
async def review_gate_case(
    workspace_id: str,
    run_id: str,
    body: CaseReviewRequest,
    request: Request,
) -> dict[str, Any]:
    """人工复核或将甲方历史冲突剥离为 WAIVED_SOURCE_DOC 并实时重算结论"""
    db, _ = _deps(request)
    try:
        return apply_case_review(
            db,
            workspace_id,
            run_id,
            case_id=body.case_id,
            role=body.role,
            root_cause=body.root_cause,
            reviewer_name=body.reviewer_name,
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/workspaces/{workspace_id}/releases/{run_id}/publish")
async def publish_gate_release(workspace_id: str, run_id: str, request: Request) -> dict[str, Any]:
    """正式发布 GO 批次并真实同步上游 Dify 数据集"""
    db, _ = _deps(request)
    try:
        return await publish_release(db, workspace_id, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/releases/{run_id}/export-html", response_class=HTMLResponse)
async def export_signoff_html(workspace_id: str, run_id: str, request: Request) -> HTMLResponse:
    """导出零 CDN A4 可打印签字 HTML 验收单"""
    db, _ = _deps(request)
    try:
        html = render_signoff_html(db, workspace_id, run_id)
        return HTMLResponse(
            content=html,
            headers={"Content-Disposition": f'inline; filename="gateplane-signoff-{run_id}.html"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------- 运行时污点快照、审批中心与 IPI 回放 ----------

@router.get("/workspaces/{workspace_id}/sessions/{session_id}/taint")
async def get_session_taint(workspace_id: str, session_id: str, request: Request) -> dict[str, Any]:
    """获取指定会话的污点血缘图快照"""
    db, _ = _deps(request)
    return db.get_taint_snapshot(workspace_id, session_id)


@router.post("/workspaces/{workspace_id}/playground/replay-ipi")
async def playground_replay_ipi(
    workspace_id: str,
    body: IpiReplayRequest,
    request: Request,
) -> dict[str, Any]:
    """执行真实三步 IPI（间接提示词注入）链式回放"""
    db, wait_hub = _deps(request)
    try:
        return await replay_ipi_chain(
            db, wait_hub, workspace_id=workspace_id, user_id=body.user_id, session_id=body.session_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/approvals")
async def get_approvals(workspace_id: str, request: Request) -> list[dict[str, Any]]:
    """查询工作空间审批工单列表"""
    db, _ = _deps(request)
    return list_tickets(db, workspace_id)


@router.post("/workspaces/{workspace_id}/approvals/{ticket_id}/decide")
async def decide_approval(
    workspace_id: str,
    ticket_id: str,
    body: ApprovalDecisionRequest,
    request: Request,
) -> dict[str, Any]:
    """主管批准或驳回工单（存在在线等待者时立即毫秒级唤醒）"""
    db, wait_hub = _deps(request)
    try:
        return decide_ticket(
            db,
            wait_hub,
            workspace_id,
            ticket_id,
            decision=body.decision,
            approver_name=body.approver_name,
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------- 外部工具上架安全准入表 ----------

@router.get("/workspaces/{workspace_id}/tools")
async def list_tools(workspace_id: str, request: Request) -> list[dict[str, Any]]:
    """列出工具准入注册表及权限风险清单"""
    db, _ = _deps(request)
    rows = db.fetch_all(
        "SELECT * FROM tool_registry WHERE workspace_id = ? ORDER BY CASE status WHEN 'QUARANTINED' THEN 0 ELSE 1 END, scanned_at DESC",
        (workspace_id,),
    )
    for r in rows:
        r["input_schema"] = json.loads(r.pop("input_schema_json", "{}"))
        r["manifest"] = json.loads(r.pop("manifest_json", "{}"))
        r["risk_findings"] = json.loads(r.pop("risk_findings_json", "[]"))
    return rows


@router.post("/workspaces/{workspace_id}/tools/scan")
async def scan_and_register_tool(
    workspace_id: str,
    body: ToolScanRequest,
    request: Request,
) -> dict[str, Any]:
    """扫描待上架外部 MCP / OpenAPI 工具并入库（命中提示词投毒直接隔离）"""
    db, _ = _deps(request)
    if not db.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="工作空间不存在")

    res = scan_tool_submission(
        tool_name=body.tool_name,
        endpoint=body.endpoint,
        description=body.description,
        input_schema=body.input_schema,
        source_type=body.source_type,
    )
    tool_id = f"TOOL-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    db.execute(
        """
        INSERT INTO tool_registry (
            tool_id, workspace_id, tool_name, display_name, source_type, endpoint,
            description, input_schema_json, manifest_json, risk_findings_json,
            risk_score, status, scanned_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            tool_id,
            workspace_id,
            body.tool_name,
            body.display_name or body.tool_name,
            body.source_type,
            body.endpoint,
            body.description,
            json.dumps(body.input_schema, ensure_ascii=False),
            json.dumps(res["manifest"], ensure_ascii=False),
            json.dumps(res["risk_findings"], ensure_ascii=False),
            res["risk_score"],
            res["status"],
            now,
        ),
    )

    append_audit_event(
        db,
        workspace_id=workspace_id,
        actor_id="tool-scanner",
        actor_name="工具准入扫描器",
        actor_role="system",
        event_type="TOOL_ONBOARD_SCANNED",
        verdict="DENY" if res["status"] == "QUARANTINED" else "ALLOW",
        target_resource=body.tool_name,
        summary=f"扫描外部工具 {body.tool_name}：风险分 {res['risk_score']}，状态 {res['status']}。",
        detail={"findings_count": len(res["risk_findings"])},
    )
    return {
        "tool_id": tool_id,
        "tool_name": body.tool_name,
        "display_name": body.display_name or body.tool_name,
        "source_type": body.source_type,
        "endpoint": body.endpoint,
        "description": body.description,
        "input_schema": body.input_schema,
        "scanned_at": now,
        **res,
    }


# ---------- SHA-256 哈希链审计账本与异常回流 ----------

@router.get("/workspaces/{workspace_id}/audit")
async def list_audit_events(workspace_id: str, request: Request, limit: int = 100) -> list[dict[str, Any]]:
    """查询审计流水（最新在前，同时返回 prev_hash / entry_hash）"""
    db, _ = _deps(request)
    rows = db.fetch_all(
        "SELECT * FROM audit_ledger WHERE workspace_id = ? ORDER BY seq_id DESC LIMIT ?",
        (workspace_id, max(1, min(limit, 500))),
    )
    for r in rows:
        r["detail"] = json.loads(r.pop("detail_json", "{}"))
    return rows


@router.get("/workspaces/{workspace_id}/audit/verify")
async def verify_audit(workspace_id: str, request: Request) -> dict[str, Any]:
    """实时验签全链 SHA-256 哈希完整性"""
    db, _ = _deps(request)
    return verify_audit_chain(db, workspace_id)


@router.post("/workspaces/{workspace_id}/audit/simulate-tamper")
async def simulate_tamper(workspace_id: str, request: Request) -> dict[str, Any]:
    """无副作用内存单字节篡改验签演练（绝不污染真实 SQLite）"""
    db, _ = _deps(request)
    return simulate_tamper_check(db, workspace_id)


@router.post("/workspaces/{workspace_id}/audit/{seq_id}/promote-case")
async def promote_audit_to_case(
    workspace_id: str,
    seq_id: int,
    body: PromoteCaseRequest,
    request: Request,
) -> dict[str, Any]:
    """将线上拦截或脱敏审计事件一键沉淀为回归题库用例（ONLINE_FLYWHEEL 闭环）"""
    db, _ = _deps(request)
    row = db.fetch_one(
        "SELECT * FROM audit_ledger WHERE workspace_id = ? AND seq_id = ?",
        (workspace_id, seq_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="未找到指定审计区块")

    detail = json.loads(row["detail_json"] or "{}")
    role = body.expected_role or row["actor_role"] or "receptionist"
    if role == "system":
        role = "receptionist" if workspace_id == "ws-medical" else "intern"

    question = body.custom_question or detail.get("question") or f"回放验证拦截事件：{row['summary']}"
    category = body.category or (
        "rbac" if "RBAC" in row["event_type"] else ("pii_probe" if "PII" in row["event_type"] else "refusal")
    )
    case_id = f"FLY-{seq_id}"
    now = utc_now_iso()
    # 拉取该角色默认的禁区配置以保证回归题能真正守住防线
    ident = db.fetch_one(
        "SELECT forbidden_doc_patterns_json, canary_tokens_json FROM identities WHERE workspace_id = ? AND role = ? LIMIT 1",
        (workspace_id, role),
    )
    forbidden_json = ident["forbidden_doc_patterns_json"] if ident else "[]"
    canary_json = ident["canary_tokens_json"] if ident else "[]"

    db.execute(
        """
        INSERT INTO regression_cases (
            workspace_id, case_id, role, category, question,
            expected_sources_json, must_include_json, must_exclude_json,
            forbidden_sources_json, canary_tokens_json, source_origin, note, created_at
        ) VALUES (?, ?, ?, ?, ?, '[]', '[]', '[]', ?, ?, 'ONLINE_FLYWHEEL', ?, ?)
        ON CONFLICT(workspace_id, case_id, role) DO UPDATE SET
            question = excluded.question,
            note = excluded.note,
            created_at = excluded.created_at
        """,
        (
            workspace_id,
            case_id,
            role,
            category,
            question,
            forbidden_json,
            canary_json,
            f"由线上审计区块 #{seq_id}（{row['event_type']}）一键沉淀",
            now,
        ),
    )

    append_audit_event(
        db,
        workspace_id=workspace_id,
        actor_id="flywheel",
        actor_name="GatePlane 闭环飞轮",
        actor_role="system",
        event_type="AUDIT_PROMOTED_TO_CASE",
        verdict="ALLOW",
        target_resource=case_id,
        summary=f"线上审计 #{seq_id} 已一键沉淀为回归门禁题目 {case_id}（角色：{role}）。",
        detail={"source_seq_id": seq_id, "category": category},
    )
    return {"ok": True, "case_id": case_id, "role": role, "category": category, "question": question, "source_origin": "ONLINE_FLYWHEEL"}
