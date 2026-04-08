"""
配置管理模块
从环境变量或 .env 文件安全加载企业微信凭据和配置项。
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# 加载 .env 文件（优先从 wework_skill 目录加载）
_env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_env_path)


def _require_env(key: str) -> str:
    """获取必需的环境变量，缺失时抛出明确错误。"""
    value = os.getenv(key)
    if not value:
        raise EnvironmentError(
            f"缺少必需的环境变量 '{key}'。"
            f"请在 .env 文件或系统环境变量中配置。"
            f"参考 .env.example 模板。"
        )
    return value


# ── 企业微信凭据 ──────────────────────────────────────────
WEWORK_CORP_ID: str = _require_env("WEWORK_CORP_ID")
WEWORK_CORP_SECRET: str = _require_env("WEWORK_CORP_SECRET")
WEWORK_ADMIN_PHONE: str = os.getenv("WEWORK_ADMIN_PHONE", "")

# ── API 基础配置 ─────────────────────────────────────────
WEWORK_API_BASE = "https://qyapi.weixin.qq.com"

# ── 同步配置 ─────────────────────────────────────────────
# 每批写入记录的最大行数（企微建议 500 行以内）
BATCH_SIZE: int = int(os.getenv("WEWORK_BATCH_SIZE", "500"))

# 同步状态文件路径
SYNC_STATE_FILE: str = os.getenv(
    "WEWORK_SYNC_STATE_FILE",
    str(Path(__file__).resolve().parent.parent / ".sync_state.json"),
)

# API 调用重试次数
MAX_RETRIES: int = int(os.getenv("WEWORK_MAX_RETRIES", "3"))
