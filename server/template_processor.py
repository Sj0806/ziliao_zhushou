import os
import uuid
from copy import deepcopy
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph
from typing import Any, Dict, List, Optional, Tuple

from llm_api import llm_chat_json


def extract_text_from_docx(file_path: str) -> str:
    doc = Document(file_path)
    text_parts = []
    for paragraph in doc.paragraphs:
        if paragraph.text.strip():
            text_parts.append(paragraph.text)
    for table in doc.tables:
        for row in table.rows:
            row_texts = []
            for cell in row.cells:
                if cell.text.strip():
                    row_texts.append(cell.text.strip())
            if row_texts:
                text_parts.append(' | '.join(row_texts))
    return '\n'.join(text_parts)


def _heading_prefix(style_name: str) -> str:
    if "Heading 1" in style_name or "标题 1" in style_name:
        return "# "
    if "Heading 2" in style_name or "标题 2" in style_name:
        return "## "
    if "Heading 3" in style_name or "标题 3" in style_name:
        return "### "
    if "Title" in style_name or style_name == "标题":
        return "【标题】"
    if "List" in style_name:
        return "- "
    return ""


def _display_text(text: str, limit: int = 100) -> str:
    text = text.strip().replace('\n', ' / ')
    if not text:
        return "（空）"
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


def extract_template_structure(doc: Document) -> Tuple[str, Dict[str, Any]]:
    """提取带位置编号的模板结构，供 LLM 生成填充方案。

    返回 (structure_text, positions)：
    - structure_text: 带 [位置编号] 的结构文本
    - positions: 位置编号 -> ('p', paragraph) 或 ('c', cell)，用于原位写入
    """
    structure_parts = []
    positions: Dict[str, Any] = {}

    for i, paragraph in enumerate(doc.paragraphs):
        pid = f"P{i}"
        positions[pid] = ('p', paragraph)
        style_name = paragraph.style.name if paragraph.style else "Normal"
        prefix = _heading_prefix(style_name)
        structure_parts.append(f"[{pid}] {prefix}{_display_text(paragraph.text)}")

    for t_idx, table in enumerate(doc.tables):
        structure_parts.append(f"\n【表格{t_idx + 1}】")
        for r_idx, row in enumerate(table.rows):
            seen = set()
            for c_idx, cell in enumerate(row.cells):
                # 合并单元格在 row.cells 中会重复出现，只记录第一次
                if id(cell) in seen:
                    continue
                seen.add(id(cell))
                cid = f"T{t_idx}R{r_idx}C{c_idx}"
                positions[cid] = ('c', cell)
                structure_parts.append(f"[{cid}] {_display_text(cell.text)}")

    return '\n'.join(structure_parts), positions


def llm_generate_fill_plan(
    structure: str,
    reference_text: str,
    knowledge_base: Optional[str] = None
) -> Dict[str, Any]:
    source_parts = []
    if knowledge_base:
        source_parts.append(f"【知识库内容】\n{knowledge_base}")
    if reference_text:
        source_parts.append(f"【参考文件内容】\n{reference_text}")
    source_content = '\n\n'.join(source_parts) if source_parts else "（未提供任何参考资料）"

    prompt = f"""# 角色
你是一名专业的文档内容整理专家。模板文档已被解析为带位置编号的位置列表：段落编号为 P0、P1...，表格单元格编号为 T0R0C0（第0个表格第0行第0列）。

# 任务
阅读参考资料，判断模板中每个位置应填写的内容，输出填充方案 JSON。

# 规则
1. fills 中只输出需要填写/覆盖的位置；保留模板原文的位置不要出现在 fills 中。
2. 内容必须从参考资料中提取整理，不可编造数据。
3. 填写内容为纯文本：禁止包含任何 HTML 标签、Markdown 符号、星号；位置内换行用 \\n 表示。
4. 带占位符的标签段落（如"编制单位：______"），输出填写后的完整句子（保留标签，把下划线占位替换为值）。
5. 不要改变模板的结构、标题层级和位置顺序。
6. 应当填写但参考资料中找不到对应信息的位置，不要放入 fills，在 missing_items 中逐项说明。

# 输出格式
必须且只能输出如下合法 JSON，不输出任何其他分析或 Markdown 标记：
{{"fills": {{"位置编号": "填写内容"}}, "missing_items": ["缺失项1"]}}

# 模板结构
{structure}

# 参考资料
{source_content}
"""
    return llm_chat_json("", prompt, return_text={"fills": {}, "missing_items": []}, max_retries=2)


