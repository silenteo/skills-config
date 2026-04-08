"""
同步状态管理模块。
持久化存储同步元数据（docid、sheet_id、数据指纹等），用于支持增量同步。
"""

import json
import hashlib
import logging
from pathlib import Path
from config.settings import SYNC_STATE_FILE

logger = logging.getLogger(__name__)


def _state_path() -> Path:
    return Path(SYNC_STATE_FILE)


def load_state() -> dict:
    """
    加载同步状态文件。

    Returns:
        dict: 同步状态，不存在时返回空字典
    """
    path = _state_path()
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            state = json.load(f)
        logger.debug("同步状态已加载: %s", path)
        return state
    except (json.JSONDecodeError, IOError) as e:
        logger.warning("同步状态文件损坏或无法读取: %s, 将视为首次同步", e)
        return {}


def save_state(state: dict) -> None:
    """
    保存同步状态到文件。

    Args:
        state: 完整的同步状态字典
    """
    path = _state_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    logger.debug("同步状态已保存: %s", path)


def compute_data_fingerprint(rows: list[list[str]]) -> str:
    """
    计算数据行的整体指纹（SHA-256 哈希）。

    Args:
        rows: 数据行列表

    Returns:
        str: SHA-256 哈希值
    """
    content = json.dumps(rows, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def compute_row_fingerprint(row: list[str]) -> str:
    """
    计算单行数据的指纹。

    Args:
        row: 单行数据

    Returns:
        str: SHA-256 哈希值
    """
    content = json.dumps(row, ensure_ascii=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def get_sync_entry(state: dict, doc_name: str, sheet_name: str) -> dict | None:
    """
    获取指定文档+子表的同步条目。

    Args:
        state: 同步状态
        doc_name: 文档名称
        sheet_name: 子表名称

    Returns:
        dict | None: 同步条目，不存在返回 None
    """
    docs = state.get("documents", {})
    doc_entry = docs.get(doc_name)
    if not doc_entry:
        return None
    sheets = doc_entry.get("sheets", {})
    return sheets.get(sheet_name)


def update_sync_entry(
    state: dict,
    doc_name: str,
    docid: str,
    doc_url: str,
    sheet_name: str,
    sheet_id: str,
    rows: list[list[str]],
    record_ids: list[str],
    field_types: list[dict],
) -> dict:
    """
    更新同步状态中的条目。

    Args:
        state: 当前同步状态
        doc_name: 文档名称
        docid: 文档 ID
        doc_url: 文档 URL
        sheet_name: 子表名称
        sheet_id: 子表 ID
        rows: 当前数据行
        record_ids: 记录 ID 列表
        field_types: 字段类型定义

    Returns:
        dict: 更新后的同步状态
    """
    if "documents" not in state:
        state["documents"] = {}

    if doc_name not in state["documents"]:
        state["documents"][doc_name] = {
            "docid": docid,
            "url": doc_url,
            "sheets": {},
        }

    doc_entry = state["documents"][doc_name]
    doc_entry["docid"] = docid
    doc_entry["url"] = doc_url

    # 为每一行记录指纹和 record_id
    row_entries = []
    for i, row in enumerate(rows):
        rid = record_ids[i] if i < len(record_ids) else ""
        row_entries.append({
            "record_id": rid,
            "fingerprint": compute_row_fingerprint(row),
        })

    doc_entry["sheets"][sheet_name] = {
        "sheet_id": sheet_id,
        "data_fingerprint": compute_data_fingerprint(rows),
        "row_count": len(rows),
        "rows": row_entries,
        "field_types": field_types,
    }

    return state
