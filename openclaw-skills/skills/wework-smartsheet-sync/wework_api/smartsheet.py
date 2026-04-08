"""
企业微信智能表格操作模块。
管理子表、字段和记录的增删改查。
"""

import logging
from wework_api.auth import call_wework_api
from config.settings import BATCH_SIZE

logger = logging.getLogger(__name__)


# ── 子表管理 ─────────────────────────────────────────────

def add_sheet(docid: str, title: str, index: int = 0) -> dict:
    """
    添加子表。

    API: POST /cgi-bin/wedoc/smartsheet/add_sheet

    Args:
        docid: 文档 ID
        title: 子表标题
        index: 子表下标位置

    Returns:
        dict: {"sheet_id": "...", "title": "...", "index": N}
    """
    payload = {
        "docid": docid,
        "properties": {"title": title, "index": index},
    }
    data = call_wework_api("/cgi-bin/wedoc/smartsheet/add_sheet", payload)
    props = data.get("properties", {})
    logger.info(
        "子表创建成功: sheet_id=%s, title=%s",
        props.get("sheet_id"),
        props.get("title"),
    )
    return props


def get_sheets(docid: str) -> list[dict]:
    """
    查询文档下所有子表。

    API: POST /cgi-bin/wedoc/smartsheet/get_sheet

    Args:
        docid: 文档 ID

    Returns:
        list[dict]: 子表列表
    """
    payload = {"docid": docid}
    data = call_wework_api("/cgi-bin/wedoc/smartsheet/get_sheet", payload)
    return data.get("sheet_list", [])


def delete_sheet(docid: str, sheet_id: str) -> dict:
    """
    删除子表。

    API: POST /cgi-bin/wedoc/smartsheet/delete_sheet

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID

    Returns:
        dict: API 返回结果
    """
    payload = {"docid": docid, "sheet_id": sheet_id}
    return call_wework_api("/cgi-bin/wedoc/smartsheet/delete_sheet", payload)


# ── 字段管理 ─────────────────────────────────────────────

def add_fields(docid: str, sheet_id: str, fields: list[dict]) -> list[dict]:
    """
    批量添加字段（列）。

    API: POST /cgi-bin/wedoc/smartsheet/add_fields
    单表最多 150 个字段。

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID
        fields: 字段定义列表
                [{"field_title": "名称", "field_type": "FIELD_TYPE_TEXT"}, ...]

    Returns:
        list[dict]: 创建后的字段信息（含 field_id）
    """
    payload = {
        "docid": docid,
        "sheet_id": sheet_id,
        "fields": fields,
    }
    data = call_wework_api("/cgi-bin/wedoc/smartsheet/add_fields", payload)
    created_fields = data.get("fields", [])
    logger.info(
        "成功添加 %d 个字段到子表 %s", len(created_fields), sheet_id
    )
    return created_fields


def get_fields(
    docid: str,
    sheet_id: str,
    offset: int = 0,
    limit: int = 1000,
) -> list[dict]:
    """
    查询子表字段。

    API: POST /cgi-bin/wedoc/smartsheet/get_fields

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID
        offset: 偏移量
        limit: 分页大小（最大 1000）

    Returns:
        list[dict]: 字段信息列表
    """
    payload = {
        "docid": docid,
        "sheet_id": sheet_id,
        "offset": offset,
        "limit": limit,
    }
    data = call_wework_api("/cgi-bin/wedoc/smartsheet/get_fields", payload)
    return data.get("fields", [])


def delete_fields(docid: str, sheet_id: str, field_ids: list[str]) -> dict:
    """
    删除字段。

    API: POST /cgi-bin/wedoc/smartsheet/delete_fields

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID
        field_ids: 要删除的字段 ID 列表

    Returns:
        dict: API 返回结果
    """
    payload = {
        "docid": docid,
        "sheet_id": sheet_id,
        "field_ids": field_ids,
    }
    return call_wework_api("/cgi-bin/wedoc/smartsheet/delete_fields", payload)


# ── 记录管理 ─────────────────────────────────────────────

