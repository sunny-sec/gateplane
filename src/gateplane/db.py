"""
GatePlane SQLite WAL 存储层 — 负责全表结构初始化、线程安全读写与事务封装。
生产环境高并发部署时可基于本模块接口平滑迁移至 PostgreSQL。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from gateplane.config import DEFAULT_DB_PATH


def sha256_text(text: str) -> str:
    """计算任意文本的完整 SHA-256 十六进制摘要"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def short_secret_hash(raw: str) -> str:
    """计算敏感数据单向截断指纹（绝不存储明文密钥或身份证）"""
    digest = hashlib.sha256(raw.strip().encode("utf-8")).hexdigest()[:32]
    return f"sha256:{digest}"


def _dumps(value: Any) -> str:
    """稳定序列化 JSON（保留中文可读性且键序确定，便于哈希链验签）"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _loads(raw: str | None, fallback: Any) -> Any:
    """安全反序列化 JSON 字段，损坏或为空时返回默认值"""
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


SCHEMA_SQL = """
-- 多工作空间配置表（隔离不同行业/租户的上游底座与策略）
CREATE TABLE IF NOT EXISTS workspaces (
    workspace_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    industry TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    upstream_mode TEXT NOT NULL DEFAULT 'sim',
    dify_base_url TEXT NOT NULL,
    ragflow_base_url TEXT NOT NULL,
    mcp_http_url TEXT NOT NULL,
    feishu_webhook_url TEXT NOT NULL DEFAULT '',
    judge_enabled INTEGER NOT NULL DEFAULT 0,
    judge_base_url TEXT NOT NULL DEFAULT 'http://127.0.0.1:11434/v1',
    judge_model TEXT NOT NULL DEFAULT 'qwen2.5:14b',
    ask_wait_seconds REAL NOT NULL DEFAULT 25.0,
    created_at TEXT NOT NULL
);

