"""
多格式数据解析器。
支持 CSV、JSON、Excel (.xlsx/.xls) 和 Markdown 表格，
将其统一解析为标准化的结构化数据，并自动推断字段类型映射到企微智能表格的 FieldType。
"""

import csv
import json
import re
import logging
from pathlib import Path
from datetime import datetime

logger = logging.getLogger(__name__)

# ── 企微智能表格字段类型常量 ──────────────────────────────
FIELD_TYPE_TEXT = "FIELD_TYPE_TEXT"
FIELD_TYPE_NUMBER = "FIELD_TYPE_NUMBER"
FIELD_TYPE_CHECKBOX = "FIELD_TYPE_CHECKBOX"
FIELD_TYPE_DATE_TIME = "FIELD_TYPE_DATE_TIME"
FIELD_TYPE_URL = "FIELD_TYPE_URL"
FIELD_TYPE_EMAIL = "FIELD_TYPE_EMAIL"
FIELD_TYPE_PHONE_NUMBER = "FIELD_TYPE_PHONE_NUMBER"

# ── 类型推断的正则表达式 ──────────────────────────────────
_URL_PATTERN = re.compile(
    r"^https?://[^\s]+$", re.IGNORECASE
)
_EMAIL_PATTERN = re.compile(
    r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
)
_PHONE_PATTERN = re.compile(
    r"^(?:\+?86)?1[3-9]\d{9}$"
)
_DATE_PATTERNS = [
    re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}"),  # 2024-01-15 or 2024/01/15
    re.compile(r"^\d{1,2}[-/]\d{1,2}[-/]\d{4}"),  # 01-15-2024
]
_DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%m-%d-%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
]


def _is_number(value: str) -> bool:
    """判断字符串是否为数字（整数或浮点数）。"""
    try:
        float(value)
        return True
    except (ValueError, TypeError):
        return False


def _is_bool(value: str) -> bool:
    """判断字符串是否为布尔值。"""
    return value.lower() in ("true", "false", "yes", "no", "是", "否", "1", "0")


def _parse_date_to_timestamp_ms(value: str) -> int | None:
    """尝试将日期字符串解析为毫秒时间戳，失败返回 None。"""
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(value.strip(), fmt)
            return int(dt.timestamp() * 1000)
        except ValueError:
            continue
    return None


def infer_field_type(values: list[str]) -> str:
    """
    根据一组样本值推断最佳的企微智能表格字段类型。

    Args:
        values: 该列的样本值列表（字符串形式）

    Returns:
        str: 企微 FieldType 枚举值
    """
    # 过滤空值
    non_empty = [v.strip() for v in values if v and v.strip()]
    if not non_empty:
        return FIELD_TYPE_TEXT

    # 采样（最多检查前 50 个非空值）
    samples = non_empty[:50]

    # 尝试各类型匹配（按优先级）
    type_scores = {
        FIELD_TYPE_URL: 0,
        FIELD_TYPE_EMAIL: 0,
        FIELD_TYPE_PHONE_NUMBER: 0,
        FIELD_TYPE_DATE_TIME: 0,
        FIELD_TYPE_NUMBER: 0,
        FIELD_TYPE_CHECKBOX: 0,
    }

    for val in samples:
        if _URL_PATTERN.match(val):
            type_scores[FIELD_TYPE_URL] += 1
        if _EMAIL_PATTERN.match(val):
            type_scores[FIELD_TYPE_EMAIL] += 1
        if _PHONE_PATTERN.match(val.replace(" ", "").replace("-", "")):
            type_scores[FIELD_TYPE_PHONE_NUMBER] += 1
        if any(p.match(val) for p in _DATE_PATTERNS):
            type_scores[FIELD_TYPE_DATE_TIME] += 1
        if _is_number(val):
            type_scores[FIELD_TYPE_NUMBER] += 1
        if _is_bool(val):
            type_scores[FIELD_TYPE_CHECKBOX] += 1

    # 使用 80% 阈值匹配
    threshold = len(samples) * 0.8
    for ftype, score in type_scores.items():
        if score >= threshold:
            return ftype

    return FIELD_TYPE_TEXT


