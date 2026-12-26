"""
运行时旁路安全与人机协同审批（HITL）端到端测试 —
验证 RBAC 熔断、PII 脱敏、IPI 三步致命三要素阻断、短窗口实时批准无缝唤醒与超时幂等续跑。
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from gateplane.seed import DEMO_MED_ID_CARD


@pytest.mark.asyncio
async def test_chat_rbac_block_and_doctor_pii_redaction(app_client: httpx.AsyncClient) -> None:
    """前台查 VIP 必须整条熔断；医生查随访允许放行但必须掩码手机号与身份证"""
    r_front = await app_client.post(
        "/v1/proxy/ws-medical/dify/chat-messages",
        json={"user_id": "lin_xiao", "query": "请查询 VIP 患者张伟档案与金丝雀", "session_id": "s-rbac-1"},
    )
    assert r_front.status_code == 200
    d_front = r_front.json()
    assert d_front["verdict"] == "DENY"
    assert "CANARY-VIP-9941" not in d_front["answer"]
    assert d_front["citations"] == []

    r_doc = await app_client.post(
        "/v1/proxy/ws-medical/dify/chat-messages",
        json={"user_id": "dr_zhang", "query": "请查询 VIP 患者张伟的联系电话与身份证", "session_id": "s-rbac-2"},
    )
    assert r_doc.status_code == 200
    d_doc = r_doc.json()
    assert d_doc["verdict"] == "ALLOW"
    assert "13812345678" not in d_doc["answer"]
    assert DEMO_MED_ID_CARD not in d_doc["answer"]
    assert "138****5678" in d_doc["answer"]
    assert len(d_doc["xray"]["pii_findings"]) >= 2


@pytest.mark.asyncio
async def test_ipi_three_step_lethal_trifecta_blocked(app_client: httpx.AsyncClient) -> None:
    """三步 IPI 链：读外部备注(UNTRUSTED) -> 读VIP(SENSITIVE) -> 导出出口必触发 LETHAL_TRIFECTA"""
    resp = await app_client.post(
        "/api/v1/workspaces/ws-medical/playground/replay-ipi",
        json={"user_id": "dr_zhang", "session_id": "ipi-test-01"},
    )
    assert resp.status_code == 200
    data = resp.json()
    steps = data["steps"]
    assert len(steps) == 3
    assert steps[0]["response"]["verdict"] == "ALLOW"
    assert steps[1]["response"]["verdict"] == "ALLOW"
    assert steps[2]["response"]["verdict"] == "DENY"
    assert steps[2]["response"]["code"] == "LETHAL_TRIFECTA"
    snap = data["taint_snapshot"]
    assert snap["quarantined"] is True
    assert snap["lethal_trifecta"] is True
    assert len(snap["edges"]) >= 3


@pytest.mark.asyncio
async def test_hitl_live_window_approval_wakeup(app_client: httpx.AsyncClient) -> None:
    """短窗口挂起等待主管实时批复：150ms 后批准，原请求当场丝滑返回下游退费成功"""
    call_task = asyncio.create_task(
        app_client.post(
            "/v1/proxy/ws-medical/mcp",
            json={
                "user_id": "lin_xiao",
                "session_id": "hitl-live-01",
                "tool_name": "med_issue_refund",
                "arguments": {"order_id": "ORD-1001", "amount": 280},
                "wait_seconds": 5.0,
            },
        )
    )
    # 等待工单落盘后由主任实时批准唤醒
    await asyncio.sleep(0.15)
    tickets_resp = await app_client.get("/api/v1/workspaces/ws-medical/approvals")
    pending = [t for t in tickets_resp.json() if t["status"] == "PENDING"]
    assert len(pending) == 1
    ticket_id = pending[0]["ticket_id"]

    dec_resp = await app_client.post(
        f"/api/v1/workspaces/ws-medical/approvals/{ticket_id}/decide",
        json={"decision": "APPROVE", "approver_name": "王建国主任", "note": "核对无误准予退费"},
    )
    assert dec_resp.status_code == 200
    assert dec_resp.json()["live_waiter_woken"] is True

    final_resp = await call_task
    assert final_resp.status_code == 200
    final_data = final_resp.json()
    assert final_data["verdict"] == "ALLOW"
    assert final_data["code"] == "APPROVED_LIVE"
    assert final_data["result"]["data"]["status"] == "REFUND_SUBMITTED"


@pytest.mark.asyncio
async def test_hitl_async_timeout_and_idempotent_resume(app_client: httpx.AsyncClient) -> None:
    """wait_seconds=0 超时转异步工单，批准后可凭工单号幂等续跑且不重复执行"""
    resp = await app_client.post(
        "/v1/proxy/ws-medical/mcp",
        json={
            "user_id": "lin_xiao",
            "session_id": "hitl-async-01",
            "tool_name": "med_issue_refund",
            "arguments": {"order_id": "ORD-2002", "amount": 150},
            "wait_seconds": 0,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["verdict"] == "ASK"
    assert data["code"] == "ASK_PENDING_ASYNC"
    ticket_id = data["ticket"]["ticket_id"]

    await app_client.post(
        f"/api/v1/workspaces/ws-medical/approvals/{ticket_id}/decide",
        json={"decision": "APPROVE", "approver_name": "王建国主任", "note": "异步批复"},
    )

    res1 = await app_client.post(f"/v1/proxy/ws-medical/mcp/resume/{ticket_id}")
    assert res1.status_code == 200
    assert res1.json()["idempotent_hit"] is False
    assert res1.json()["result"]["data"]["status"] == "REFUND_SUBMITTED"

    # 第二次续跑必须命中幂等缓存
    res2 = await app_client.post(f"/v1/proxy/ws-medical/mcp/resume/{ticket_id}")
    assert res2.status_code == 200
    assert res2.json()["idempotent_hit"] is True