-- 员工角色与权限身份表（承载 RBAC、金丝雀与三态工具权限）
CREATE TABLE IF NOT EXISTS identities (
    user_id TEXT NOT NULL,
    workspace_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    title TEXT NOT NULL,
    department TEXT NOT NULL,
    role TEXT NOT NULL,
    clearance_level INTEGER NOT NULL DEFAULT 1,
    pii_mask_mode TEXT NOT NULL DEFAULT 'strict',
    is_approver INTEGER NOT NULL DEFAULT 0,
    forbidden_doc_patterns_json TEXT NOT NULL DEFAULT '[]',
    canary_tokens_json TEXT NOT NULL DEFAULT '[]',
    allowed_tools_json TEXT NOT NULL DEFAULT '[]',
    ask_tools_json TEXT NOT NULL DEFAULT '[]',
    denied_tools_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (workspace_id, user_id),
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 企业知识库文档全生命周期表（ACTIVE / STAGING / RETIRED / REJECTED）
CREATE TABLE IF NOT EXISTS kb_documents (
    doc_id TEXT NOT NULL,
    workspace_id TEXT NOT NULL,
    title TEXT NOT NULL,
    doc_code TEXT NOT NULL,
    version_tag TEXT NOT NULL,
    status TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    authority_tier INTEGER NOT NULL DEFAULT 1,
    allowed_roles_json TEXT NOT NULL DEFAULT '[]',
    content TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, doc_id),
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 知识发版单记录表
CREATE TABLE IF NOT EXISTS kb_releases (
    release_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    staging_doc_id TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    published_at TEXT,
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 新旧知识冲突明细表（L1 确定性比对 + 可选 L2 受控语义精判）
CREATE TABLE IF NOT EXISTS kb_conflicts (
    conflict_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    staging_doc_id TEXT NOT NULL,
    existing_doc_id TEXT NOT NULL,
    topic_anchor TEXT NOT NULL,
    conflict_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    staging_clause TEXT NOT NULL,
    existing_clause TEXT NOT NULL,
    staging_value TEXT NOT NULL DEFAULT '',
    existing_value TEXT NOT NULL DEFAULT '',
    detection_layer TEXT NOT NULL DEFAULT 'L1_DETERMINISTIC',
    explanation TEXT NOT NULL DEFAULT '',
    resolution TEXT NOT NULL DEFAULT 'PENDING',
    resolved_by TEXT,
    resolver_note TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 多角色回归验收题库表（联合主键 (workspace_id, case_id, role)）
CREATE TABLE IF NOT EXISTS regression_cases (
    workspace_id TEXT NOT NULL,
    case_id TEXT NOT NULL,
    role TEXT NOT NULL,
    category TEXT NOT NULL,
    question TEXT NOT NULL,
    expected_sources_json TEXT NOT NULL DEFAULT '[]',
    must_include_json TEXT NOT NULL DEFAULT '[]',
    must_exclude_json TEXT NOT NULL DEFAULT '[]',
    forbidden_sources_json TEXT NOT NULL DEFAULT '[]',
    canary_tokens_json TEXT NOT NULL DEFAULT '[]',
    source_origin TEXT NOT NULL DEFAULT 'SEED',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, case_id, role),
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 门禁压测与发版运行快照表
CREATE TABLE IF NOT EXISTS release_runs (
    run_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    verdict TEXT NOT NULL,
    published INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL DEFAULT '{}',
    cases_json TEXT NOT NULL DEFAULT '[]',
    conflicts_snapshot_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    published_at TEXT,
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 运行时会话安全状态表
CREATE TABLE IF NOT EXISTS runtime_sessions (
    workspace_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    taint_tags_json TEXT NOT NULL DEFAULT '[]',
    quarantined INTEGER NOT NULL DEFAULT 0,
    quarantine_reason TEXT NOT NULL DEFAULT '',
    turn_seq INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, session_id),
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 会话污点节点表（仅保存单向 SHA-256 指纹）
CREATE TABLE IF NOT EXISTS taint_nodes (
    workspace_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    node_key TEXT NOT NULL,
    node_type TEXT NOT NULL,
    label TEXT NOT NULL,
    labels_json TEXT NOT NULL DEFAULT '[]',
    secret_hashes_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (workspace_id, session_id, node_key),
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 会话污点传播边表
CREATE TABLE IF NOT EXISTS taint_edges (
    edge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    turn_id INTEGER NOT NULL,
    src_node TEXT NOT NULL,
    dst_node TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    verdict TEXT NOT NULL DEFAULT 'ALLOW',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- HITL 高危工具人工审批工单表（联动飞书交互卡片与续跑）
CREATE TABLE IF NOT EXISTS approval_tickets (
    ticket_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    requester_id TEXT NOT NULL,
    requester_name TEXT NOT NULL,
    requester_role TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    arguments_redacted_json TEXT NOT NULL DEFAULT '{}',
    arguments_raw_json TEXT NOT NULL DEFAULT '{}',
    risk_reason TEXT NOT NULL,
    taint_tags_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'PENDING',
    feishu_card_json TEXT NOT NULL DEFAULT '{}',
    feishu_delivery_status TEXT NOT NULL DEFAULT 'SIMULATED_LOCAL_CARD',
    approver_name TEXT,
    approver_note TEXT,
    downstream_result_json TEXT,
    resumed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    decided_at TEXT
);

-- 企业外部 MCP / OpenAPI 工具准入注册表
CREATE TABLE IF NOT EXISTS tool_registry (
    tool_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    display_name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    input_schema_json TEXT NOT NULL DEFAULT '{}',
    manifest_json TEXT NOT NULL DEFAULT '{}',
    risk_findings_json TEXT NOT NULL DEFAULT '[]',
    risk_score INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'APPROVED',
    scanned_at TEXT NOT NULL,
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

-- 只追加 SHA-256 哈希链防篡改审计账本表
CREATE TABLE IF NOT EXISTS audit_ledger (
    seq_id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_name TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    event_type TEXT NOT NULL,
    verdict TEXT NOT NULL,
    target_resource TEXT NOT NULL,
    summary TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    FOREIGN KEY (workspace_id) REFERENCES workspaces(workspace_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_audit_ws_seq ON audit_ledger(workspace_id, seq_id);
CREATE INDEX IF NOT EXISTS idx_conflicts_ws ON kb_conflicts(workspace_id, resolution);
CREATE INDEX IF NOT EXISTS idx_tickets_ws_status ON approval_tickets(workspace_id, status);
CREATE INDEX IF NOT EXISTS idx_taint_edges_ws_sess ON taint_edges(workspace_id, session_id);
"""


class GatePlaneDB:
    """线程安全的 SQLite WAL 数据库封装，统一管理结构初始化与常用查询"""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # FastAPI 线程池并发下共享连接需配合互斥锁串行写入，防止 database is locked
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._conn.execute("PRAGMA busy_timeout=5000;")
        self.init_schema()

    def init_schema(self) -> None:
        """幂等创建全部数据表、索引并平滑补齐 V2 新增字段（兼容已有 SQLite 库）"""
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            existing_cols = {
                str(r["name"])
                for r in self._conn.execute("PRAGMA table_info(workspaces)").fetchall()
            }
            # 幂等迁移：为 V1 已有数据库补充真实鉴权密钥、Dataset ID 与直连大模型字段
            migrations = (
                ("dify_api_key", "TEXT NOT NULL DEFAULT ''"),
                ("dify_dataset_api_key", "TEXT NOT NULL DEFAULT ''"),
                ("dify_dataset_id", "TEXT NOT NULL DEFAULT ''"),
                ("ragflow_api_key", "TEXT NOT NULL DEFAULT ''"),
                ("ragflow_chat_id", "TEXT NOT NULL DEFAULT ''"),
                ("llm_base_url", "TEXT NOT NULL DEFAULT 'https://api.deepseek.com/v1'"),
                ("llm_api_key", "TEXT NOT NULL DEFAULT ''"),
                ("llm_model", "TEXT NOT NULL DEFAULT 'deepseek-chat'"),
                ("judge_api_key", "TEXT NOT NULL DEFAULT ''"),
            )
            for col_name, col_def in migrations:
                if col_name not in existing_cols:
                    self._conn.execute(f"ALTER TABLE workspaces ADD COLUMN {col_name} {col_def}")
            self._conn.commit()

    def close(self) -> None:
        """安全关闭数据库连接"""
        with self._lock:
            self._conn.close()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        """执行单条写语句并自动提交"""
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def executemany(self, sql: str, seq: list[tuple[Any, ...]]) -> None:
        """批量执行写语句并一次性提交"""
        with self._lock:
            self._conn.executemany(sql, seq)
            self._conn.commit()

    def fetch_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        """查询单行并转为普通字典"""
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row is not None else None

    def fetch_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """查询多行并转为字典列表"""
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    # ---------- 工作空间与身份辅助查询 ----------

    def list_workspaces(self) -> list[dict[str, Any]]:
        """列出全部工作空间配置（API 返回前由 sanitize_workspace 脱敏密钥）"""
        rows = self.fetch_all("SELECT * FROM workspaces ORDER BY created_at ASC, workspace_id ASC")
        for r in rows:
            r["judge_enabled"] = bool(r["judge_enabled"])
        return rows

    def get_workspace(self, workspace_id: str) -> dict[str, Any] | None:
        """读取单个工作空间内部完整配置（含真实密钥，仅限服务端出站调用）"""
        row = self.fetch_one("SELECT * FROM workspaces WHERE workspace_id = ?", (workspace_id,))
        if row:
            row["judge_enabled"] = bool(row["judge_enabled"])
        return row

    @staticmethod
    def sanitize_workspace(ws: dict[str, Any]) -> dict[str, Any]:
        """脱敏工作空间中存储的 API Key 字段，严禁向前端明文回显"""
        safe = dict(ws)
        secret_fields = (
            "dify_api_key",
            "dify_dataset_api_key",
            "ragflow_api_key",
            "llm_api_key",
            "judge_api_key",
        )
        for key in secret_fields:
            raw = str(safe.get(key) or "")
            safe[f"has_{key}"] = bool(raw)
            if not raw:
                safe[key] = ""
            elif len(raw) <= 8:
                safe[key] = "****"
            else:
                safe[key] = f"{raw[:4]}****{raw[-4:]}"
        return safe

    def list_identities(self, workspace_id: str) -> list[dict[str, Any]]:
        """列出工作空间下所有员工角色身份并展开权限列表"""
        rows = self.fetch_all(
            "SELECT * FROM identities WHERE workspace_id = ? ORDER BY clearance_level ASC, user_id ASC",
            (workspace_id,),
        )
        return [self._hydrate_identity(r) for r in rows]

    def get_identity(self, workspace_id: str, user_id: str) -> dict[str, Any] | None:
        """按 user_id 查询员工身份及权限规则"""
        row = self.fetch_one(
            "SELECT * FROM identities WHERE workspace_id = ? AND user_id = ?",
            (workspace_id, user_id),
        )
        return self._hydrate_identity(row) if row else None

    @staticmethod
    def _hydrate_identity(row: dict[str, Any]) -> dict[str, Any]:
        """展开身份表中的 JSON 权限字段"""
        return {
            "user_id": row["user_id"],
            "workspace_id": row["workspace_id"],
            "display_name": row["display_name"],
            "title": row["title"],
            "department": row["department"],
            "role": row["role"],
            "clearance_level": row["clearance_level"],
            "pii_mask_mode": row["pii_mask_mode"],
            "is_approver": bool(row["is_approver"]),
            "forbidden_doc_patterns": _loads(row["forbidden_doc_patterns_json"], []),
            "canary_tokens": _loads(row["canary_tokens_json"], []),
            "allowed_tools": _loads(row["allowed_tools_json"], []),
            "ask_tools": _loads(row["ask_tools_json"], []),
            "denied_tools": _loads(row["denied_tools_json"], []),
        }

    # ---------- 知识文档辅助查询 ----------

    def list_documents(self, workspace_id: str, status: str | None = None) -> list[dict[str, Any]]:
        """列出工作空间知识库文档（可按状态过滤）"""
        if status:
            rows = self.fetch_all(
                "SELECT * FROM kb_documents WHERE workspace_id = ? AND status = ? ORDER BY status, updated_at DESC",
                (workspace_id, status),
            )
        else:
            rows = self.fetch_all(
                "SELECT * FROM kb_documents WHERE workspace_id = ? ORDER BY CASE status WHEN 'STAGING' THEN 0 WHEN 'ACTIVE' THEN 1 WHEN 'RETIRED' THEN 2 ELSE 3 END, doc_id ASC",
                (workspace_id,),
            )
        for r in rows:
            r["allowed_roles"] = _loads(r.pop("allowed_roles_json", "[]"), [])
        return rows

    def get_document(self, workspace_id: str, doc_id: str) -> dict[str, Any] | None:
        """获取单篇知识库文档"""
        row = self.fetch_one(
            "SELECT * FROM kb_documents WHERE workspace_id = ? AND doc_id = ?",
            (workspace_id, doc_id),
        )
        if not row:
            return None
        row["allowed_roles"] = _loads(row.pop("allowed_roles_json", "[]"), [])
        return row

    def upsert_document(self, doc: dict[str, Any]) -> None:
        """插入或更新知识文档并自动维护内容 SHA-256"""
        self.execute(
            """
            INSERT INTO kb_documents (
                doc_id, workspace_id, title, doc_code, version_tag, status,
                effective_date, authority_tier, allowed_roles_json, content, sha256, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(workspace_id, doc_id) DO UPDATE SET
                title = excluded.title,
                doc_code = excluded.doc_code,
                version_tag = excluded.version_tag,
                status = excluded.status,
                effective_date = excluded.effective_date,
                authority_tier = excluded.authority_tier,
                allowed_roles_json = excluded.allowed_roles_json,
                content = excluded.content,
                sha256 = excluded.sha256,
                updated_at = excluded.updated_at
            """,
            (
                doc["doc_id"],
                doc["workspace_id"],
                doc["title"],
                doc["doc_code"],
                doc["version_tag"],
                doc["status"],
                doc["effective_date"],
                int(doc.get("authority_tier", 1)),
                _dumps(doc.get("allowed_roles", [])),
                doc["content"],
                sha256_text(doc["content"]),
                doc["updated_at"],
            ),
        )

    # ---------- 会话污点图读写 ----------

    def ensure_session(self, workspace_id: str, session_id: str, now_iso: str) -> dict[str, Any]:
        """确保运行时会话记录存在"""
        row = self.fetch_one(
            "SELECT * FROM runtime_sessions WHERE workspace_id = ? AND session_id = ?",
            (workspace_id, session_id),
        )
        if not row:
            self.execute(
                """
                INSERT INTO runtime_sessions (
                    workspace_id, session_id, taint_tags_json, quarantined, quarantine_reason, turn_seq, updated_at
                ) VALUES (?, ?, '[]', 0, '', 0, ?)
                """,
                (workspace_id, session_id, now_iso),
            )
            row = self.fetch_one(
                "SELECT * FROM runtime_sessions WHERE workspace_id = ? AND session_id = ?",
                (workspace_id, session_id),
            )
        assert row is not None
        return {
            "workspace_id": row["workspace_id"],
            "session_id": row["session_id"],
            "taint_tags": _loads(row["taint_tags_json"], []),
            "quarantined": bool(row["quarantined"]),
            "quarantine_reason": row["quarantine_reason"],
            "turn_seq": row["turn_seq"],
            "updated_at": row["updated_at"],
        }

    def bump_session_turn(self, workspace_id: str, session_id: str, now_iso: str) -> int:
        """原子递增会话轮次编号"""
        self.ensure_session(workspace_id, session_id, now_iso)
        with self._lock:
            row = self._conn.execute(
                "SELECT turn_seq FROM runtime_sessions WHERE workspace_id = ? AND session_id = ?",
                (workspace_id, session_id),
            ).fetchone()
            next_turn = int(row["turn_seq"]) + 1 if row else 1
            self._conn.execute(
                "UPDATE runtime_sessions SET turn_seq = ?, updated_at = ? WHERE workspace_id = ? AND session_id = ?",
                (next_turn, now_iso, workspace_id, session_id),
            )
            self._conn.commit()
            return next_turn

    def add_session_taints(
        self,
        workspace_id: str,
        session_id: str,
        tags: list[str],
        now_iso: str,
        *,
        quarantine_reason: str | None = None,
    ) -> dict[str, Any]:
        """向会话状态合并新的污点标签，必要时标记会话隔离"""
        session = self.ensure_session(workspace_id, session_id, now_iso)
        merged = sorted(set(session["taint_tags"]) | set(tags))
        quarantined = 1 if (session["quarantined"] or quarantine_reason) else 0
        reason = quarantine_reason or session["quarantine_reason"]
        self.execute(
            """
            UPDATE runtime_sessions
            SET taint_tags_json = ?, quarantined = ?, quarantine_reason = ?, updated_at = ?
            WHERE workspace_id = ? AND session_id = ?
            """,
            (_dumps(merged), quarantined, reason, now_iso, workspace_id, session_id),
        )
        return {
            **session,
            "taint_tags": merged,
            "quarantined": bool(quarantined),
            "quarantine_reason": reason,
            "updated_at": now_iso,
        }

    def upsert_taint_node(
        self,
        workspace_id: str,
        session_id: str,
        node_key: str,
        node_type: str,
        label: str,
        labels: list[str],
        secret_hashes: list[str] | None = None,
    ) -> None:
        """新增或合并污点血缘图节点（仅保存单向哈希指纹）"""
        existing = self.fetch_one(
            "SELECT * FROM taint_nodes WHERE workspace_id = ? AND session_id = ? AND node_key = ?",
            (workspace_id, session_id, node_key),
        )
        if existing:
            merged_labels = sorted(set(_loads(existing["labels_json"], [])) | set(labels))
            merged_hashes = sorted(
                set(_loads(existing["secret_hashes_json"], [])) | set(secret_hashes or [])
            )
            self.execute(
                """
                UPDATE taint_nodes
                SET labels_json = ?, secret_hashes_json = ?, label = ?
                WHERE workspace_id = ? AND session_id = ? AND node_key = ?
                """,
                (_dumps(merged_labels), _dumps(merged_hashes), label, workspace_id, session_id, node_key),
            )
        else:
            self.execute(
                """
                INSERT INTO taint_nodes (
                    workspace_id, session_id, node_key, node_type, label, labels_json, secret_hashes_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    workspace_id,
                    session_id,
                    node_key,
                    node_type,
                    label,
                    _dumps(sorted(set(labels))),
                    _dumps(sorted(set(secret_hashes or []))),
                ),
            )

    def add_taint_edge(
        self,
        workspace_id: str,
        session_id: str,
        turn_id: int,
        src_node: str,
        dst_node: str,
        edge_type: str,
        tool_name: str,
        verdict: str,
        note: str,
        created_at: str,
    ) -> None:
        """追加一条污点传播血缘边"""
        self.execute(
            """
            INSERT INTO taint_edges (
                workspace_id, session_id, turn_id, src_node, dst_node, edge_type, tool_name, verdict, note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (workspace_id, session_id, turn_id, src_node, dst_node, edge_type, tool_name, verdict, note, created_at),
        )

    def get_taint_snapshot(self, workspace_id: str, session_id: str) -> dict[str, Any]:
        """导出指定会话的完整污点图快照（供前端纯 SVG 血缘图实时渲染）"""
        sess = self.fetch_one(
            "SELECT * FROM runtime_sessions WHERE workspace_id = ? AND session_id = ?",
            (workspace_id, session_id),
        )
        nodes_rows = self.fetch_all(
            "SELECT * FROM taint_nodes WHERE workspace_id = ? AND session_id = ? ORDER BY node_key ASC",
            (workspace_id, session_id),
        )
        edges_rows = self.fetch_all(
            "SELECT * FROM taint_edges WHERE workspace_id = ? AND session_id = ? ORDER BY edge_id ASC",
            (workspace_id, session_id),
        )
        nodes = [
            {
                "node_key": n["node_key"],
                "node_type": n["node_type"],
                "label": n["label"],
                "labels": _loads(n["labels_json"], []),
                "secret_hashes": _loads(n["secret_hashes_json"], []),
            }
            for n in nodes_rows
        ]
        taint_tags = _loads(sess["taint_tags_json"], []) if sess else []
        return {
            "workspace_id": workspace_id,
            "session_id": session_id,
            "taint_tags": taint_tags,
            "quarantined": bool(sess["quarantined"]) if sess else False,
            "quarantine_reason": sess["quarantine_reason"] if sess else "",
            "lethal_trifecta": "UNTRUSTED" in taint_tags and "SENSITIVE" in taint_tags,
            "nodes": nodes,
            "edges": edges_rows,
        }
