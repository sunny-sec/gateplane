"""
多格式真实业务文档解析器 —
零重依赖提取本地上传的 .md / .txt / .csv / .docx / .pdf 制度正文：
1. 纯文本类（.md/.txt/.csv）自动兼容 UTF-8 / UTF-8-BOM / GB18030 中文编码；
2. Word（.docx）使用标准库 zipfile + ElementTree 提取段落与表格单元格；
3. PDF（.pdf）通过 pypdf 逐页抽取文本并保留换行结构。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

# 支持上传的文档后缀白名单
SUPPORTED_EXTENSIONS: tuple[str, ...] = (".md", ".txt", ".csv", ".docx", ".pdf")

# OpenXML Word 主命名空间
_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _decode_text_bytes(raw: bytes) -> str:
    """按常见中文与通用编码依次解码纯文本字节流，避免 Windows GBK 文件报错"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_docx_text(raw: bytes) -> str:
    """零第三方依赖解析 .docx OpenXML 压缩包内的段落与表格文字"""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            if "word/document.xml" not in zf.namelist():
                raise ValueError("该 .docx 文件缺少 word/document.xml 主文档内容，可能已损坏。")
            xml_bytes = zf.read("word/document.xml")
    except zipfile.BadZipFile as exc:
        raise ValueError("上传的 .docx 不是合法的 Word OpenXML 文件。") from exc

    root = ET.fromstring(xml_bytes)
    lines: list[str] = []

    # 按文档体顺序遍历顶层段落与表格行，保留条款独立成行便于冲突检测切分
    body = root.find(f"{_W_NS}body")
    if body is None:
        return ""

    for child in body:
        if child.tag == f"{_W_NS}p":
            txt = "".join(node.text or "" for node in child.iter(f"{_W_NS}t")).strip()
            if txt:
                lines.append(txt)
        elif child.tag == f"{_W_NS}tbl":
            for row in child.findall(f"{_W_NS}tr"):
                cells: list[str] = []
                for cell in row.findall(f"{_W_NS}tc"):
                    cell_txt = " ".join(
                        "".join(t.text or "" for t in p.iter(f"{_W_NS}t")).strip()
                        for p in cell.findall(f"{_W_NS}p")
                    ).strip()
                    if cell_txt:
                        cells.append(cell_txt)
                if cells:
                    lines.append(" | ".join(cells))

    return "\n".join(lines)


def _extract_pdf_text(raw: bytes) -> str:
    """使用 pypdf 按页提取 PDF 文本内容"""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("当前环境未安装 pypdf，暂无法解析 PDF 文档。") from exc

    try:
        reader = PdfReader(io.BytesIO(raw))
    except Exception as exc:
        raise ValueError(f"无法读取 PDF 文件：{exc}") from exc

    pages_text: list[str] = []
    for page in reader.pages:
        extracted = (page.extract_text() or "").strip()
        if extracted:
            pages_text.append(extracted)
    return "\n".join(pages_text)


def parse_document_bytes(filename: str, raw: bytes) -> str:
    """根据文件名后缀解析上传的真实业务文档，返回规整后的非空正文字符串"""
    if not raw:
        raise ValueError("上传的文件为空，请检查文件内容。")

    ext = Path(filename or "").suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"暂不支持的文件格式「{ext or '无后缀'}」，仅支持：{', '.join(SUPPORTED_EXTENSIONS)}"
        )

    if ext in (".md", ".txt", ".csv"):
        text = _decode_text_bytes(raw)
    elif ext == ".docx":
        text = _extract_docx_text(raw)
    else:
        text = _extract_pdf_text(raw)

    cleaned = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
    if len(cleaned) < 10:
        raise ValueError("解析到的有效文本过少（少于 10 个字符），扫描版图片 PDF 需先执行 OCR。")
    return cleaned
