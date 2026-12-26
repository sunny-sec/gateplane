"""
只追加 SHA-256 哈希链防篡改审计账本引擎 —
每条审计日志通过 prev_hash 与规范化 JSON 载荷计算 entry_hash；
支持实时全链完整性校验与“无副作用内存单字节篡改演练”，绝不污染真实数据库。
"""

from __future__ import annotations

import copy
import json
from typing import Any

from gateplane.config import GENESIS_HASH
from gateplane.db import GatePlaneDB, sha256_text
from gateplane.models import utc_now_iso


def compute_entry_hash(
    *,
    workspace_id: str,
    timestamp: str,
    actor_id: str,
    actor_name: str,
    actor_role: str,
    event_type: str,
    verdict: str,
    target_resource: str,
    summary: str,
    detail_json: str,
    prev_hash: str,
) -> str:
    """基于固定字段顺序与前置哈希计算当前审计区块的 SHA-256 摘要"""
    canonical = json.dumps(
        {
            "workspace_id": workspace_id,
            "timestamp": timestamp,
            "actor_id": actor_id,
            "actor_name": actor_name,
            "actor_role": actor_role,
            "event_type": event_type,
            "verdict": verdict,
            "target_resource": target_resource,
            "summary": summary,
            "detail_json": detail_json,
            "prev_hash": prev_hash,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256_text(canonical)


def append_audit_event(
    db: GatePlaneDB,
    *,
    workspace_id: str,
    actor_id: str,
    actor_name: str,
    actor_role: str,
    event_type: str,
    verdict: str,
    target_resource: str,
    summary: str,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """向指定工作空间哈希链追加一条只读不可篡改的审计事件"""
    last = db.fetch_one(
        "SELECT entry_hash FROM audit_ledger WHERE workspace_id = ? ORDER BY seq_id DESC LIMIT 1",
        (workspace_id,),
    )
    prev_hash = str(last["entry_hash"]) if last else GENESIS_HASH
    ts = utc_now_iso()
    detail_str = json.dumps(detail or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    entry_hash = compute_entry_hash(
        workspace_id=workspace_id,
        timestamp=ts,
        actor_id=actor_id,
        actor_name=actor_name,
        actor_role=actor_role,
        event_type=event_type,
        verdict=verdict,
        target_resource=target_resource,
        summary=summary,
        detail_json=detail_str,
        prev_hash=prev_hash,
    )
    cur = db.execute(
        """
        INSERT INTO audit_ledger (
            workspace_id, timestamp, actor_id, actor_name, actor_role,
            event_type, verdict, target_resource, summary, detail_json, prev_hash, entry_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            ts,
            actor_id,
            actor_name,
            actor_role,
            event_type,
            verdict,
            target_resource,
            summary,
            detail_str,
            prev_hash,
            entry_hash,
        ),
    )
    return {
        "seq_id": cur.lastrowid,
        "workspace_id": workspace_id,
        "timestamp": ts,
        "actor_id": actor_id,
        "actor_name": actor_name,
        "actor_role": actor_role,
        "event_type": event_type,
        "verdict": verdict,
        "target_resource": target_resource,
        "summary": summary,
        "detail": detail or {},
        "prev_hash": prev_hash,
        "entry_hash": entry_hash,
    }


def _verify_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """对审计记录序列逐块重算并检验 prev_hash 连续性与 entry_hash 一致性"""
    expected_prev = GENESIS_HASH
    for idx, row in enumerate(rows):
        if row["prev_hash"] != expected_prev:
            return {
                "valid": False,
                "total_records": len(rows),
                "broken_index": idx,
                "broken_seq_id": row["seq_id"],
                "reason": "PREV_HASH_MISMATCH",
                "expected_hash": expected_prev,
                "actual_hash": row["prev_hash"],
                "message": f"区块 #{row['seq_id']} 前置哈希断裂，疑似历史记录被删改或插入。",
            }
        recomputed = compute_entry_hash(
            workspace_id=row["workspace_id"],
            timestamp=row["timestamp"],
            actor_id=row["actor_id"],
            actor_name=row["actor_name"],
            actor_role=row["actor_role"],
            event_type=row["event_type"],
            verdict=row["verdict"],
            target_resource=row["target_resource"],
            summary=row["summary"],
            detail_json=row["detail_json"],
            prev_hash=row["prev_hash"],
        )
        if row["entry_hash"] != recomputed:
            return {
                "valid": False,
                "total_records": len(rows),
                "broken_index": idx,
                "broken_seq_id": row["seq_id"],
                "reason": "ENTRY_HASH_TAMPERED",
                "expected_hash": recomputed,
                "actual_hash": row["entry_hash"],
                "message": f"区块 #{row['seq_id']} 内容摘要不匹配，检测到字段被非法篡改。",
            }
        expected_prev = row["entry_hash"]

    return {
        "valid": True,
        "total_records": len(rows),
        "broken_index": None,
        "broken_seq_id": None,
        "reason": "OK",
        "expected_hash": expected_prev,
        "actual_hash": expected_prev,
        "message": f"全链 {len(rows)} 条审计区块 SHA-256 连续验签通过，未发现任何篡改痕迹。",
    }


def verify_audit_chain(db: GatePlaneDB, workspace_id: str) -> dict[str, Any]:
    """校验指定工作空间数据库中的真实审计账本哈希链"""
    rows = db.fetch_all(
        "SELECT * FROM audit_ledger WHERE workspace_id = ? ORDER BY seq_id ASC",
        (workspace_id,),
    )
    return _verify_rows(rows)


def simulate_tamper_check(db: GatePlaneDB, workspace_id: str) -> dict[str, Any]:
    """
    无副作用篡改演练：仅在内存副本中将中间某个区块的裁决字段偷偷改写为 ALLOW，
    再跑验签函数以直观证明哈希链能精确定位被篡改区块，绝不修改真实 SQLite 数据库。
    """
    rows = db.fetch_all(
        "SELECT * FROM audit_ledger WHERE workspace_id = ? ORDER BY seq_id ASC",
        (workspace_id,),
    )
    if not rows:
        return {
            "valid": True,
            "total_records": 0,
            "tampered_field": None,
            "message": "当前账本暂无记录，请先在演练台触发操作后再模拟篡改。",
        }
    cloned = copy.deepcopy(rows)
    target_idx = len(cloned) // 2
    target = cloned[target_idx]
    original_summary = target["summary"]
    original_verdict = target["verdict"]
    target["verdict"] = "ALLOW" if original_verdict != "ALLOW" else "DENY"
    target["summary"] = f"{original_summary} [内存演练篡改]"

    result = _verify_rows(cloned)
    result["simulated"] = True
    result["tampered_seq_id"] = target["seq_id"]
    result["original_verdict"] = original_verdict
    result["tampered_verdict"] = target["verdict"]
    result["database_untouched"] = True
    return result
