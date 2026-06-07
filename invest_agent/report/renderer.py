"""报告渲染与导出：组装 Markdown，并支持导出为 .docx。"""
from __future__ import annotations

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
