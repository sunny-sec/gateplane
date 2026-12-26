"""
神经符号双层通用知识冲突检测引擎（V2 无硬编码词表限制）—
L1 确定性层：
  1. 剥离列表编号与公历日期，归一化中文/千分位/货币/时间/剂量量纲数值；
  2. 双通道主题配对：预置业务主题锚点高速匹配 + 通用中文 2-gram / 英文词元主语前缀相似度匹配，
     支持任意行业、任意自定义上传的 Word / PDF / Markdown 制度文档；
  3. 精准检出数值漂移（NUMERIC_DRIFT）、极性反转（POLARITY_REVERSAL）与生效期重叠（TEMPORAL_OVERLAP）。
L2 可选语义层：先经 PrivacyEgressGuard 严格校验 RFC1918/回环地址，放行时调用 OpenAI 兼容裁判接口，
  无本地模型或连接超时时优雅降级并留存诊断信息。
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from gateplane.engines.pii_guard import (
    PrivacyEgressGuard,
    is_local_or_private_endpoint,
    scan_and_redact,
)
from gateplane.models import utc_now_iso

# 剥离列表编号与条款前缀，保护 1.5g 等小数不被破坏
_LIST_PREFIX_RE = re.compile(r"(?m)^\s*(?:[-*•#]+\s+)?\d+(?:\.(?!\d)|[、\)）])\s*")
_CLAUSE_PREFIX_RE = re.compile(r"第[一二三四五六七八九十百零〇两\d]+[条步点项]")

# 公历日期模式（防止 2026年 或 2026-12-26 被误识别为时长数量）
_CALENDAR_DATE_RE = re.compile(
    r"(?:19|20)\d{2}\s*[年\-/]\s*(?:\d{1,2}\s*[月\-/]\s*(?:\d{1,2}\s*[日号]?)?)?"
)

# 阿拉伯数字与中文数字核心正则
_ARABIC_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_CN_NUM = r"(?:[一二三四五六七八九]?十[一二三四五六七八九]?|[零〇一二两三四五六七八九]|半)"
_ANY_NUM = f"(?:{_ARABIC_NUM}|{_CN_NUM})"

# 带单位数量词抽取（扩展支持工作日/自然日/分钟/小时/元/次/元/月/年等全行业指标）
_QUANTITY_RE = re.compile(
    rf"(?P<num>{_ANY_NUM})\s*"
    r"(?P<unit>万元|千元|元/人次|元/晚|元/次|元/月|元/天|元|块|%|"
    r"(?:个)?工作日|(?:个)?自然日|(?:个)?小时|分钟|秒|天|日|周|(?:个)?月|年(?!度|份)|"
    r"mg|mcg|kg|ml|(?-i:L)(?![A-Za-z])|(?-i:g)(?![A-Za-z])|"
    r"片|粒|支|袋|人次|次|人|单|笔|条)",
    re.IGNORECASE,
)

# 规范化单位别名映射表
_UNIT_NORM: dict[str, str] = {
    "元/人次": "CNY",
    "元/晚": "CNY",
    "元/次": "CNY",
    "元/月": "CNY",
    "元/天": "CNY",
    "元": "CNY",
    "块": "CNY",
    "千元": "CNY_THOUSAND",
    "万元": "CNY_WAN",
    "工作日": "workday",
    "个工作日": "workday",
    "自然日": "day",
    "个自然日": "day",
    "天": "day",
    "日": "day",
    "周": "week",
    "月": "month",
    "个月": "month",
    "年": "year",
    "小时": "hour",
    "个小时": "hour",
    "分钟": "minute",
    "秒": "second",
    "片": "tablet",
    "粒": "capsule",
    "支": "vial",
    "袋": "sachet",
    "次": "time",
    "人次": "person_time",
    "人": "person",
    "单": "order",
    "笔": "tx",
    "条": "item",
    "mg": "mg",
    "ml": "ml",
    "l": "L",
    "kg": "kg",
    "mcg": "mcg",
    "g": "g",
    "%": "percent",
}

# 中文数字基础字典
_CN_DIGIT_MAP: dict[str, int] = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

# 高速精确业务主题锚点词表（用于预置标杆剧本加速归类，未命中时自动走通用相似度引擎）
TOPIC_ANCHORS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("普通门诊挂号费", ("普通门诊挂号费", "门诊挂号费", "普通门诊诊查费", "挂号费")),
    ("专家门诊挂号费", ("专家门诊挂号费", "专家诊查费")),
    ("阿莫西林常规剂量", ("阿莫西林", "单次用量")),
    ("特需耗材申领规则", ("特需耗材申领", "特需耗材", "耗材申领")),
    ("夜间急诊与转诊", ("夜间急诊", "夜间停诊", "夜间转诊")),
    ("一线城市住宿标准", ("一线城市住宿", "住宿标准", "差旅住宿")),
    ("常规供应商结算账期", ("结算账期", "供应商结算", "付款账期")),
    ("紧急备件采购入库", ("紧急备件采购", "紧急备件", "先行入库", "无单先行入库")),
    ("差旅餐饮补贴标准", ("餐饮补贴", "出差补助", "餐补")),
)

# 极性关键词（识别允许/放行 vs 严禁/禁止规则反转）
_FORBID_WORDS = ("严禁任何", "严禁", "禁止", "不得", "不准", "一律禁止", "取消", "不允许", "不再允许")
_ALLOW_WORDS = ("允许", "可以", "可先行", "支持先", "先领用后补", "先入库后补", "免审批")

# 主题比对前剥离的变更谓词与极性词（防止"上调为"与"下调为"稀释核心业务主语相似度）
_NOISE_PREDICATE_RE = re.compile(
    r"自通知生效日起|本集团|统一上调为|统一调整为|统一规定为|上调为|下调为|调整为|变更为|修改为|"
    r"缩短为|缩短至|延长为|延长至|更新为|标准为|目前为|仍为|须为|为|严禁任何|严禁|禁止|不得|不准|"
    r"一律禁止|不允许|不再允许|允许|可以|支持|必须|应当|须经|需经|取消|不再|任何|行为"
)

# 自动提取动态主题标题时使用的谓词分割符
_ANCHOR_SPLIT_RE = re.compile(
    r"(?:统一上调|统一调整|上调|下调|调整为|变更为|修改为|缩短为|延长至|标准为|目前为|仍为|"
    r"严禁|禁止|不得|允许|可以|应当|须经|需经|为\s*\d|为\s*[一二两三四五六七八九十])"
)


@dataclass(frozen=True)
class NormalizedQuantity:
    """归一化量纲数值"""

    raw: str
    value: Decimal
    unit: str


@dataclass(frozen=True)
class ClauseInfo:
    """切分并抽取特征后的单条制度条款"""

    text: str
    prefix_text: str
    topic_anchor: str | None
    quantities: list[NormalizedQuantity]
    polarity: str | None  # ALLOW / FORBID / None
    prefix_tokens: frozenset[str]
    full_tokens: frozenset[str]


def parse_number(raw: str) -> Decimal | None:
    """将中文数字或带千分位的阿拉伯数字解析为精确 Decimal"""
    cleaned = raw.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except Exception:
        pass
    if cleaned == "半":
        return Decimal("0.5")
    if cleaned in _CN_DIGIT_MAP:
        return Decimal(_CN_DIGIT_MAP[cleaned])
    if "十" in cleaned:
        left, _, right = cleaned.partition("十")
        tens = _CN_DIGIT_MAP.get(left, 1) if left else 1
        ones = _CN_DIGIT_MAP.get(right, 0) if right else 0
        return Decimal(tens * 10 + ones)
    return None


def extract_quantities(text: str) -> list[NormalizedQuantity]:
    """剥离列表编号与公历日期后，抽取所有带单位的归一化量纲数值"""
    sanitized = _LIST_PREFIX_RE.sub("", text)
    sanitized = _CLAUSE_PREFIX_RE.sub("", sanitized)
    sanitized = _CALENDAR_DATE_RE.sub(" ", sanitized)

    results: list[NormalizedQuantity] = []
    for m in _QUANTITY_RE.finditer(sanitized):
        num = parse_number(m.group("num"))
        if num is None:
            continue
        raw_unit = m.group("unit")
        norm_unit = _UNIT_NORM.get(raw_unit.lower(), _UNIT_NORM.get(raw_unit, raw_unit))
        if norm_unit == "CNY_WAN":
            num = num * Decimal("10000")
            norm_unit = "CNY"
        elif norm_unit == "CNY_THOUSAND":
            num = num * Decimal("1000")
            norm_unit = "CNY"
        # 使用定点格式消除 Decimal.normalize() 可能产生的科学计数法（如 8E+1）
        norm_num = Decimal(format(num.normalize(), "f"))
        results.append(NormalizedQuantity(raw=m.group(0).strip(), value=norm_num, unit=norm_unit))
    return results


def detect_polarity(text: str) -> str | None:
    """识别条款中的规范极性（严禁/禁止优先级高于允许）"""
    if any(w in text for w in _FORBID_WORDS):
        return "FORBID"
    if any(w in text for w in _ALLOW_WORDS):
        return "ALLOW"
    return None


def match_topic_anchor(text: str) -> str | None:
    """将条款匹配到预置业务主题锚点（未命中返回 None，交由通用相似度配对处理）"""
    for anchor, keywords in TOPIC_ANCHORS:
        if any(kw in text for kw in keywords):
            return anchor
    return None


def _extract_topic_tokens(text: str) -> frozenset[str]:
    """剥离编号/日期/数值/谓词/标点，抽取中文 2-gram 与英文/数字标识词元"""
    cleaned = _LIST_PREFIX_RE.sub("", text)
    cleaned = _CLAUSE_PREFIX_RE.sub("", cleaned)
    cleaned = _CALENDAR_DATE_RE.sub("", cleaned)
    cleaned = _QUANTITY_RE.sub("", cleaned)
    cleaned = _NOISE_PREDICATE_RE.sub("", cleaned)

    tokens: set[str] = set()
    # 抽取英文/数字词（如 p1、sla、saas、erp）
    for w in re.findall(r"[a-zA-Z0-9]+", cleaned):
        lw = w.lower()
        if len(lw) >= 2:
            tokens.add(lw)
    # 抽取连续汉字串并切分 2-gram
    for seg in re.findall(r"[\u4e00-\u9fff]+", cleaned):
        for i in range(len(seg) - 1):
            tokens.add(seg[i : i + 2])
    return frozenset(tokens)


def _derive_dynamic_anchor(text: str) -> str:
    """为任意自定义行业条款生成可读的短主题标题（6~22 字）"""
    cleaned = _LIST_PREFIX_RE.sub("", text).strip()
    cleaned = _CLAUSE_PREFIX_RE.sub("", cleaned).strip()
    cleaned = _CALENDAR_DATE_RE.sub("", cleaned).strip()
    # 先截取首逗号前核心主句，再按变更/极性谓词切出业务主语
    head = re.split(r"[，,]", cleaned)[0].strip()
    parts = _ANCHOR_SPLIT_RE.split(head, maxsplit=1)
    subject = parts[0].strip(" ：:；;、。")
    if len(subject) < 4:
        subject = head[:18].strip(" ：:；;、。")
    return subject[:22] or "通用业务条款"


def split_clauses(content: str) -> list[ClauseInfo]:
    """将整篇制度按行、分号与句号切分为可比对的独立条款，同时提取主句前缀特征"""
    raw_chunks = re.split(r"[\n；;。]+", content)
    clauses: list[ClauseInfo] = []
    for chunk in raw_chunks:
        text = chunk.strip()
        if len(text) < 6:
            continue
        # 跳过纯标题行（无数字也无极性词且未命中主题锚点，避免标题互相误配）
        qs = extract_quantities(text)
        pol = detect_polarity(text)
        anchor = match_topic_anchor(text)
        if not qs and not pol and not anchor:
            continue
        prefix = re.split(r"[，,]", text, maxsplit=1)[0].strip()
        clauses.append(
            ClauseInfo(
                text=text,
                prefix_text=prefix,
                topic_anchor=anchor,
                quantities=qs,
                polarity=pol,
                prefix_tokens=_extract_topic_tokens(prefix),
                full_tokens=_extract_topic_tokens(text),
            )
        )
    return clauses


def _pair_score(a_tokens: frozenset[str], b_tokens: frozenset[str]) -> tuple[int, float, float]:
    """计算两组词元的交集个数、Dice 系数与短边覆盖率"""
    if not a_tokens or not b_tokens:
        return 0, 0.0, 0.0
    common = len(a_tokens & b_tokens)
    dice = (2.0 * common) / (len(a_tokens) + len(b_tokens))
    min_cov = common / min(len(a_tokens), len(b_tokens))
    return common, dice, min_cov


def _clauses_match(ac: ClauseInfo, sc: ClauseInfo) -> tuple[bool, str]:
    """
    双通道主题匹配：
    1. 若两条款同时命中同一预置锚点则直接配对；
    2. 否则执行通用中文 2-gram + 英文词元主句/全文相似度判定（支持任意未知行业文档）。
    返回 (是否配对成功, 用于展示的主题锚点名称)。
    """
    if ac.topic_anchor and sc.topic_anchor and ac.topic_anchor == sc.topic_anchor:
        return True, sc.topic_anchor

    # 优先比较逗号前核心业务主句，防止长补充说明稀释相似度
    pc, p_dice, p_cov = _pair_score(ac.prefix_tokens, sc.prefix_tokens)
    if pc >= 3 and (p_dice >= 0.45 or p_cov >= 0.58):
        return True, sc.topic_anchor or ac.topic_anchor or _derive_dynamic_anchor(sc.text)

    # 兜底比较整句词元相似度
    fc, f_dice, f_cov = _pair_score(ac.full_tokens, sc.full_tokens)
    if fc >= 4 and (f_dice >= 0.50 or f_cov >= 0.65):
        return True, sc.topic_anchor or ac.topic_anchor or _derive_dynamic_anchor(sc.text)

    return False, ""


def _quantity_pair_conflict(
    existing_qs: list[NormalizedQuantity],
    staging_qs: list[NormalizedQuantity],
) -> tuple[NormalizedQuantity, NormalizedQuantity] | None:
    """判断同一主题条款下同单位主数值是否出现漂移"""
    for sq in staging_qs:
        for eq in existing_qs:
            if sq.unit == eq.unit and sq.value != eq.value:
                return eq, sq
    return None


def _doc_family_key(doc_code: str) -> str:
    """提取制度编号前缀用于识别同系列版本重叠（如 DOC-MED-2024-01 -> DOC-MED）"""
    parts = doc_code.upper().split("-")
    return "-".join(parts[:2]) if len(parts) >= 2 else doc_code.upper()


def scan_workspace_conflicts(
    workspace: dict[str, Any],
    staging_docs: list[dict[str, Any]],
    active_docs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    执行 L1 确定性通用知识冲突扫描（零词表依赖），并对可选 L2 裁判做 PrivacyEgressGuard 预检。
    返回 (检出的冲突列表, 扫描诊断元信息)。
    """
    now = utc_now_iso()
    conflicts: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str, str]] = set()
    egress_blocked = False
    egress_note = ""

    for s_doc in staging_docs:
        s_clauses = split_clauses(s_doc["content"])
        s_family = _doc_family_key(s_doc["doc_code"])
        family_overlapped = False

        for a_doc in active_docs:
            if s_doc["doc_id"] == a_doc["doc_id"]:
                continue
            a_clauses = split_clauses(a_doc["content"])
            doc_has_clause_conflict = False

            for sc in s_clauses:
                for ac in a_clauses:
                    matched, anchor_name = _clauses_match(ac, sc)
                    if not matched:
                        continue

                    # 1. 优先检查极性反转（ALLOW vs FORBID，直接定级 P0）
                    if sc.polarity and ac.polarity and sc.polarity != ac.polarity:
                        dedup = (s_doc["doc_id"], a_doc["doc_id"], anchor_name, "POLARITY_REVERSAL")
                        if dedup not in seen_keys:
                            seen_keys.add(dedup)
                            doc_has_clause_conflict = True
                            conflicts.append(
                                {
                                    "conflict_id": f"CF-{uuid.uuid4().hex[:8].upper()}",
                                    "workspace_id": workspace["workspace_id"],
                                    "staging_doc_id": s_doc["doc_id"],
                                    "existing_doc_id": a_doc["doc_id"],
                                    "topic_anchor": anchor_name,
                                    "conflict_type": "POLARITY_REVERSAL",
                                    "severity": "P0",
                                    "staging_clause": sc.text,
                                    "existing_clause": ac.text,
                                    "staging_value": "严禁/禁止" if sc.polarity == "FORBID" else "允许/可先行",
                                    "existing_value": "严禁/禁止" if ac.polarity == "FORBID" else "允许/可先行",
                                    "detection_layer": "L1_DETERMINISTIC",
                                    "explanation": (
                                        f"同一业务事项「{anchor_name}」出现规范极性完全反转："
                                        f"旧版为{'允许' if ac.polarity == 'ALLOW' else '禁止'}，"
                                        f"新版改为{'允许' if sc.polarity == 'ALLOW' else '禁止'}。"
                                        "若不退役旧文档切片，RAG 检索将随机返回相互矛盾的操作指令。"
                                    ),
                                    "resolution": "PENDING",
                                    "resolved_by": None,
                                    "resolver_note": None,
                                    "created_at": now,
                                    "resolved_at": None,
                                }
                            )

                    # 2. 检查同单位数值漂移（NUMERIC_DRIFT，直接定级 P0）
                    qty_diff = _quantity_pair_conflict(ac.quantities, sc.quantities)
                    if qty_diff:
                        eq, sq = qty_diff
                        dedup = (s_doc["doc_id"], a_doc["doc_id"], anchor_name, "NUMERIC_DRIFT")
                        if dedup not in seen_keys:
                            seen_keys.add(dedup)
                            doc_has_clause_conflict = True
                            conflicts.append(
                                {
                                    "conflict_id": f"CF-{uuid.uuid4().hex[:8].upper()}",
                                    "workspace_id": workspace["workspace_id"],
                                    "staging_doc_id": s_doc["doc_id"],
                                    "existing_doc_id": a_doc["doc_id"],
                                    "topic_anchor": anchor_name,
                                    "conflict_type": "NUMERIC_DRIFT",
                                    "severity": "P0",
                                    "staging_clause": sc.text,
                                    "existing_clause": ac.text,
                                    "staging_value": sq.raw,
                                    "existing_value": eq.raw,
                                    "detection_layer": "L1_DETERMINISTIC",
                                    "explanation": (
                                        f"同一业务事项「{anchor_name}」存在量纲数值冲突："
                                        f"旧版写明 {eq.raw}，新版变更为 {sq.raw}。"
                                        "建议裁决为「退役旧文档并清理旧向量」，避免大模型输出过时标准。"
                                    ),
                                    "resolution": "PENDING",
                                    "resolved_by": None,
                                    "resolver_note": None,
                                    "created_at": now,
                                    "resolved_at": None,
                                }
                            )

            # 3. 同系列制度但未检出数值/极性矛盾时，标记 P1 生效期重叠提示
            if (
                not doc_has_clause_conflict
                and not family_overlapped
                and _doc_family_key(a_doc["doc_code"]) == s_family
                and a_doc["status"] == "ACTIVE"
            ):
                family_overlapped = True
                conflicts.append(
                    {
                        "conflict_id": f"CF-{uuid.uuid4().hex[:8].upper()}",
                        "workspace_id": workspace["workspace_id"],
                        "staging_doc_id": s_doc["doc_id"],
                        "existing_doc_id": a_doc["doc_id"],
                        "topic_anchor": f"{s_family} 系列文档版本迭代",
                        "conflict_type": "TEMPORAL_OVERLAP",
                        "severity": "P1",
                        "staging_clause": f"《{s_doc['title']}》生效日期 {s_doc['effective_date']}",
                        "existing_clause": f"《{a_doc['title']}》生效日期 {a_doc['effective_date']}",
                        "staging_value": s_doc["version_tag"],
                        "existing_value": a_doc["version_tag"],
                        "detection_layer": "L1_DETERMINISTIC",
                        "explanation": "检测到同编号系列的新旧两版制度同时存在，请确认是否并存或下线旧版。",
                        "resolution": "PENDING",
                        "resolved_by": None,
                        "resolver_note": None,
                        "created_at": now,
                        "resolved_at": None,
                    }
                )

    # 若启用可选 L2 语义裁判，必须先经 PrivacyEgressGuard 严格检查载荷是否含 PII
    if workspace.get("judge_enabled"):
        combined = "\n".join(d["content"] for d in staging_docs + active_docs)
        pii_check = scan_and_redact(combined, mask_mode="strict")
        allowed, reason = PrivacyEgressGuard.allow_judge_call(
            str(workspace.get("judge_base_url", "")),
            has_sensitive_data=pii_check.has_pii,
        )
        if not allowed:
            egress_blocked = True
            egress_note = reason

    meta = {
        "l1_conflicts_found": len(conflicts),
        "p0_count": sum(1 for c in conflicts if c["severity"] == "P0"),
        "p1_count": sum(1 for c in conflicts if c["severity"] == "P1"),
        "l2_judge_enabled": bool(workspace.get("judge_enabled")),
        "l2_judge_called": False,
        "privacy_egress_blocked": egress_blocked,
        "privacy_egress_note": egress_note,
    }
    return conflicts, meta