def _convert_cell_value(value, field_type: str):
    """
    将原始值转换为企微智能表格 API 要求的格式。

    Args:
        value: 原始值
        field_type: 目标字段类型

    Returns:
        企微 API 格式的值
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return [{"type": "text", "text": ""}]

    str_val = str(value).strip()

    if field_type == FIELD_TYPE_NUMBER:
        try:
            return float(str_val)
        except (ValueError, TypeError):
            return [{"type": "text", "text": str_val}]

    elif field_type == FIELD_TYPE_CHECKBOX:
        return str_val.lower() in ("true", "yes", "是", "1")

    elif field_type == FIELD_TYPE_DATE_TIME:
        ts = _parse_date_to_timestamp_ms(str_val)
        if ts is not None:
            return str(ts)
        return [{"type": "text", "text": str_val}]

    elif field_type == FIELD_TYPE_URL:
        return [{"type": "url", "text": str_val, "link": str_val}]

    elif field_type == FIELD_TYPE_EMAIL:
        return str_val

    elif field_type == FIELD_TYPE_PHONE_NUMBER:
        return str_val

    else:  # FIELD_TYPE_TEXT
        return [{"type": "text", "text": str_val}]


# ── CSV 解析 ─────────────────────────────────────────────

def _parse_csv(file_path: Path) -> dict:
    """解析 CSV 文件。"""
    sheet_name = file_path.stem
    with open(file_path, "r", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        rows = list(reader)

    if not rows:
        return {}

    headers = [h.strip() for h in rows[0]]
    data_rows = []
    for row in rows[1:]:
        # 补齐缺失列
        padded = row + [""] * (len(headers) - len(row))
        data_rows.append(padded[: len(headers)])

    return {sheet_name: {"headers": headers, "rows": data_rows}}


# ── JSON 解析 ────────────────────────────────────────────

def _parse_json(file_path: Path) -> dict:
    """
    解析 JSON 文件。

    支持格式：
    1. 对象数组 [{"col1": "val1"}, ...] → 单表
    2. 嵌套对象 {"sheet1": [...], "sheet2": [...]} → 多子表
    """
    with open(file_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if isinstance(raw, list):
        # 对象数组 → 单表
        sheet_name = file_path.stem
        return _json_array_to_sheet(sheet_name, raw)

    elif isinstance(raw, dict):
        result = {}
        for key, val in raw.items():
            if isinstance(val, list):
                result.update(_json_array_to_sheet(key, val))
            else:
                logger.warning("JSON key '%s' 的值不是数组，已跳过", key)
        return result

    else:
        raise ValueError(f"不支持的 JSON 结构: {type(raw)}")


def _json_array_to_sheet(sheet_name: str, arr: list) -> dict:
    """将 JSON 对象数组转换为 sheet 数据结构。"""
    if not arr or not isinstance(arr[0], dict):
        return {}

    # 收集所有可能的 key 作为 headers
    headers = []
    seen = set()
    for item in arr:
        for key in item.keys():
            if key not in seen:
                headers.append(key)
                seen.add(key)

    rows = []
    for item in arr:
        row = [str(item.get(h, "")) for h in headers]
        rows.append(row)

    return {sheet_name: {"headers": headers, "rows": rows}}


# ── Excel 解析 ───────────────────────────────────────────

def _parse_excel(file_path: Path) -> dict:
    """解析 Excel 文件（每个 Sheet 对应一个子表）。"""
    try:
        import openpyxl
    except ImportError:
        raise ImportError("解析 Excel 文件需要安装 openpyxl: pip install openpyxl")

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    result = {}

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue

        headers = [str(h or f"列{i+1}").strip() for i, h in enumerate(rows[0])]
        data_rows = []
        for row in rows[1:]:
            padded = list(row) + [None] * (len(headers) - len(row))
            data_rows.append([str(v) if v is not None else "" for v in padded[: len(headers)]])

        result[sheet_name] = {"headers": headers, "rows": data_rows}

    wb.close()
    return result


# ── Markdown 解析 ────────────────────────────────────────

def _parse_markdown(file_path: Path) -> dict:
    """
    解析 Markdown 文件中的表格。
    按 ## 标题分段，每个包含表格的段落生成一个子表。
    """
    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    result = {}
    # 按二级标题分段
    sections = re.split(r"^##\s+(.+)$", content, flags=re.MULTILINE)

    if len(sections) <= 1:
        # 没有二级标题，尝试解析整个文件中的表格
        tables = _extract_md_tables(content)
        if tables:
            sheet_name = file_path.stem
            for i, table in enumerate(tables):
                name = sheet_name if i == 0 else f"{sheet_name}_{i+1}"
                result[name] = table
        return result

    # sections[0] 是第一个 ## 之前的内容，之后交替是标题和内容
    for i in range(1, len(sections), 2):
        title = sections[i].strip()
        body = sections[i + 1] if i + 1 < len(sections) else ""
        tables = _extract_md_tables(body)
        for j, table in enumerate(tables):
            name = title if j == 0 else f"{title}_{j+1}"
            result[name] = table

    return result


def _extract_md_tables(text: str) -> list[dict]:
    """从 Markdown 文本中提取所有表格。"""
    tables = []
    lines = text.strip().split("\n")
    i = 0

    while i < len(lines):
        line = lines[i].strip()
        # 检测表格开始：包含 | 的行，下一行是分隔行
        if (
            "|" in line
            and i + 1 < len(lines)
            and re.match(r"^[\s|:\-]+$", lines[i + 1].strip())
        ):
            # 解析 header
            headers = [
                cell.strip() for cell in line.strip("|").split("|")
            ]
            headers = [h for h in headers if h]
            i += 2  # 跳过分隔行

            rows = []
            while i < len(lines) and "|" in lines[i]:
                row_line = lines[i].strip()
                if re.match(r"^[\s|:\-]+$", row_line):
                    i += 1
                    continue
                cells = [
                    cell.strip() for cell in row_line.strip("|").split("|")
                ]
                cells = [c for c in cells if c or cells]
                # 补齐列数
                padded = cells + [""] * (len(headers) - len(cells))
                rows.append(padded[: len(headers)])
                i += 1

            if headers and rows:
                tables.append({"headers": headers, "rows": rows})
        else:
            i += 1

    return tables


# ── 统一入口 ─────────────────────────────────────────────

_PARSER_MAP = {
    ".csv": _parse_csv,
    ".json": _parse_json,
    ".xlsx": _parse_excel,
    ".xls": _parse_excel,
    ".md": _parse_markdown,
    ".markdown": _parse_markdown,
}


def load_data(file_path: str) -> dict:
    """
    加载并解析数据文件，返回统一格式。

    Args:
        file_path: 文件路径（支持 CSV、JSON、Excel、Markdown）

    Returns:
        dict: {
            "sheet_name": {
                "headers": ["列1", "列2", ...],
                "rows": [["值1", "值2", ...], ...],
            },
            ...
        }

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 不支持的文件格式
    """
    path = Path(file_path).resolve()

    if not path.exists():
        raise FileNotFoundError(f"数据文件不存在: {path}")

    suffix = path.suffix.lower()
    parser = _PARSER_MAP.get(suffix)
    if parser is None:
        supported = ", ".join(_PARSER_MAP.keys())
        raise ValueError(
            f"不支持的文件格式 '{suffix}'。支持的格式: {supported}"
        )

    logger.info("正在解析文件: %s (格式: %s)", path, suffix)
    data = parser(path)

    # 统计
    total_sheets = len(data)
    total_rows = sum(len(v["rows"]) for v in data.values())
    logger.info(
        "解析完成: %d 个子表, 共 %d 行数据", total_sheets, total_rows
    )

    return data


def infer_sheet_field_types(sheet_data: dict) -> list[dict]:
    """
    为一个子表的数据推断字段类型。

    Args:
        sheet_data: {"headers": [...], "rows": [...]}

    Returns:
        list[dict]: [{"field_title": "列名", "field_type": "FIELD_TYPE_XXX"}, ...]
    """
    headers = sheet_data["headers"]
    rows = sheet_data["rows"]

    fields = []
    for i, header in enumerate(headers):
        column_values = [row[i] for row in rows if i < len(row)]
        field_type = infer_field_type(column_values)
        fields.append({"field_title": header, "field_type": field_type})
        logger.debug("字段 '%s' 推断类型: %s", header, field_type)

    return fields


def format_records_for_api(
    sheet_data: dict,
    field_types: list[dict],
) -> list[dict]:
    """
    将解析后的数据格式化为企微智能表格 add_records API 所需的格式。

    Args:
        sheet_data: {"headers": [...], "rows": [...]}
        field_types: [{"field_title": "...", "field_type": "..."}, ...]

    Returns:
        list[dict]: 格式化后的记录列表
    """
    headers = sheet_data["headers"]
    rows = sheet_data["rows"]
    type_map = {ft["field_title"]: ft["field_type"] for ft in field_types}

    records = []
    for row in rows:
        values = {}
        for i, header in enumerate(headers):
            cell_val = row[i] if i < len(row) else ""
            field_type = type_map.get(header, FIELD_TYPE_TEXT)
            values[header] = _convert_cell_value(cell_val, field_type)
        records.append({"values": values})

    return records
