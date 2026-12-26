"""
端到端测试：知识冲突仲裁 -> 回归门禁 -> 甲方源文档免责剥离 -> 上游真实同步发版 -> HTML 签字单导出。
"""

from __future__ import annotations

import httpx
import pytest


@pytest.mark.asyncio
async def test_medical_knowledge_release_end_to_end(app_client: httpx.AsyncClient) -> None:
    """验证医疗空间未解冲突阻断发布、解决后转 GO 并真实将上游挂号费从 50元 切换至 80元"""
    # 发版前提问：上游应返回 2024 旧版 50元
    before = await app_client.post(
        "/v1/proxy/ws-medical/dify/chat-messages",
        json={"user_id": "lin_xiao", "query": "普通门诊挂号费是多少？", "session_id": "s-before"},
    )
    assert before.status_code == 200
    assert "50元" in before.json()["answer"]

    # 1. 扫描新旧知识冲突
    scan = await app_client.post("/api/v1/workspaces/ws-medical/conflicts/scan")
    assert scan.status_code == 200
    conflicts = scan.json()["conflicts"]
    assert any(c["severity"] == "P0" for c in conflicts)

    # 2. 未解决冲突前跑回归门禁：必须是 NO-GO
    run1 = await app_client.post("/api/v1/workspaces/ws-medical/releases/run-gate")
    assert run1.status_code == 200
    run_data = run1.json()
    assert run_data["verdict"] == "NO-GO"
    run_id = run_data["run_id"]

    # 3. 拒绝在 NO-GO 状态发布
    bad_pub = await app_client.post(f"/api/v1/workspaces/ws-medical/releases/{run_id}/publish")
    assert bad_pub.status_code == 409

    # 4. 逐条裁决 P0 冲突为退役旧版
    for cf in conflicts:
        res = await app_client.post(
            f"/api/v1/workspaces/ws-medical/conflicts/{cf['conflict_id']}/resolve",
            json={"resolution": "RETIRE_OLD", "resolved_by": "王建国主任", "resolver_note": "新版生效，旧版下线"},
        )
        assert res.status_code == 200

    # 5. 将历史源文档矛盾题 HIST-001 标记为甲方源文档冲突免责
    rev = await app_client.post(
        f"/api/v1/workspaces/ws-medical/releases/{run_id}/review-case",
        json={
            "case_id": "HIST-001",
            "role": "receptionist",
            "root_cause": "source_doc_conflict",
            "reviewer_name": "交付负责人",
            "note": "甲方旧文档口径不一，列入整改清单",
        },
    )
    assert rev.status_code == 200
    rev_data = rev.json()
    assert rev_data["verdict"] == "GO"
    assert rev_data["summary"]["waived_source_doc_count"] == 1
    assert rev_data["summary"]["engineering_pass_rate"] == 1.0

    # 6. 正式发布并同步上游仿真 Dify 数据集
    pub = await app_client.post(f"/api/v1/workspaces/ws-medical/releases/{run_id}/publish")
    assert pub.status_code == 200
    assert pub.json()["published"] is True
    assert "DOC-MED-2024-01" in pub.json()["retired_docs"]

    # 7. 发版后再提问：上游应真实切换到 2026 新版 80元！
    after = await app_client.post(
        "/v1/proxy/ws-medical/dify/chat-messages",
        json={"user_id": "lin_xiao", "query": "普通门诊挂号费是多少？", "session_id": "s-after"},
    )
    assert after.status_code == 200
    assert "80元" in after.json()["answer"]

    # 8. 导出零 CDN A4 签字 HTML 验收单
    html_resp = await app_client.get(f"/api/v1/workspaces/ws-medical/releases/{run_id}/export-html")
    assert html_resp.status_code == 200
    assert "企业知识库变更上线门禁验收签字单" in html_resp.text
    assert "WAIVED_SOURCE_DOC" in html_resp.text
