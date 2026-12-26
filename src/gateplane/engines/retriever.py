"""
零外部向量库依赖的轻量动态全文检索引擎 —
供仿真上游（sim_upstream）与直连真实大模型模式（real_llm）共享：
对任意用户上传的 .docx / .pdf / .md / .txt 文档执行中文 2-gram + 关键词打分检索，
未命中有效重合时规范拒答；命中多篇未退役版本时并列返回循证切片以真实暴露新旧冲突。
"""

from __future__ import annotations

import re
from typing import Any

# 高频停用双字词（降低“是多少”、“是什么”等提问虚词干扰）
_STOP_BIGRAMS: frozenset[str] = frozenset(
    {
        "什么",
        "多少",
        "怎么",
        "如何",
        "请问",
        "帮我",
        "一下",
        "现在",
        "当前",
        "最新",
        "目前",
        "规定",
        "标准",
        "政策",
        "是否",
        "可以",
        "能够",
        "告诉",
        "查询",
        "核对",
        "确认",
        "我们",
        "这里",
        "这个",
        "那个",
        "以及",
        "或者",
    }
)


def _tokenize_query(text: str) -> set[str]:
    """提取中文 2-gram（剔除停用虚词）与英文/数字词元用于轻量相似度匹配"""
    tokens: set[str] = set()
    for w in re.findall(r"[a-zA-Z0-9]+", text):
        lw = w.lower()
        if len(lw) >= 2:
            tokens.add(lw)
    for seg in re.findall(r"[\u4e00-\u9fff]+", text):
        for i in range(len(seg) - 1):
            bg = seg[i : i + 2]
            if bg not in _STOP_BIGRAMS:
                tokens.add(bg)
    return tokens


def retrieve_top_docs(
    active_docs: list[dict[str, Any]],
    query: str,
    *,
    top_k: int = 3,
    min_score: float = 0.22,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    从活跃文档集合中检索与 query 最相关的 Top-K 文档及最匹配条款。
    返回 (Dify 格式引用切片列表, 命中条款明细列表)。
    """
    q_tokens = _tokenize_query(query)
    if not q_tokens or not active_docs:
        return [], []

    scored: list[tuple[float, dict[str, Any], str]] = []
    for doc in active_docs:
        full_text = f"{doc.get('title', '')}\n{doc.get('content', '')}"
        lines = [ln.strip() for ln in re.split(r"[\n；;。]+", doc.get("content", "")) if len(ln.strip()) >= 5]
        if not lines:
            continue

        # 以最匹配的单行条款为主评分，叠加文档标题命中加成
        best_line = lines[0]
        best_line_score = 0.0
        for ln in lines:
            ln_tokens = _tokenize_query(ln)
            if not ln_tokens:
                continue
            hit = len(q_tokens & ln_tokens)
            # 提问词覆盖率为主，辅以精确子串命中加权
            ratio = hit / max(1, len(q_tokens))
            if hit >= 2 and ratio > best_line_score:
                best_line_score = ratio
                best_line = ln

        doc_tokens = _tokenize_query(full_text)
        doc_hit = len(q_tokens & doc_tokens)
        doc_ratio = doc_hit / max(1, len(q_tokens))
        final_score = max(best_line_score, doc_ratio * 0.85)
        # 若至少命中 2 个实质词元且超过门槛，纳入候选
        if doc_hit >= 2 and final_score >= min_score:
            scored.append((min(0.99, round(final_score, 2)), doc, best_line))

    scored.sort(key=lambda item: (-item[0], item[1].get("effective_date", "")), reverse=False)
    top_items = scored[:top_k]

    citations = [
        {
            "document_id": item[1]["doc_id"],
            "document_name": item[1]["title"],
            "content": item[1]["content"],
            "score": item[0],
        }
        for item in top_items
    ]
    matched_lines = [
        {
            "doc_id": item[1]["doc_id"],
            "title": item[1]["title"],
            "line": item[2],
            "score": item[0],
        }
        for item in top_items
    ]
    return citations, matched_lines


def synthesize_extractive_answer(
    active_docs: list[dict[str, Any]],
    query: str,
) -> tuple[str, list[dict[str, Any]]]:
    """
    基于动态检索切片生成循证回答（零大模型依赖）：
    - 未命中：返回规范拒答；
    - 命中单篇：直引最相关条款；
    - 命中多篇：并列呈现多版本条款，直观暴露未退役旧文档造成的冲突风险！
    """
    citations, lines = retrieve_top_docs(active_docs, query)
    if not citations:
        return "知识库未收录与该问题相关的业务规定，无法确认具体执行标准。", []

    if len(lines) == 1:
        item = lines[0]
        ans = f"根据当前生效文档《{item['title']}》（{item['doc_id']}）：{item['line']}。"
        return ans, citations

    # 若同时召回 2 篇及以上文档，保留各文档命中条款，便于验证发版退役前后变化
    snippets = "；".join(
        f"《{item['title']}》（{item['doc_id']}）写明：{item['line']}" for item in lines[:2]
    )
    ans = f"当前活跃知识库共检索到 {len(lines)} 份相关文档（如为新旧版本并存建议及时退役旧版）：{snippets}。"
    return ans, citations
