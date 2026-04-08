"""
同步引擎模块。
负责全量同步与增量同步的核心逻辑，包括变化检测和差异处理。
"""

import logging
from data_parser.parser import (
    load_data,
    infer_sheet_field_types,
    format_records_for_api,
)
from wework_api.user import get_userid_by_phone
from wework_api.document import create_smartsheet_doc, setup_doc_permissions
from wework_api.smartsheet import (
    add_sheet,
    get_sheets,
    add_fields,
    get_fields,
    delete_fields,
    add_records,
    update_records,
    delete_records,
    delete_sheet,
)
from sync.state import (
    load_state,
    save_state,
    compute_data_fingerprint,
    compute_row_fingerprint,
    get_sync_entry,
    update_sync_entry,
)

logger = logging.getLogger(__name__)


class SyncEngine:
    """
    数据同步引擎。
    支持全量同步（首次）和增量同步（后续变化检测）。
    """

    def __init__(self, admin_phone: str = ""):
        self.admin_phone = admin_phone
        self.admin_userid = ""
        self.state = load_state()

    def _ensure_admin_userid(self) -> str:
        """确保获取了管理员 UserID。"""
        if not self.admin_userid:
            if not self.admin_phone:
                from config.settings import WEWORK_ADMIN_PHONE

                self.admin_phone = WEWORK_ADMIN_PHONE
            if not self.admin_phone:
                raise ValueError(
                    "未指定管理员手机号。请通过 --admin-phone 参数或 "
                    "WEWORK_ADMIN_PHONE 环境变量配置。"
                )
            self.admin_userid = get_userid_by_phone(self.admin_phone)
        return self.admin_userid

    def sync_file(
        self,
        file_path: str,
        doc_name: str,
        force_full: bool = False,
    ) -> dict:
        """
        同步单个文件到企微智能表格。

        Args:
            file_path: 数据文件路径
            doc_name: 智能表格文档名称
            force_full: 是否强制全量同步

        Returns:
            dict: {"docid": "...", "url": "...", "sheets_synced": N}
        """
        # ── 解析数据 ──
        data = load_data(file_path)
        if not data:
            raise ValueError(f"文件 {file_path} 解析后无有效数据")

        # ── 检查是否已有同步记录 ──
        doc_entry = self.state.get("documents", {}).get(doc_name)

        if doc_entry and not force_full:
            return self._incremental_sync(doc_name, doc_entry, data)
        else:
            return self._full_sync(doc_name, data)

    def sync_files(
        self,
        file_paths: list[str],
        doc_name: str,
        force_full: bool = False,
    ) -> dict:
        """
        同步多个文件到同一智能表格文档的不同子表。

        Args:
            file_paths: 数据文件路径列表
            doc_name: 智能表格文档名称
            force_full: 是否强制全量同步

        Returns:
            dict: {"docid": "...", "url": "...", "sheets_synced": N}
        """
        # 合并所有文件的数据
        merged_data = {}
        for fp in file_paths:
            data = load_data(fp)
            for sheet_name, sheet_data in data.items():
                # 处理重名
                final_name = sheet_name
                counter = 1
                while final_name in merged_data:
                    final_name = f"{sheet_name}_{counter}"
                    counter += 1
                merged_data[final_name] = sheet_data

        if not merged_data:
            raise ValueError("所有文件解析后均无有效数据")

        doc_entry = self.state.get("documents", {}).get(doc_name)

        if doc_entry and not force_full:
            return self._incremental_sync(doc_name, doc_entry, merged_data)
        else:
            return self._full_sync(doc_name, merged_data)

    # ── 全量同步 ─────────────────────────────────────────

    def _full_sync(self, doc_name: str, data: dict) -> dict:
        """
        执行全量同步：创建文档 → 创建子表 → 添加字段 → 添加记录 → 设置权限。
        """
        logger.info("═══ 开始全量同步: %s ═══", doc_name)

        # 1. 获取管理员 UserID
        admin_userid = self._ensure_admin_userid()
        logger.info("管理员 UserID: %s", admin_userid)

        # 2. 创建智能表格文档
        doc_result = create_smartsheet_doc(
            doc_name=doc_name,
            admin_users=[admin_userid],
        )
        docid = doc_result["docid"]
        doc_url = doc_result["url"]
        logger.info("文档创建成功: docid=%s", docid)

        # 3. 删除默认子表（新建文档自带一个空子表）
        try:
            existing_sheets = get_sheets(docid)
            for s in existing_sheets:
                if s.get("sheet_id"):
                    delete_sheet(docid, s["sheet_id"])
                    logger.debug("已删除默认子表: %s", s.get("sheet_id"))
        except Exception as e:
            logger.warning("清理默认子表时出错（可忽略）: %s", e)

        # 4. 为每个数据集创建子表并填充数据
        sheets_synced = 0
        for idx, (sheet_name, sheet_data) in enumerate(data.items()):
            logger.info("── 同步子表 [%d]: %s ──", idx + 1, sheet_name)
            self._create_and_fill_sheet(
                docid, doc_url, doc_name, sheet_name, sheet_data, idx
            )
            sheets_synced += 1

        # 5. 设置文档权限
        setup_doc_permissions(docid, admin_userid)
        logger.info("文档权限设置完成")

        # 6. 保存同步状态
        save_state(self.state)

        logger.info(
            "═══ 全量同步完成: %s, 共 %d 个子表 ═══", doc_name, sheets_synced
        )
        return {"docid": docid, "url": doc_url, "sheets_synced": sheets_synced}

    def _create_and_fill_sheet(
        self,
        docid: str,
        doc_url: str,
        doc_name: str,
        sheet_name: str,
        sheet_data: dict,
        index: int,
    ) -> None:
        """创建子表并填充字段和记录。"""
        headers = sheet_data["headers"]
        rows = sheet_data["rows"]

        # 创建子表
        sheet_props = add_sheet(docid, sheet_name, index)
        sheet_id = sheet_props["sheet_id"]

        # 推断字段类型
        field_types = infer_sheet_field_types(sheet_data)
        logger.info(
            "字段类型推断完成: %s",
            ", ".join(f"{ft['field_title']}({ft['field_type']})" for ft in field_types),
        )

        # 添加字段
        # 企微新建子表时会自动创建一个默认字段"智能表列"，需要在添加完所有字段后删除它
        if field_types:
            # 查询现有字段（含默认的"智能表列"）
            existing_fields = get_fields(docid, sheet_id)
            existing_titles = {f.get("field_title") for f in existing_fields}

            # 只添加不存在的字段
            new_fields = [
                ft for ft in field_types if ft["field_title"] not in existing_titles
            ]
            if new_fields:
                add_fields(docid, sheet_id, new_fields)

            # 删除默认的"智能表列"字段（如果它不在我们的数据列中）
            data_titles = {ft["field_title"] for ft in field_types}
            default_fields_to_delete = [
                f["field_id"]
                for f in existing_fields
                if f.get("field_title") not in data_titles and f.get("field_id")
            ]
            if default_fields_to_delete:
                delete_fields(docid, sheet_id, default_fields_to_delete)
                logger.info(
                    "已删除 %d 个默认字段（如'智能表列'）", len(default_fields_to_delete)
                )

        # 格式化并添加记录
        records = format_records_for_api(sheet_data, field_types)
        if records:
            record_ids = add_records(docid, sheet_id, records)
        else:
            record_ids = []

        logger.info(
            "子表 '%s' 填充完成: %d 个字段, %d 行记录",
            sheet_name,
            len(headers),
            len(rows),
        )

        # 更新同步状态
        self.state = update_sync_entry(
            state=self.state,
            doc_name=doc_name,
            docid=docid,
            doc_url=doc_url,
            sheet_name=sheet_name,
            sheet_id=sheet_id,
            rows=rows,
            record_ids=record_ids,
            field_types=field_types,
        )

    # ── 增量同步 ─────────────────────────────────────────

    def _incremental_sync(
        self, doc_name: str, doc_entry: dict, data: dict
    ) -> dict:
        """
        执行增量同步：检测变化 → 更新/新增/删除行。
        """
        docid = doc_entry["docid"]
        doc_url = doc_entry.get("url", "")
        logger.info("═══ 开始增量同步: %s (docid=%s) ═══", doc_name, docid)

        sheets_synced = 0

        for sheet_name, sheet_data in data.items():
            sync_entry = get_sync_entry(self.state, doc_name, sheet_name)

            if sync_entry is None:
                # 新子表 → 创建并全量填充
                logger.info("发现新子表 '%s'，将创建并全量填充", sheet_name)
                existing_sheets = get_sheets(docid)
                index = len(existing_sheets)
                self._create_and_fill_sheet(
                    docid, doc_url, doc_name, sheet_name, sheet_data, index
                )
                sheets_synced += 1
                continue

            # 检查数据是否有变化
            current_fingerprint = compute_data_fingerprint(sheet_data["rows"])
            stored_fingerprint = sync_entry.get("data_fingerprint", "")

            if current_fingerprint == stored_fingerprint:
                logger.info("子表 '%s' 数据无变化，跳过", sheet_name)
                continue

            # 有变化 → 差异同步
            logger.info("子表 '%s' 检测到数据变化，开始差异同步", sheet_name)
            self._diff_sync_sheet(
                docid, doc_url, doc_name, sheet_name, sheet_data, sync_entry
            )
            sheets_synced += 1

        # 保存同步状态
        save_state(self.state)

        logger.info(
            "═══ 增量同步完成: %s, 更新了 %d 个子表 ═══", doc_name, sheets_synced
        )
        return {"docid": docid, "url": doc_url, "sheets_synced": sheets_synced}

    def _diff_sync_sheet(
        self,
        docid: str,
        doc_url: str,
        doc_name: str,
        sheet_name: str,
        sheet_data: dict,
        sync_entry: dict,
    ) -> None:
        """
        对单个子表执行差异同步。

        策略：
        - 对比每行指纹，找出新增行、修改行和删除行
        - 新增行 → add_records
        - 修改行 → update_records
        - 删除行 → delete_records
        """
        sheet_id = sync_entry["sheet_id"]
        stored_rows = sync_entry.get("rows", [])
        field_types = sync_entry.get("field_types", [])

        current_rows = sheet_data["rows"]

        # 建立旧数据指纹 → record_id 映射
        old_fp_map = {}
        for entry in stored_rows:
            fp = entry.get("fingerprint", "")
            rid = entry.get("record_id", "")
            if fp and rid:
                old_fp_map[fp] = rid

        # 计算当前每行的指纹
        new_fps = [compute_row_fingerprint(row) for row in current_rows]

        # 分类
        rows_to_add = []       # (index, row)
        rows_to_update = []    # (record_id, row)  - 按位置匹配更新
        record_ids_to_keep = set()

        for i, (row, fp) in enumerate(zip(current_rows, new_fps)):
            if fp in old_fp_map:
                # 行未变化，保留
                record_ids_to_keep.add(old_fp_map[fp])
            elif i < len(stored_rows) and stored_rows[i].get("record_id"):
                # 同位置行发生了变化 → 更新
                rid = stored_rows[i]["record_id"]
                rows_to_update.append((rid, row))
                record_ids_to_keep.add(rid)
            else:
                # 新增行
                rows_to_add.append((i, row))

        # 找出被删除的行
        all_old_rids = {e.get("record_id") for e in stored_rows if e.get("record_id")}
        rids_to_delete = list(all_old_rids - record_ids_to_keep)

        # 重新推断字段类型（如果需要的话，使用上次的字段类型）
        if not field_types:
            field_types = infer_sheet_field_types(sheet_data)

        # 执行更新
        if rows_to_update:
            logger.info("更新 %d 行", len(rows_to_update))
            update_recs = []
            for rid, row in rows_to_update:
                values = {}
                for j, header in enumerate(sheet_data["headers"]):
                    cell_val = row[j] if j < len(row) else ""
                    ft = field_types[j]["field_type"] if j < len(field_types) else "FIELD_TYPE_TEXT"
                    from data_parser.parser import _convert_cell_value
                    values[header] = _convert_cell_value(cell_val, ft)
                update_recs.append({"record_id": rid, "values": values})
            update_records(docid, sheet_id, update_recs)

        if rids_to_delete:
            logger.info("删除 %d 行", len(rids_to_delete))
            delete_records(docid, sheet_id, rids_to_delete)

        if rows_to_add:
            logger.info("新增 %d 行", len(rows_to_add))
            new_records = format_records_for_api(
                {"headers": sheet_data["headers"], "rows": [r for _, r in rows_to_add]},
                field_types,
            )
            new_rids = add_records(docid, sheet_id, new_records)
        else:
            new_rids = []

        # 重建完整的 record_id 列表
        # 保持顺序：未变+已更新的按原位置，新增的追加
        final_record_ids = []
        new_rid_idx = 0
        for i, row in enumerate(current_rows):
            fp = new_fps[i]
            if fp in old_fp_map:
                final_record_ids.append(old_fp_map[fp])
            elif i < len(stored_rows) and stored_rows[i].get("record_id"):
                final_record_ids.append(stored_rows[i]["record_id"])
            else:
                if new_rid_idx < len(new_rids):
                    final_record_ids.append(new_rids[new_rid_idx])
                    new_rid_idx += 1
                else:
                    final_record_ids.append("")

        # 更新同步状态
        self.state = update_sync_entry(
            state=self.state,
            doc_name=doc_name,
            docid=docid,
            doc_url=doc_url,
            sheet_name=sheet_name,
            sheet_id=sheet_id,
            rows=current_rows,
            record_ids=final_record_ids,
            field_types=field_types,
        )

        logger.info(
            "子表 '%s' 差异同步完成: 新增=%d, 更新=%d, 删除=%d",
            sheet_name,
            len(rows_to_add),
            len(rows_to_update),
            len(rids_to_delete),
        )