def _clone_run_with_text(src_run, text: str):
    """克隆 run 的格式并替换其文本内容。"""
    new_r = deepcopy(src_run._element)
    for t in new_r.findall(qn('w:t')):
        new_r.remove(t)
    for br in new_r.findall(qn('w:br')):
        new_r.remove(br)
    t_el = new_r.makeelement(qn('w:t'), {})
    t_el.set(qn('xml:space'), 'preserve')
    t_el.text = text
    new_r.append(t_el)
    return new_r


def _set_paragraph_text(paragraph, text: str):
    """原位替换段落文本：保留第一个非空 run 的格式，多行内容克隆该 run 格式。"""
    lines = text.split('\n')
    runs = list(paragraph.runs)
    fmt_run = next((r for r in runs if r.text.strip()), None) or (runs[0] if runs else None)
    if fmt_run is None:
        fmt_run = paragraph.add_run()
    fmt_run.text = lines[0]
    for extra in lines[1:]:
        paragraph._element.append(_clone_run_with_text(fmt_run, extra))
    # 移除原段落其余 run，避免旧文本残留
    for run in runs:
        if run is not fmt_run:
            run._element.getparent().remove(run._element)


def _set_cell_text(cell, text: str):
    """原位替换单元格文本：第一个段落保留原格式，多行内容克隆首段格式新增段落。"""
    lines = text.split('\n')
    first_p = cell.paragraphs[0]
    _set_paragraph_text(first_p, lines[0])
    fmt_run = first_p.runs[0] if first_p.runs else None
    for extra in lines[1:]:
        new_p = deepcopy(first_p._element)
        for r in new_p.findall(qn('w:r')):
            new_p.remove(r)
        cell._element.append(new_p)
        para = Paragraph(new_p, cell)
        if fmt_run is not None:
            para._element.append(_clone_run_with_text(fmt_run, extra))
        else:
            para.add_run(extra)


def apply_fill_plan(doc: Document, positions: Dict[str, Any], fills: Dict[str, str]) -> int:
    applied = 0
    for pos_id, content in (fills or {}).items():
        if pos_id not in positions or content is None:
            continue
        content = str(content).strip()
        if not content:
            continue
        kind, obj = positions[pos_id]
        if kind == 'p':
            _set_paragraph_text(obj, content)
        else:
            _set_cell_text(obj, content)
        applied += 1
    return applied


def _append_missing_note(doc: Document, missing_items: List[str]):
    p = doc.add_paragraph()
    run = p.add_run("【资料整合助手 - 缺失内容说明】")
    run.bold = True
    run.font.size = Pt(12)
    run.font.color.rgb = RGBColor(0xC0, 0x39, 0x2B)
    for item in missing_items:
        mp = doc.add_paragraph()
        mr = mp.add_run(f"「{item}」：在知识库和参考文件中均未找到相关内容，请手动补充。")
        mr.font.size = Pt(10)
        mr.font.color.rgb = RGBColor(0x99, 0x99, 0x99)


def process_template_with_references(
    template_path: str,
    reference_texts: List[str],
    knowledge_base: Optional[str] = None
) -> Dict[str, Any]:
    doc = Document(template_path)
    structure, positions = extract_template_structure(doc)

    combined_reference = '\n'.join(reference_texts)
    llm_result = llm_generate_fill_plan(structure, combined_reference, knowledge_base)

    fills = llm_result.get('fills', {}) or {}
    missing_items = llm_result.get('missing_items', []) or []

    applied = apply_fill_plan(doc, positions, fills)

    if missing_items:
        _append_missing_note(doc, missing_items)

    output_dir = "/root/xjw/ziliao_zhushou/outputfile"
    os.makedirs(output_dir, exist_ok=True)
    output_filename = f"{output_dir}/{uuid.uuid4()}.docx"
    doc.save(output_filename)

    return {
        'output_path': output_filename,
        'missing_items': missing_items,
        'filled': applied > 0
    }
