"""
生成开箱可上传实测的本地真实 Word (.docx) 与 Markdown (.md) 制度文档样本 —
均不属于预置医疗/制造工作空间，用于验证 GatePlane 通用无词表冲突引擎与真实文件上传链路。
严禁出现任何真实公司名称。
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from gateplane.engines.pii_guard import compute_cn_id_checksum

# 输出目录：D:\AI-Google\gateplane\examples\real-docs
OUT_DIR = Path(__file__).resolve().parent.parent / "examples" / "real-docs"

# 合法 GB 11643-1999 测试身份证号（非真实个人）
DEMO_SUPERVISOR_ID = compute_cn_id_checksum("32050819930618224")


def _write_minimal_docx(path: Path, lines: list[str]) -> None:
    """使用标准库 zipfile 写入 100% 合法可被 Word/LibreOffice/doc_parser 打开的 .docx 文件"""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        '</Relationships>'
    )
    paragraphs = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>'
        for line in lines
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{paragraphs}<w:sectPr/></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)


def generate_all() -> list[Path]:
    """生成两组跨行业新旧制度对比文件并返回生成路径列表"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    # 1. 零售连锁门店 Word 文档对（非预置词表）
    retail_old = OUT_DIR / "零售连锁门店考勤与备用金管理制度_2025旧版.docx"
    _write_minimal_docx(
        retail_old,
        [
            "零售连锁门店考勤与备用金管理制度（2025旧版）",
            "一、考勤与扣款规定",
            "1. 门店员工考勤迟到每次扣款标准为 30元/次，当月累计超过3次通报批评。",
            "2. 考勤异常允许员工每月事后补卡 3次，由值班店长口头核实即可。",
            "二、备用金与联系督导",
            "3. 门店店长日常备用金单笔免审额度为 500元，超出部分须报区域经理。",
            f"4. 总部运营督导核验联系人周琳，手机号 13612349876，备案身份证号 {DEMO_SUPERVISOR_ID}。",
        ],
    )
    created.append(retail_old)

    retail_new = OUT_DIR / "零售连锁门店考勤与内控升级新规_2026待发版.docx"
    _write_minimal_docx(
        retail_new,
        [
            "零售连锁门店考勤与内控升级新规（2026待发版）",
            "一、考勤扣款与补卡内控升级",
            "1. 门店员工考勤迟到每次扣款标准统一上调为 80元/次，不再设口头豁免。",
            "2. 考勤异常严禁任何事后补卡行为，须在打卡当班由视频系统复核并线上申诉。",
            "二、备用金免审权限收紧",
            "3. 门店店长日常备用金单笔免审额度下调为 200元，其余支出均须财务前置审批。",
        ],
    )
    created.append(retail_new)

    # 2. SaaS 售后服务 SLA Markdown 文档对（非预置词表）
    saas_old = OUT_DIR / "企业SaaS售后服务SLA与退款规范_v1旧版.md"
    saas_old.write_text(
        "# 企业 SaaS 售后服务 SLA 与退款规范（v1 旧版）\n\n"
        "1. P1 故障响应时限为 60分钟，重大故障需同步值班技术总监。\n"
        "2. 客户首月无理由退款允许一线客服直接审批放行，无需二次复核。\n"
        "3. 服务中断单笔赔付上限为 1000元，按年度账单折抵。\n",
        encoding="utf-8",
    )
    created.append(saas_old)

    saas_new = OUT_DIR / "企业SaaS售后服务SLA与风控新规_v2新版.md"
    saas_new.write_text(
        "# 企业 SaaS 售后服务 SLA 与风控新规（v2 新版）\n\n"
        "1. P1 故障响应时限缩短为 15分钟，超期将自动触发升级告警。\n"
        "2. 客户首月无理由退款严禁一线客服直接审批放行，须经财务主管线上审批。\n"
        "3. 服务中断单笔赔付上限调整为 2000元，支持原路径退回。\n",
        encoding="utf-8",
    )
    created.append(saas_new)

    return created


if __name__ == "__main__":
    for p in generate_all():
        print(f"已生成样本: {p}")
