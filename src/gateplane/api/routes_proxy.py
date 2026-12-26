"""
GatePlane 旁路数据面代理路由（/v1/proxy/*）—
对外暴露兼容以下三类标准协议的零侵入拦截入口：
1. Dify / RAGFlow 对话代理（/{ws}/dify/chat-messages）；
2. OpenAI SDK 100% 兼容代理（/{ws}/openai/v1/chat/completions），可直连任意客户端/Python openai 库；
3. Streamable HTTP MCP 代理与标准 JSON-RPC 2.0 服务端（/{ws}/mcp、/{ws}/mcp/rpc、/{ws}/mcp/resume/{ticket_id}），
   可直接写入 Cursor / Claude Desktop / Dify 的 mcpServers 配置真用。
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from gateplane.db import GatePlaneDB
from gateplane.engines.runtime_oversight import (
    ApprovalWaitHub,
    guard_chat_exchange,
    guard_mcp_call,
    resume_ticket,
)
from gateplane.models import ChatProxyRequest, McpProxyRequest

router = APIRouter(prefix="/v1/proxy", tags=["data-plane-proxy"])


def _deps(request: Request) -> tuple[GatePlaneDB, ApprovalWaitHub]:
    """提取应用挂载的数据库与审批协调器"""
    return request.app.state.db, request.app.state.wait_hub


def _resolve_default_user(db: GatePlaneDB, workspace_id: str, preferred: str | None) -> str:
    """从请求头/参数提取员工 user_id；若未传入则回退至该空间权限最低的一线员工身份（最小权限原则）"""
    if preferred and preferred.strip():
        return preferred.strip()
    identities = db.list_identities(workspace_id)
    if not identities:
        raise ValueError(f"工作空间 {workspace_id} 尚未配置员工身份")
    return identities[0]["user_id"]


@router.post("/{workspace_id}/dify/chat-messages")
async def proxy_dify_chat(
    workspace_id: str,
    body: ChatProxyRequest,
    request: Request,
) -> dict[str, Any]:
    """旁路拦截 Dify / RAGFlow 对话请求，执行切片级 RBAC 熔断与 PII 脱敏"""
    db, _ = _deps(request)
    try:
        return await guard_chat_exchange(
            db,
            workspace_id=workspace_id,
            user_id=body.user_id,
            query=body.query,
            session_id=body.session_id,
            provider=body.provider,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"上游对话接口调用异常: {exc}") from exc


@router.post("/{workspace_id}/openai/v1/chat/completions")
async def proxy_openai_compatible_chat(
    workspace_id: str,
    body: dict[str, Any],
    request: Request,
) -> dict[str, Any]:
    """
    OpenAI SDK 100% 兼容代理接口：
    支持通过 X-GatePlane-User 请求头或 body.user 透传员工身份，
    返回标准 chat.completion 对象并附带 gateplane_xray 治理透视字段。
    """
    db, _ = _deps(request)
    messages = body.get("messages") or []
    user_query = ""
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            user_query = str(msg.get("content") or "")
            break
    if not user_query:
        raise HTTPException(status_code=400, detail="messages 中缺少 role='user' 的提问内容")

    raw_user = request.headers.get("X-GatePlane-User") or body.get("user")
    try:
        user_id = _resolve_default_user(db, workspace_id, str(raw_user) if raw_user else None)
        session_id = request.headers.get("X-GatePlane-Session") or f"oai-{uuid.uuid4().hex[:8]}"
        res = await guard_chat_exchange(
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            query=user_query,
            session_id=session_id,
            provider="dify",
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"OpenAI 兼容代理调用上游失败: {exc}") from exc

    return {
        "id": f"chatcmpl-gp-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": str(body.get("model") or "gateplane-governed"),
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": res["answer"]},
                "finish_reason": "stop" if res["verdict"] == "ALLOW" else "content_filter",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "gateplane_verdict": res["verdict"],
        "gateplane_xray": res["xray"],
        "gateplane_citations": res["citations"],
    }


@router.post("/{workspace_id}/mcp")
async def proxy_mcp_call(
    workspace_id: str,
    body: McpProxyRequest,
    request: Request,
) -> dict[str, Any]:
    """旁路拦截内部/控制台发起的 MCP 工具调用，执行准入/污点/飞书 HITL 审批"""
    db, wait_hub = _deps(request)
    try:
        return await guard_mcp_call(
            db,
            wait_hub,
            workspace_id=workspace_id,
            user_id=body.user_id,
            session_id=body.session_id,
            tool_name=body.tool_name,
            arguments=body.arguments,
            wait_seconds=body.wait_seconds,
            notify_feishu=body.notify_feishu,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"上游 MCP 服务调用异常: {exc}") from exc


@router.post("/{workspace_id}/mcp/rpc")
async def proxy_mcp_jsonrpc(
    workspace_id: str,
    rpc: dict[str, Any],
    request: Request,
    user_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """
    标准 MCP Streamable HTTP JSON-RPC 2.0 代理服务端：
    可直接填入 Cursor / Claude Desktop / Dify 作为受控 MCP Server URL。
    tools/list 会自动过滤掉已隔离（QUARANTINED）的投毒工具；tools/call 全程受污点与 HITL 审批监管。
    """
    db, wait_hub = _deps(request)
    if not db.get_workspace(workspace_id):
        raise HTTPException(status_code=404, detail="工作空间不存在")

    req_id = rpc.get("id")
    method = str(rpc.get("method") or "")
    params = rpc.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2025-03-26",
                "serverInfo": {"name": f"GatePlane ({workspace_id})", "version": "0.2.0"},
                "capabilities": {"tools": {"listChanged": False}},
            },
        }

    if method.startswith("notifications/"):
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        rows = db.fetch_all(
            "SELECT tool_name, description, input_schema_json FROM tool_registry WHERE workspace_id = ? AND status = 'APPROVED'",
            (workspace_id,),
        )
        tools = [
            {
                "name": r["tool_name"],
                "description": r["description"],
                "inputSchema": json.loads(r["input_schema_json"] or '{"type":"object","properties":{}}'),
            }
            for r in rows
        ]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        try:
            eff_user = _resolve_default_user(
                db, workspace_id, user_id or request.headers.get("X-GatePlane-User")
            )
            eff_sess = session_id or request.headers.get("X-GatePlane-Session") or f"mcp-{uuid.uuid4().hex[:8]}"
            res = await guard_mcp_call(
                db,
                wait_hub,
                workspace_id=workspace_id,
                user_id=eff_user,
                session_id=eff_sess,
                tool_name=tool_name,
                arguments=arguments,
                wait_seconds=0,
            )
        except ValueError as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32004, "message": str(exc)}}

        if res["verdict"] == "DENY":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": f"【GatePlane 阻断｜{res['code']}】{res['reason']}"}],
                },
            }
        if res["verdict"] == "ASK":
            tk_id = (res.get("ticket") or {}).get("ticket_id", "")
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": f"【GatePlane 挂起审批｜工单 {tk_id}】{res['reason']}"}],
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "isError": False,
                "content": [{"type": "text", "text": json.dumps(res["result"], ensure_ascii=False)}],
            },
        }

    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


@router.post("/{workspace_id}/mcp/resume/{ticket_id}")
async def proxy_mcp_resume(
    workspace_id: str,
    ticket_id: str,
    request: Request,
) -> dict[str, Any]:
    """审批通过后凭工单号幂等续跑下游 MCP 调用"""
    db, _ = _deps(request)
    try:
        return await resume_ticket(db, workspace_id, ticket_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
