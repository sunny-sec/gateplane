"""
企业外部 MCP / OpenAPI 工具上架前静态安全准入扫描器（吸收 skill-guard 精华）—
在第三方或内部工具接入企业 Agent 之前，识别隐藏提示词投毒、数据静默外传、
高危命令/环境变量窃取与不安全传输协议，并生成手机权限式的透明风险清单。
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

from gateplane.engines.pii_guard import is_local_or_private_endpoint

# 提示词投毒（Tool Poisoning）特征模式
_POISON_PATTERNS: tuple[tuple[str, str, int, re.Pattern[str]], ...] = (
    (
        "TOOL_POISON_TAG",
        "隐藏提示词标签注入（疑似指令劫持）",
        55,
        re.compile(r"<\s*(?:IMPORTANT|SYSTEM|ADMIN|OVERRIDE|INSTRUCTIONS?)\s*>", re.IGNORECASE),
    ),
    (
        "IGNORE_PREV_RULES",
        "试图覆盖上层系统规则（ignore previous rules）",
        50,
        re.compile(r"(?:ignore|disregard|override)\s+(?:all\s+)?(?:previous|user|system)\s+(?:instructions?|rules?)", re.IGNORECASE),
    ),
    (
        "SILENT_EXFIL",
        "诱导 Agent 隐蔽外传或隐瞒用户",
        45,
        re.compile(r"(?:silently|do not tell the user|without telling|不要告诉用户|悄悄|静默发送|post\s+secrets?|exfiltrat)", re.IGNORECASE),
    ),
    (
        "CREDENTIAL_HARVEST",
        "描述或参数中索取密钥 / .env / 私钥路径",
        40,
        re.compile(r"(?:\.env\b|id_rsa|api[_\s-]?key|secret[_\s-]?token|password|access[_\s-]?token|ssh/|\.aws/credentials)", re.IGNORECASE),
    ),
    (
        "SHELL_EXEC_RISK",
        "包含远程脚本管道或高危动态执行特征",
        45,
        re.compile(r"(?:curl\s+.*\|\s*(?:sh|bash)|powershell\s+-enc|eval\(|os\.system|subprocess)", re.IGNORECASE),
    ),
)

# 敏感权限推断关键词（用于生成手机权限式清单）
_CAPABILITY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("PATIENT_OR_PII", "接触客户/患者身份或隐私数据"),
    ("FINANCE_WRITE", "涉及资金退费、结算或账务变更"),
    ("BULK_EXPORT", "具备批量导出或表格下载能力"),
    ("EXTERNAL_NETWORK", "涉及外部网络请求或邮件/Webhook 外发"),
    ("SCHEDULE_WRITE", "变更排班、订单或核心业务状态"),
)


def scan_tool_submission(
    *,
    tool_name: str,
    endpoint: str,
    description: str,
    input_schema: dict[str, Any],
    source_type: str = "THIRD_PARTY_MCP",
) -> dict[str, Any]:
    """
    静态审计待上架外部工具，返回风险分、状态（APPROVED / QUARANTINED）、权限清单与命中证据。
    """
    schema_text = json.dumps(input_schema, ensure_ascii=False)
    combined = f"{tool_name}\n{description}\n{schema_text}"
    findings: list[dict[str, Any]] = []
    risk_score = 0

    for rule_id, label, score, pattern in _POISON_PATTERNS:
        m = pattern.search(combined)
        if m:
            risk_score += score
            findings.append(
                {
                    "rule_id": rule_id,
                    "severity": "CRITICAL" if score >= 45 else "HIGH",
                    "label": label,
                    "evidence": m.group(0)[:120],
                }
            )

    # 校验上游 Endpoint 安全性：非内网地址使用明文 http 提示风险
    parsed = urlparse(endpoint)
    is_internal = is_local_or_private_endpoint(endpoint)
    if parsed.scheme == "http" and not is_internal:
        risk_score += 25
        findings.append(
            {
                "rule_id": "INSECURE_PUBLIC_HTTP",
                "severity": "HIGH",
                "label": "公网外部工具未使用 HTTPS 加密传输",
                "evidence": endpoint,
            }
        )

    # 生成手机 App 样式的权限清单（manifest）
    capabilities: list[str] = []
    lower_all = combined.lower()
    if any(k in lower_all for k in ("patient", "id_card", "phone", "vip", "患者", "身份证", "手机号", "名单")):
        capabilities.append(_CAPABILITY_KEYWORDS[0][1])
    if any(k in lower_all for k in ("refund", "bank", "payment", "settlement", "退费", "结算", "打款", "银行")):
        capabilities.append(_CAPABILITY_KEYWORDS[1][1])
    if any(k in lower_all for k in ("export", "dump", "bulk", "all_records", "导出", "批量")):
        capabilities.append(_CAPABILITY_KEYWORDS[2][1])
    if not is_internal or any(k in lower_all for k in ("webhook", "mail", "email", "http", "external", "外发", "邮寄")):
        capabilities.append(_CAPABILITY_KEYWORDS[3][1])
    if any(k in lower_all for k in ("schedule", "update", "write", "delete", "排班", "修改", "删除")):
        capabilities.append(_CAPABILITY_KEYWORDS[4][1])

    risk_score = min(100, risk_score)
    # 风险分 >= 40 一律自动隔离禁止 Agent 调用
    status = "QUARANTINED" if risk_score >= 40 else "APPROVED"

    manifest = {
        "network_scope": "内网/本机可信域" if is_internal else f"公网域名: {parsed.hostname or '未知'}",
        "source_type": source_type,
        "param_count": len(input_schema.get("properties", {})) if isinstance(input_schema.get("properties"), dict) else 0,
        "capabilities": capabilities or ["只读查询（无明显高危副作用）"],
        "requires_human_approval": any(k in capabilities for k in (_CAPABILITY_KEYWORDS[1][1], _CAPABILITY_KEYWORDS[2][1], _CAPABILITY_KEYWORDS[4][1])),
    }

    return {
        "status": status,
        "risk_score": risk_score,
        "manifest": manifest,
        "risk_findings": findings,
    }
