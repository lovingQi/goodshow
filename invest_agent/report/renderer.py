"""报告渲染与导出：组装 Markdown，并支持导出为 .docx。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from invest_agent.report.citation import Citation


def render_markdown(
    template_name: str,
    industry: str,
    time_window: str,
    sections: list[tuple[str, str]],
    citations: list[Citation],
) -> str:
    """sections: [(章节标题, 章节正文)]。返回完整 Markdown。"""
    lines: list[str] = [f"# {industry}{template_name}", ""]
    if time_window:
        lines.append(f"> 时间范围：{time_window}")
        lines.append("")
    for title, body in sections:
        lines.append(f"## {title}")
        lines.append("")
        lines.append(body.strip())
        lines.append("")
    if citations:
        lines.append("## 参考资料")
        lines.append("")
        for c in citations:
            lines.append(
                f"[{c.index}] {c.title}（{c.publish_time or '时间未知'}）"
            )
        lines.append("")
    lines.append("> 本报告由系统自动生成，为高质量初稿，须经人工三级审核。")
    return "\n".join(lines)


def render_extended_report(
    blueprint_name: str,
    target_display: str,
    target_code: str,
    body: str,
    face_results: list,
    references: list[dict],
    time_window: str = "",
) -> str:
    """五面体系报告：LLM 综合正文 + 各面附录（小结/关键指标/图表名）+ 参考资料。

    face_results: list[FaceResult]（含 to_dict）。references: 已编号的引用列表。
    """
    header = f"{target_display}"
    if target_code:
        header += f"（{target_code}）"
    lines: list[str] = [f"# {header} · {blueprint_name}", ""]
    lines.append(f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
    if time_window:
        lines.append(f"> 时间范围：{time_window}")
    lines.append("")
    lines.append(body.strip())
    lines.append("")
    lines.append("---")
    lines.append("## 五面数据附录")
    lines.append("")
    for fr in face_results:
        d = fr.to_dict() if hasattr(fr, "to_dict") else fr
        status = d.get("status")
        flag = "" if status == "ok" else f"（{status}）"
        lines.append(f"### {d.get('title')}{flag}")
        lines.append("")
        summary = (d.get("summary") or "").strip()
        if summary:
            lines.append(summary)
            lines.append("")
        charts = d.get("charts") or []
        if charts:
            chart_names = "、".join(c.get("title", "") for c in charts)
            lines.append(f"*图表：{chart_names}*")
            lines.append("")
    if references:
        lines.append("## 参考资料")
        lines.append("")
        for r in references:
            lines.append(f"[{r.get('index')}] {r.get('title')}（{r.get('publish_time', '时间未知')}）")
        lines.append("")
    lines.append("> 本报告由系统自动生成，融合见微五面数据，为高质量初稿，须经人工审核，不构成投资建议。")
    return "\n".join(lines)


def export_pdf(markdown_text: str, dest_path: str) -> str:
    """把 Markdown 文本导出为 PDF（reportlab + 内置 STSong-Light CID 中文字体，无需系统库）。

    按行映射标题/引用/正文（与 docx 导出同策略），避免引入 cairo 等系统依赖。
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    font_name = "STSong-Light"
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(font_name))
    except Exception:  # noqa: BLE001  注册失败退回默认字体（英文）
        font_name = "Helvetica"

    base = getSampleStyleSheet()["Normal"]
    styles = {
        "h1": ParagraphStyle("h1", parent=base, fontName=font_name, fontSize=18, leading=24, spaceAfter=10),
        "h2": ParagraphStyle("h2", parent=base, fontName=font_name, fontSize=14, leading=20, spaceBefore=8, spaceAfter=6),
        "h3": ParagraphStyle("h3", parent=base, fontName=font_name, fontSize=12, leading=18, spaceBefore=6, spaceAfter=4),
        "q": ParagraphStyle("q", parent=base, fontName=font_name, fontSize=10, leading=16, textColor="#555555", leftIndent=10),
        "p": ParagraphStyle("p", parent=base, fontName=font_name, fontSize=11, leading=18, spaceAfter=4),
    }

    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    flow = []
    for raw in markdown_text.split("\n"):
        line = raw.rstrip()
        if not line:
            flow.append(Spacer(1, 5))
        elif line.startswith("### "):
            flow.append(Paragraph(esc(line[4:]), styles["h3"]))
        elif line.startswith("## "):
            flow.append(Paragraph(esc(line[3:]), styles["h2"]))
        elif line.startswith("# "):
            flow.append(Paragraph(esc(line[2:]), styles["h1"]))
        elif line.startswith("> "):
            flow.append(Paragraph(esc(line[2:]), styles["q"]))
        elif line.startswith("---"):
            flow.append(Spacer(1, 8))
        else:
            flow.append(Paragraph(esc(line), styles["p"]))

    Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        dest_path, pagesize=A4,
        leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.6 * cm, bottomMargin=1.6 * cm,
    )
    doc.build(flow)
    return dest_path


def export_docx(markdown_text: str, dest_path: str) -> str:
    """把 Markdown 文本简单导出为 .docx（首期：按行映射标题/正文）。"""
    from docx import Document

    doc = Document()
    for raw_line in markdown_text.split("\n"):
        line = raw_line.rstrip()
        if line.startswith("# "):
            doc.add_heading(line[2:], level=0)
        elif line.startswith("## "):
            doc.add_heading(line[3:], level=1)
        elif line.startswith("> "):
            p = doc.add_paragraph(line[2:])
            p.style = "Intense Quote" if "Intense Quote" in [s.name for s in doc.styles] else p.style
        elif line:
            doc.add_paragraph(line)
    Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
    doc.save(dest_path)
    return dest_path
