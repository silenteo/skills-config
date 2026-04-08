"""
企业微信 Access Token 获取与自动缓存刷新模块。

access_token 有效期为 7200 秒（2 小时），本模块在内存中缓存 token，
并在过期前自动刷新，同时处理 token 失效的错误码。
"""

import time
import logging
import requests
from config.settings import WEWORK_API_BASE, WEWORK_CORP_ID, WEWORK_CORP_SECRET

logger = logging.getLogger(__name__)

# ── Token 缓存 ───────────────────────────────────────────
_token_cache = {
    "access_token": None,
    "expires_at": 0,  # Unix 时间戳
}

# Token 提前刷新的缓冲时间（秒），防止临界过期
_REFRESH_BUFFER = 300  # 5 分钟


def _fetch_access_token() -> str:
    """
    从企业微信 API 获取新的 access_token。

    API 文档: https://developer.work.weixin.qq.com/document/path/91039
    GET https://qyapi.weixin.qq.com/cgi-bin/gettoken?corpid=ID&corpsecret=SECRET

    Returns:
        str: 有效的 access_token

    Raises:
        RuntimeError: API 返回错误时抛出
    """
    url = f"{WEWORK_API_BASE}/cgi-bin/gettoken"
    params = {
        "corpid": WEWORK_CORP_ID,
        "corpsecret": WEWORK_CORP_SECRET,
    }

    logger.info("正在获取企业微信 access_token ...")
    resp = requests.get(url, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    errcode = data.get("errcode", 0)
    if errcode != 0:
        errmsg = data.get("errmsg", "未知错误")
        raise RuntimeError(
            f"获取 access_token 失败: errcode={errcode}, errmsg={errmsg}"
        )

    token = data["access_token"]
    expires_in = data.get("expires_in", 7200)

    # 更新缓存
    _token_cache["access_token"] = token
    _token_cache["expires_at"] = time.time() + expires_in

    logger.info(
        "access_token 获取成功，有效期 %d 秒（将在 %d 秒后提前刷新）",
        expires_in,
        expires_in - _REFRESH_BUFFER,
    )
    return token


def get_access_token() -> str:
    """
    获取有效的 access_token（自动缓存，过期自动刷新）。

    Returns:
        str: 有效的 access_token
    """
    if (
        _token_cache["access_token"]
        and time.time() < _token_cache["expires_at"] - _REFRESH_BUFFER
    ):
        return _token_cache["access_token"]

    return _fetch_access_token()


def invalidate_token():
    """
    主动使当前缓存的 token 失效。
    当 API 调用返回 token 相关错误码（40001/40014/42001）时调用。
    """
    logger.warning("access_token 已被标记为失效，下次调用将自动刷新。")
    _token_cache["access_token"] = None
    _token_cache["expires_at"] = 0


# ── 带自动重试的 API 调用工具 ─────────────────────────────
# Token 失效相关的错误码
_TOKEN_ERROR_CODES = {40001, 40014, 42001}


def call_wework_api(
    endpoint: str,
    payload: dict,
    method: str = "POST",
    max_retries: int = 3,
) -> dict:
    """
    调用企业微信 API 的通用方法，内置 token 自动注入和失效重试。

    Args:
        endpoint: API 路径，如 '/cgi-bin/wedoc/create_doc'
        payload: 请求体（JSON）
        method: HTTP 方法（默认 POST）
        max_retries: 最大重试次数（默认 3）

    Returns:
        dict: API 返回的 JSON 数据

    Raises:
        RuntimeError: 超过重试次数后仍失败
    """
    url = f"{WEWORK_API_BASE}{endpoint}"

    for attempt in range(1, max_retries + 1):
        token = get_access_token()
        params = {"access_token": token}

        try:
            if method.upper() == "POST":
                resp = requests.post(url, json=payload, params=params, timeout=30)
            else:
                resp = requests.get(url, params={**params, **payload}, timeout=30)

            resp.raise_for_status()
            data = resp.json()

            errcode = data.get("errcode", 0)

            # Token 失效 → 刷新后重试
            if errcode in _TOKEN_ERROR_CODES:
                logger.warning(
                    "API 返回 token 错误 (errcode=%d)，正在刷新 token ... (尝试 %d/%d)",
                    errcode,
                    attempt,
                    max_retries,
                )
                invalidate_token()
                continue

            # 其他错误
            if errcode != 0:
                errmsg = data.get("errmsg", "未知错误")
                raise RuntimeError(
                    f"企业微信 API 错误: endpoint={endpoint}, "
                    f"errcode={errcode}, errmsg={errmsg}"
                )

            return data

        except requests.RequestException as e:
            logger.error(
                "网络请求失败: %s (尝试 %d/%d)", str(e), attempt, max_retries
            )
            if attempt == max_retries:
                raise RuntimeError(f"API 请求失败（已重试 {max_retries} 次）: {e}")
            time.sleep(2 ** attempt)  # 指数退避

    raise RuntimeError(f"API 调用失败，已达到最大重试次数 {max_retries}")