async def scan_workspace_conflicts_async(
    workspace: dict[str, Any],
    staging_docs: list[dict[str, Any]],
    active_docs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    异步入口：先执行 L1 确定性通用冲突扫描，再在启用且通过隐私守卫时调用可选 L2 语义裁判补充隐式冲突。
    """
    conflicts, meta = scan_workspace_conflicts(workspace, staging_docs, active_docs)
    if not workspace.get("judge_enabled") or meta["privacy_egress_blocked"]:
        return conflicts, meta

    judge_url = str(workspace.get("judge_base_url") or "").strip().rstrip("/")
    if not judge_url or not staging_docs or not active_docs:
        return conflicts, meta

    prompt = (
        "你是企业制度冲突审计专家。请对比以下新版待发制度与旧版活跃制度，"
        "找出存在隐含矛盾的条款，仅输出 JSON 数组 [{\"topic\":\"\",\"severity\":\"P1\",\"old\":\"\",\"new\":\"\",\"reason\":\"\"}]，无冲突输出 []。\n"
        f"【新版待发】\n{staging_docs[0]['content'][:1500]}\n"
        f"【旧版活跃】\n{active_docs[0]['content'][:1500]}"
    )
    headers = {"Content-Type": "application/json"}
    judge_key = str(workspace.get("judge_api_key") or "").strip()
    if judge_key:
        headers["Authorization"] = f"Bearer {judge_key}"

    target_endpoint = f"{judge_url}/chat/completions"
    use_proxy = not is_local_or_private_endpoint(target_endpoint)
    try:
        async with httpx.AsyncClient(trust_env=use_proxy) as client:
            r = await client.post(
                target_endpoint,
                headers=headers,
                json={
                    "model": workspace.get("judge_model") or "qwen2.5:14b",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.1,
                },
                timeout=12.0,
            )
            r.raise_for_status()
            content = str(((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or "[]")
            match = re.search(r"\[.*\]", content, re.S)
            items = json.loads(match.group(0)) if match else []
            meta["l2_judge_called"] = True
            existing_anchors = {c["topic_anchor"] for c in conflicts}
            now = utc_now_iso()
            for item in items:
                if not isinstance(item, dict):
                    continue
                topic = str(item.get("topic") or "隐式语义冲突").strip()[:24]
                if topic in existing_anchors:
                    continue
                existing_anchors.add(topic)
                conflicts.append(
                    {
                        "conflict_id": f"CF-{uuid.uuid4().hex[:8].upper()}",
                        "workspace_id": workspace["workspace_id"],
                        "staging_doc_id": staging_docs[0]["doc_id"],
                        "existing_doc_id": active_docs[0]["doc_id"],
                        "topic_anchor": topic,
                        "conflict_type": "TEMPORAL_OVERLAP",
                        "severity": "P0" if item.get("severity") == "P0" else "P1",
                        "staging_clause": str(item.get("new") or ""),
                        "existing_clause": str(item.get("old") or ""),
                        "staging_value": "L2语义提示",
                        "existing_value": "L2语义提示",
                        "detection_layer": "L2_SEMANTIC_JUDGE",
                        "explanation": str(item.get("reason") or "L2 语义裁判检测到潜在口径冲突。"),
                        "resolution": "PENDING",
                        "resolved_by": None,
                        "resolver_note": None,
                        "created_at": now,
                        "resolved_at": None,
                    }
                )
    except Exception as exc:
        # 优雅降级：本地 Ollama 未启动或网络异常时不影响 L1 确定性结果返回
        meta["l2_judge_error"] = f"L2 语义裁判不可达，已回退纯 L1 结果：{str(exc)[:120]}"

    meta["l1_conflicts_found"] = len(conflicts)
    meta["p0_count"] = sum(1 for c in conflicts if c["severity"] == "P0")
    meta["p1_count"] = sum(1 for c in conflicts if c["severity"] == "P1")
    return conflicts, meta
