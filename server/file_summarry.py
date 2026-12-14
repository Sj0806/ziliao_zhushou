import os
import re
import logging
import pymysql
from bs4 import BeautifulSoup
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_LINE_SPACING
from htmldocx import HtmlToDocx
from minio_tool import upload_file,client
import datetime
from minio.error import S3Error
from minio_tool import upload_to_minio

logger = logging.getLogger(__name__)

BODY_EAST_ASIA_FONT = "宋体"
HEADING_EAST_ASIA_FONT = "黑体"
WESTERN_FONT = "Arial"

# 标准 Word 排版：正文小四(12pt) 宋体 1.5倍行距；标题黑色按层级对应字号
BLACK = RGBColor(0, 0, 0)
DEFAULT_LINE_SPACING = 1.5
HEADING_SIZES = {1: 16.0, 2: 15.0, 3: 14.0}   # H1 三号 / H2 小三 / H3 四号
BODY_SIZE = 12.0                                # 小四


def _heading_level(paragraph):
    """返回标题层级 1/2/3，非标题返回 None。兼容中英文样式名。"""
    style_name = getattr(getattr(paragraph, "style", None), "name", "") or ""
    for lvl in (1, 2, 3):
        if f"Heading {lvl}" in style_name or f"标题 {lvl}" in style_name:
            return lvl
    return None


def _is_heading_1_to_3(paragraph):
    return _heading_level(paragraph) is not None


def _set_run_fonts(run, east_asia_font):
    run.font.name = WESTERN_FONT
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    r_fonts.set(qn("w:ascii"), WESTERN_FONT)
    r_fonts.set(qn("w:hAnsi"), WESTERN_FONT)
    r_fonts.set(qn("w:eastAsia"), east_asia_font)


def _apply_paragraph_fonts(paragraph):
    east_asia_font = HEADING_EAST_ASIA_FONT if _is_heading_1_to_3(paragraph) else BODY_EAST_ASIA_FONT
    for run in paragraph.runs:
        _set_run_fonts(run, east_asia_font)


def _apply_document_fonts(doc):
    for paragraph in doc.paragraphs:
        _apply_paragraph_fonts(paragraph)

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    _apply_paragraph_fonts(paragraph)


def _default_profile():
    """标准 Word 排版画像：宋体、黑色、1.5倍行距；标题按层级对应字号加粗。"""
    body = {"font": BODY_EAST_ASIA_FONT, "size": BODY_SIZE, "color": BLACK, "bold": False}
    headings = {}
    for lvl, size in HEADING_SIZES.items():
        headings[lvl] = {"font": HEADING_EAST_ASIA_FONT, "size": size, "color": BLACK, "bold": True}
    return {"headings": headings, "body": body, "line_spacing": DEFAULT_LINE_SPACING}


def _spec_from_run(run, is_heading, level):
    """从模板 run 提取格式画像 spec。"""
    rpr = run._element.find(qn('w:rPr'))
    east_asia = HEADING_EAST_ASIA_FONT if is_heading else BODY_EAST_ASIA_FONT
    if rpr is not None:
        rfonts = rpr.find(qn('w:rFonts'))
        if rfonts is not None:
            ea = rfonts.get(qn('w:eastAsia'))
            if ea:
                east_asia = ea
    size = run.font.size.pt if run.font.size else (HEADING_SIZES.get(level) if is_heading else BODY_SIZE)
    color = run.font.color.rgb if run.font.color and run.font.color.rgb else BLACK
    bold = run.bold if run.bold is not None else is_heading
    return {"font": east_asia, "size": size, "color": color, "bold": bold}


def _extract_style_profile(template_path):
    """从模板文档提取各级标题/正文的实际格式画像。

    返回 {"headings": {1: spec, 2: spec, 3: spec}, "body": spec, "line_spacing": float}
    """
    profile = {"headings": {}, "body": None, "line_spacing": DEFAULT_LINE_SPACING}
    try:
        doc = Document(template_path)
    except Exception:
        return profile

    # 行距：取第一个有显式行距设置的段落
    for paragraph in doc.paragraphs:
        pf = paragraph.paragraph_format
        if pf.line_spacing is not None:
            profile["line_spacing"] = pf.line_spacing
            break

    for paragraph in doc.paragraphs:
        if not paragraph.text.strip() or not paragraph.runs:
            continue
        run = next((r for r in paragraph.runs if r.text.strip()), paragraph.runs[0])
        level = _heading_level(paragraph)
        if level is not None:
            if level not in profile["headings"]:
                profile["headings"][level] = _spec_from_run(run, True, level)
        else:
            if profile["body"] is None:
                profile["body"] = _spec_from_run(run, False, None)

    # 兜底：模板里缺哪级标题就用标准默认值补齐
    defaults = _default_profile()
    for lvl in (1, 2, 3):
        if lvl not in profile["headings"]:
            profile["headings"][lvl] = defaults["headings"][lvl]
    if profile["body"] is None:
        profile["body"] = defaults["body"]
    return profile


def _apply_spec_to_runs(paragraph, spec):
    for run in paragraph.runs:
        _set_run_fonts(run, spec["font"])
        if spec.get("size"):
            run.font.size = Pt(spec["size"])
        if spec.get("color") is not None:
            run.font.color.rgb = spec["color"]
        if spec.get("bold") is not None:
            run.bold = spec["bold"]


def _set_line_spacing(paragraph, line_spacing):
    pf = paragraph.paragraph_format
    pf.line_spacing = line_spacing
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE


