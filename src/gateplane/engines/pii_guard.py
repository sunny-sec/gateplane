"""
确定性 PII 与敏感凭据扫描脱敏引擎（纯 Python 标准库）—
沿袭 GB 11643-1999 18位身份证模11校验和、Luhn 银行卡校验和、已脱敏令牌免疫机制，
并提供 PrivacyEgressGuard（CVE-2024-4032 思路加固）硬阻断敏感数据流向公网语义裁判。
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable
from urllib.parse import urlparse

from gateplane.db import short_secret_hash

# GB 11643-1999 公民身份号码加权因子与模 11 校验位映射表
_CN_ID_WEIGHTS: tuple[int, ...] = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_CN_ID_MOD11_MAP: str = "10X98765432"

# 中国大陆常见 PII 正则（负向环视免疫长订单号与已脱敏星号串）
_CN_ID_RE = re.compile(r"(?<![0-9A-Za-z*])\d{17}[0-9Xx](?![0-9A-Za-z*])")
_CN_MOBILE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_CN_BANK_CARD_RE = re.compile(r"(?<![0-9A-Za-z*])\d{16,19}(?![0-9A-Za-z*])")

# 全球 PII 与常见密钥正则
_GLOBAL_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9_+-]|\.[A-Za-z0-9])"
)
_GLOBAL_SSN_RE = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_API_SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9_-])"
    r"(?:sk-(?:proj-|ant-[A-Za-z0-9-]+-)?[A-Za-z0-9_-]{16,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}"
    r"|app-[A-Za-z0-9_-]{16,}"
    r"|ragflow-[A-Za-z0-9_-]{16,})"
    r"(?![A-Za-z0-9_-])"
)
_PRIVATE_KEY_RE = re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")


@dataclass(frozen=True, slots=True)
class PiiFinding:
    """单条敏感信息命中记录（仅留存脱敏值与单向 SHA-256 指纹）"""

    rule_id: str
    label: str
    masked_value: str
    secret_hash: str
    start: int
    end: int


@dataclass(slots=True)
class PiiScanResult:
    """文本扫描结果汇总"""

    findings: list[PiiFinding] = field(default_factory=list)
    redacted_text: str = ""
    secret_hashes: list[str] = field(default_factory=list)
    has_pii: bool = False


@dataclass(frozen=True, slots=True)
class _Rule:
    """内部编译后的扫描规则"""

    rule_id: str
    label: str
    priority: int
    pattern: re.Pattern[str]
    validator: Callable[[str], bool] | None = None


def validate_cn_id_checksum(id_num: str) -> bool:
    """校验 18 位中国居民身份证的出生日期合法性与 GB 11643-1999 模 11 校验位"""
    if not isinstance(id_num, str) or len(id_num) != 18 or not id_num[:17].isdigit():
        return False
    try:
        year = int(id_num[6:10])
        month = int(id_num[10:12])
        day = int(id_num[12:14])
        if year < 1900 or year > 2099:
            return False
        date(year, month, day)
    except ValueError:
        return False
    total = sum(int(id_num[i]) * _CN_ID_WEIGHTS[i] for i in range(17))
    return _CN_ID_MOD11_MAP[total % 11] == id_num[17].upper()


def compute_cn_id_checksum(prefix17: str) -> str:
    """根据前 17 位生成合法 GB 11643-1999 18 位身份证号（便于编写合规测试夹具）"""
    if len(prefix17) != 17 or not prefix17.isdigit():
        raise ValueError("prefix17 必须是 17 位数字")
    total = sum(int(prefix17[i]) * _CN_ID_WEIGHTS[i] for i in range(17))
    return prefix17 + _CN_ID_MOD11_MAP[total % 11]


def validate_luhn(digits: str) -> bool:
    """校验银行卡/信用卡是否通过 Luhn 模 10 算法校验"""
    clean = re.sub(r"[\s-]", "", digits)
    if not clean.isdigit() or len(clean) < 13 or len(clean) > 19:
        return False
    total = 0
    for idx, ch in enumerate(reversed(clean)):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _mask_value(rule_id: str, raw: str) -> str:
    """根据规则类型为敏感信息生成保留可读尾号的掩码文本"""
    if rule_id == "cn_id":
        return f"{raw[:6]}********{raw[-4:]}"
    if rule_id == "cn_mobile":
        return f"{raw[:3]}****{raw[-4:]}"
    if rule_id == "cn_bank_card":
        return f"{raw[:4]}********{raw[-4:]}"
    if rule_id == "email":
        local, _, domain = raw.partition("@")
        head = local[:2] if len(local) > 2 else local[:1]
        return f"{head}***@{domain}"
    if rule_id == "ssn":
        return f"***-**-{raw[-4:]}"
    if rule_id == "canary":
        return "[REDACTED_CANARY]"
    return f"[REDACTED:{rule_id}]"


_RULES: tuple[_Rule, ...] = (
    _Rule("private_key", "私钥文件头", 100, _PRIVATE_KEY_RE),
    _Rule("api_secret", "API 密钥", 95, _API_SECRET_RE),
    _Rule("cn_id", "中国居民身份证", 90, _CN_ID_RE, validate_cn_id_checksum),
    _Rule("cn_bank_card", "银行卡号(Luhn)", 85, _CN_BANK_CARD_RE, validate_luhn),
    _Rule("ssn", "美国 SSN", 82, _GLOBAL_SSN_RE),
    _Rule("cn_mobile", "中国大陆手机号", 80, _CN_MOBILE_RE),
    _Rule("email", "电子邮箱", 70, _GLOBAL_EMAIL_RE),
)


def scan_and_redact(
    text: str,
    *,
    mask_mode: str = "strict",
    canary_tokens: Iterable[str] = (),
) -> PiiScanResult:
    """
    扫描文本中的 PII、密钥与金丝雀标识。
    mask_mode == 'strict' 时全量掩码；'partial' 仅掩码身份证/银行卡/密钥/金丝雀（保留办公邮箱便于内部流转）；'none' 仅检测不掩码。
    """
    if not text:
        return PiiScanResult(redacted_text="")

    candidates: list[tuple[int, int, int, str, str, str]] = []
    # 优先匹配自定义金丝雀令牌
    for token in canary_tokens:
        tok = token.strip()
        if not tok:
            continue
        start = 0
        while True:
            pos = text.find(tok, start)
            if pos == -1:
                break
            candidates.append((120, pos, pos + len(tok), "canary", "RBAC 金丝雀标识", tok))
            start = pos + len(tok)

    for rule in _RULES:
        for m in rule.pattern.finditer(text):
            raw = m.group(0)
            if rule.validator and not rule.validator(raw):
                continue
            candidates.append((rule.priority, m.start(), m.end(), rule.rule_id, rule.label, raw))

    # 按优先级降序、起始位置升序执行区间去重，避免身份证子串被误重复报为手机号
    candidates.sort(key=lambda item: (-item[0], item[1], -(item[2] - item[1])))
    selected: list[tuple[int, int, str, str, str]] = []
    for _prio, start, end, rule_id, label, raw in candidates:
        if any(not (end <= s or start >= e) for s, e, *_ in selected):
            continue
        selected.append((start, end, rule_id, label, raw))

    selected.sort(key=lambda item: item[0])
    findings: list[PiiFinding] = []
    hashes: list[str] = []
    parts: list[str] = []
    cursor = 0

    for start, end, rule_id, label, raw in selected:
        masked = _mask_value(rule_id, raw)
        h = short_secret_hash(raw)
        findings.append(
            PiiFinding(
                rule_id=rule_id,
                label=label,
                masked_value=masked,
                secret_hash=h,
                start=start,
                end=end,
            )
        )
        if h not in hashes:
            hashes.append(h)

        # 按角色脱敏模式决定是否将命中值替换为掩码
        should_mask = mask_mode == "strict" or (
            mask_mode == "partial" and rule_id in ("cn_id", "cn_bank_card", "api_secret", "private_key", "canary")
        )
        parts.append(text[cursor:start])
        parts.append(masked if should_mask else raw)
        cursor = end

    parts.append(text[cursor:])
    return PiiScanResult(
        findings=findings,
        redacted_text="".join(parts),
        secret_hashes=hashes,
        has_pii=bool(findings),
    )


def redact_structure(
    value: Any,
    *,
    mask_mode: str = "strict",
    canary_tokens: Iterable[str] = (),
) -> tuple[Any, list[PiiFinding], list[str]]:
    """递归扫描并脱敏 JSON 对象（字典/列表/字符串），返回脱敏副本、命中明细及去重指纹"""
    all_findings: list[PiiFinding] = []
    all_hashes: list[str] = []

    def _walk(node: Any) -> Any:
        if isinstance(node, str):
            res = scan_and_redact(node, mask_mode=mask_mode, canary_tokens=canary_tokens)
            all_findings.extend(res.findings)
            for h in res.secret_hashes:
                if h not in all_hashes:
                    all_hashes.append(h)
            return res.redacted_text
        if isinstance(node, list):
            return [_walk(item) for item in node]
        if isinstance(node, dict):
            return {str(k): _walk(v) for k, v in node.items()}
        return node

    return _walk(value), all_findings, all_hashes


# 严格限定允许内网直连的 RFC1918 私网段，排除 203.0.113.0/24 等文档保留 IP 被 Python 3.12 误标为 is_private
_STRICT_PRIVATE_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)


def is_local_or_private_endpoint(url: str, trusted_hosts: Iterable[str] = ()) -> bool:
    """
    判定目标 LLM/工具端点是否仅限本机或严格 RFC1918 私网（拒绝 172.32.0.1 与 203.0.113.x 等公网/保留地址）。
    """
    if not url:
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    trusted_set = {h.strip().lower() for h in trusted_hosts if h.strip()}
    if host in ("localhost", "127.0.0.1", "::1") or host in trusted_set:
        return True
    try:
        ip = ipaddress.ip_address(host)
        return any(ip in net for net in _STRICT_PRIVATE_NETS)
    except ValueError:
        return False


class PrivacyEgressGuard:
    """二阶隐私防外发守卫：当载荷存在 PII 或敏感标记时，硬阻断发往公网云端裁判"""

    @staticmethod
    def allow_judge_call(
        judge_url: str,
        *,
        has_sensitive_data: bool,
        trusted_hosts: Iterable[str] = (),
        allow_cloud_override: bool = False,
    ) -> tuple[bool, str]:
        """返回 (是否放行, 原因说明)"""
        if not has_sensitive_data or allow_cloud_override:
            return True, "无敏感外发风险或已显式授权"
        if is_local_or_private_endpoint(judge_url, trusted_hosts):
            return True, "目标裁判属于本机/内网可信端点"
        return (
            False,
            f"PrivacyEgressGuard 阻断：载荷命中 PII/敏感标记，严禁外发至公网裁判端点 ({judge_url})",
        )