def add_records(
    docid: str,
    sheet_id: str,
    records: list[dict],
    key_type: str = "CELL_VALUE_KEY_TYPE_FIELD_TITLE",
) -> list[str]:
    """
    批量添加记录（行），自动分批处理。

    API: POST /cgi-bin/wedoc/smartsheet/add_records
    单次建议 500 行内，本函数自动按 BATCH_SIZE 分批。

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID
        records: 记录列表，格式为 [{"values": {"字段名": 值}}, ...]
        key_type: key 类型（默认按字段标题）

    Returns:
        list[str]: 新创建的 record_id 列表
    """
    all_record_ids = []

    for i in range(0, len(records), BATCH_SIZE):
        batch = records[i: i + BATCH_SIZE]
        payload = {
            "docid": docid,
            "sheet_id": sheet_id,
            "key_type": key_type,
            "records": batch,
        }
        data = call_wework_api(
            "/cgi-bin/wedoc/smartsheet/add_records", payload
        )
        batch_ids = [r.get("record_id", "") for r in data.get("records", [])]
        all_record_ids.extend(batch_ids)
        logger.info(
            "添加记录: 批次 %d-%d / %d, 成功 %d 条",
            i + 1,
            min(i + BATCH_SIZE, len(records)),
            len(records),
            len(batch_ids),
        )

    return all_record_ids


def update_records(
    docid: str,
    sheet_id: str,
    records: list[dict],
    key_type: str = "CELL_VALUE_KEY_TYPE_FIELD_TITLE",
) -> None:
    """
    批量更新记录，自动分批处理。

    API: POST /cgi-bin/wedoc/smartsheet/update_records
    每条记录需包含 record_id。

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID
        records: [{"record_id": "xxx", "values": {...}}, ...]
        key_type: key 类型
    """
    for i in range(0, len(records), BATCH_SIZE):
        batch = records[i: i + BATCH_SIZE]
        payload = {
            "docid": docid,
            "sheet_id": sheet_id,
            "key_type": key_type,
            "records": batch,
        }
        call_wework_api("/cgi-bin/wedoc/smartsheet/update_records", payload)
        logger.info(
            "更新记录: 批次 %d-%d / %d",
            i + 1,
            min(i + BATCH_SIZE, len(records)),
            len(records),
        )


def delete_records(docid: str, sheet_id: str, record_ids: list[str]) -> None:
    """
    批量删除记录，自动分批处理。

    API: POST /cgi-bin/wedoc/smartsheet/delete_records

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID
        record_ids: 要删除的 record_id 列表
    """
    for i in range(0, len(record_ids), BATCH_SIZE):
        batch = record_ids[i: i + BATCH_SIZE]
        payload = {
            "docid": docid,
            "sheet_id": sheet_id,
            "record_ids": batch,
        }
        call_wework_api("/cgi-bin/wedoc/smartsheet/delete_records", payload)
        logger.info(
            "删除记录: 批次 %d-%d / %d",
            i + 1,
            min(i + BATCH_SIZE, len(record_ids)),
            len(record_ids),
        )


def get_records(
    docid: str,
    sheet_id: str,
    key_type: str = "CELL_VALUE_KEY_TYPE_FIELD_TITLE",
    offset: int = 0,
    limit: int = 1000,
) -> list[dict]:
    """
    查询记录（支持分页）。

    API: POST /cgi-bin/wedoc/smartsheet/get_records

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID
        key_type: key 类型
        offset: 偏移量
        limit: 分页大小（最大 1000）

    Returns:
        list[dict]: 记录列表
    """
    payload = {
        "docid": docid,
        "sheet_id": sheet_id,
        "key_type": key_type,
        "offset": offset,
        "limit": limit,
    }
    data = call_wework_api("/cgi-bin/wedoc/smartsheet/get_records", payload)
    return data.get("records", [])


def get_all_records(
    docid: str,
    sheet_id: str,
    key_type: str = "CELL_VALUE_KEY_TYPE_FIELD_TITLE",
) -> list[dict]:
    """
    获取子表中的全部记录（自动分页）。

    Args:
        docid: 文档 ID
        sheet_id: 子表 ID
        key_type: key 类型

    Returns:
        list[dict]: 全部记录列表
    """
    all_records = []
    offset = 0
    page_size = 1000

    while True:
        batch = get_records(docid, sheet_id, key_type, offset, page_size)
        if not batch:
            break
        all_records.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size

    logger.info("获取到 %d 条记录 (sheet_id=%s)", len(all_records), sheet_id)
    return all_records