def _apply_profile_to_document(doc, profile):
    """按样式画像覆盖 doc 中所有 run 的字体/字号/颜色/加粗，并设置 1.5 倍行距。"""
    line_spacing = profile.get("line_spacing") or DEFAULT_LINE_SPACING
    headings = profile.get("headings") or {}
    body_spec = profile.get("body")

    for paragraph in doc.paragraphs:
        level = _heading_level(paragraph)
        if level is not None and level in headings:
            _apply_spec_to_runs(paragraph, headings[level])
        elif body_spec is not None:
            _apply_spec_to_runs(paragraph, body_spec)
        else:
            _apply_paragraph_fonts(paragraph)
        _set_line_spacing(paragraph, line_spacing)

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    if body_spec is not None:
                        _apply_spec_to_runs(paragraph, body_spec)
                    else:
                        _apply_paragraph_fonts(paragraph)
                    _set_line_spacing(paragraph, line_spacing)


def _apply_strong_style(soup):
    for strong in soup.find_all("strong"):
        span = soup.new_tag("span")
        span["style"] = "color:#c0392b;"
        for child in list(strong.contents):
            span.append(child.extract())
        strong.append(span)


def _normalize_html_tables(soup):
    """
    规范化 HTML 表格结构，处理 colspan 和 rowspan 属性，避免 htmldocx 索引越界。
    htmldocx 仅根据第一行的列数创建 docx 表格，遇到跨列/跨行时会出现 cell 索引越界。
    方案：展开 colspan（把单元格复制到多个单元格），移除 rowspan，并补齐每行单元格数量到最大列数。
    """
    for table in soup.find_all('table'):
        rows = table.find_all('tr')
        if not rows:
            continue

        # 第一遍：计算每行单元格数（展开 colspan 后），得到最大列数
        row_cell_counts = []
        for tr in rows:
            cells = tr.find_all(['td', 'th'], recursive=False)
            count = 0
            for cell in cells:
                try:
                    cs = int(cell.get('colspan', 1) or 1)
                except (ValueError, TypeError):
                    cs = 1
                count += cs
            row_cell_counts.append(count)

        max_cols = max(row_cell_counts) if row_cell_counts else 0
        if max_cols == 0:
            continue

        # 第二遍：展开 colspan、删除 rowspan，并把每行补齐到 max_cols
        for tr in rows:
            cells = tr.find_all(['td', 'th'], recursive=False)
            current_count = 0
            last_cell = None
            for cell in cells:
                try:
                    cs = int(cell.get('colspan', 1) or 1)
                except (ValueError, TypeError):
                    cs = 1
                # 删除跨行跨列属性
                if cell.has_attr('colspan'):
                    del cell['colspan']
                if cell.has_attr('rowspan'):
                    del cell['rowspan']
                # 展开 colspan：在 cell 之后插入 cs-1 个空副本
                for _ in range(cs - 1):
                    new_cell = soup.new_tag(cell.name)
                    new_cell.append(soup.new_string(""))
                    if last_cell is None:
                        cell.insert_before(new_cell)
                    else:
                        last_cell.insert_after(new_cell)
                    last_cell = new_cell
                current_count += cs
                last_cell = cell

            # 如果该行总列数小于最大列数，在行末追加空单元格
            if current_count < max_cols:
                for _ in range(max_cols - current_count):
                    new_cell = soup.new_tag('td')
                    new_cell.append(soup.new_string(""))
                    tr.append(new_cell)


def process_and_convert_to_word(html_content, output_filename="/root/lct/project/gdts_http_api01/outputfile/试卷0001.docx"):
    """
    解析 HTML 生成 Word。

    若环境变量 TEMPLATE_DOCX_PATH 指向一个 docx 模板，则提取模板的
    标题/正文字体、字号、颜色、加粗格式画像，套用到输出文档上，
    使输出格式与模板一致；否则采用标准 Word 排版（正文小四宋体 1.5倍
    行距、标题黑色按层级对应字号）。
    """
    try:
        # 1. 使用 BeautifulSoup 解析 HTML
        logger.info(f"解析 HTML:{html_content}")
        soup = BeautifulSoup(html_content, 'html.parser')
        _apply_strong_style(soup)
        _normalize_html_tables(soup)

        # 2. 确定基础文档：配了模板则用模板做骨架，否则新建
        template_path = os.environ.get("TEMPLATE_DOCX_PATH", "").strip()
        if template_path and os.path.exists(template_path):
            doc = Document(template_path)
            # 清空模板原有正文内容，只保留 styles.xml / 页面设置作为骨架
            for paragraph in doc.paragraphs:
                p_element = paragraph._element
                p_element.getparent().remove(p_element)
            for table in doc.tables:
                t_element = table._element
                t_element.getparent().remove(t_element)
            profile = _extract_style_profile(template_path)
        else:
            doc = Document()
            profile = _default_profile()

        new_parser = HtmlToDocx()
        new_parser.add_html_to_document(str(soup), doc)

        # 3. 应用标准排版画像（标题黑色对应字号 / 正文小四宋体 / 1.5倍行距）
        _apply_profile_to_document(doc, profile)

        # 确保输出目录存在
        output_dir = os.path.dirname(output_filename)
        if output_dir and not os.path.exists(output_dir):
            os.makedirs(output_dir)

        doc.save(output_filename)
        download_url,object_file_name=upload_to_minio(local_file_path=output_filename)

        logger.info(f"✅ Word转换成功！文件已保存为: {os.path.abspath(output_filename)}")

        if os.path.exists(output_filename):
            os.remove(output_filename)
            logger.info('删除成功')
        return download_url,object_file_name

    except Exception as e:
        logger.error(f"❌ 处理流程发生错误: {e}", exc_info=True)
