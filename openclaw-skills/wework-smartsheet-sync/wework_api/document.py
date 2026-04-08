"""
企业微信文档管理模块。
负责智能表格文档的新建、权限设置等操作。
"""

import logging
from wework_api.auth import call_wework_api

logger = logging.getLogger(__name__)


def create_smartsheet_doc(
    doc_name: str,
    admin_users: list[str] | None = None,
    spaceid: str = "",
    fatherid: str = "",
) -> dict:
    """
    新建智能表格文档（doc_type=10）。

    API 文档: https://developer.work.weixin.qq.com/document/path/97460
    POST /cgi-bin/wedoc/create_doc

    Args:
        doc_name: 文档名称（最多 255 个字符）
        admin_users: 文档管理员 userid 列表
        spaceid: 空间 ID（可选）
        fatherid: 父目录 ID（可选）

    Returns:
        dict: {"url": "文档链接", "docid": "文档ID"}
    """
    payload = {
        "doc_type": 10,  # 智能表格
        "doc_name": doc_name,
    }

    if admin_users:
        payload["admin_users"] = admin_users
    if spaceid:
        payload["spaceid"] = spaceid
        payload["fatherid"] = fatherid or spaceid

    data = call_wework_api("/cgi-bin/wedoc/create_doc", payload)

    result = {"url": data.get("url", ""), "docid": data.get("docid", "")}
    logger.info(
        "智能表格文档创建成功: docid=%s, url=%s", result["docid"], result["url"]
    )
    return result


def setup_doc_permissions(docid: str, admin_userid: str) -> None:
    """
    设置文档权限：
    1. 企业内部成员默认只读（auth=1）
    2. 禁止外部访问
    3. 将指定用户设为管理员（auth=7）

    Args:
        docid: 文档 ID
        admin_userid: 管理员的 userid
    """
    # ── 步骤1：设置企业内部默认只读，禁止外部访问 ──
    join_rule_payload = {
        "docid": docid,
        "enable_corp_internal": True,
        "corp_internal_auth": 1,  # 只读
        "enable_corp_external": False,  # 禁止外部
        "corp_internal_approve_only_by_admin": True,
        "corp_external_approve_only_by_admin": True,
        "ban_share_external": True,  # 禁止分享到外部
    }
    call_wework_api("/cgi-bin/wedoc/mod_doc_join_rule", join_rule_payload)
    logger.info("文档 %s 查看规则已设置：企业内部只读，禁止外部访问", docid)

    # ── 步骤2：将指定用户设为管理员（auth=7） ──
    member_payload = {
        "docid": docid,
        "update_file_member_list": [
            {
                "type": 1,  # type=1 表示用户
                "auth": 7,  # auth=7 表示管理员
                "userid": admin_userid,
            }
        ],
    }
    call_wework_api("/cgi-bin/wedoc/mod_doc_member", member_payload)
    logger.info("文档 %s 管理员已设置为: %s", docid, admin_userid)


def get_doc_base_info(docid: str) -> dict:
    """
    获取文档基础信息。

    API 文档: https://developer.work.weixin.qq.com/document/path/97734
    POST /cgi-bin/wedoc/get_doc_base_info

    Args:
        docid: 文档 ID

    Returns:
        dict: 文档基础信息
    """
    payload = {"docid": docid}
    return call_wework_api("/cgi-bin/wedoc/get_doc_base_info", payload)


def rename_doc(docid: str, new_name: str) -> dict:
    """
    重命名文档。

    API 文档: https://developer.work.weixin.qq.com/document/path/97736
    POST /cgi-bin/wedoc/rename_doc

    Args:
        docid: 文档 ID
        new_name: 新文档名称

    Returns:
        dict: API 返回结果
    """
    payload = {"docid": docid, "new_name": new_name}
    return call_wework_api("/cgi-bin/wedoc/rename_doc", payload)
