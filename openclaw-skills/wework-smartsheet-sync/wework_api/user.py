"""
企业微信用户查询模块。
通过手机号获取员工的 UserID。
"""

import logging
from wework_api.auth import call_wework_api

logger = logging.getLogger(__name__)


def get_userid_by_phone(phone: str) -> str:
    """
    通过手机号获取企业微信员工的 UserID。

    API 文档: https://developer.work.weixin.qq.com/document/path/95402
    POST /cgi-bin/user/getuserid

    Args:
        phone: 员工手机号（需与企业微信通讯录中的手机号一致）

    Returns:
        str: 员工的 userid

    Raises:
        RuntimeError: 查询失败或手机号未找到对应用户
    """
    if not phone:
        raise ValueError("手机号不能为空")

    payload = {"mobile": phone}
    data = call_wework_api("/cgi-bin/user/getuserid", payload)

    userid = data.get("userid")
    if not userid:
        raise RuntimeError(f"通过手机号 {phone} 未找到对应的企业微信用户")

    logger.info("通过手机号 %s 获取到 UserID: %s", phone, userid)
    return userid
