#!/usr/bin/env python3
"""
企业微信智能表格数据同步 - 主入口脚本

将本地数据文件（CSV/JSON/Excel/Markdown）同步到企业微信智能表格。
支持全量同步（首次）和增量同步（后续变化检测）。

用法:
    # 同步单个文件
    python sync_to_smartsheet.py --file data.csv --doc-name "我的数据表"

    # 同步多个文件到同一文档的不同子表
    python sync_to_smartsheet.py --files data1.csv data2.json --doc-name "汇总表"

    # 指定管理员手机号
    python sync_to_smartsheet.py --file data.csv --doc-name "报表" --admin-phone 13800138000

    # 强制全量重新同步
    python sync_to_smartsheet.py --file data.csv --doc-name "报表" --full-sync
"""

import sys
import os
import argparse
import logging
from pathlib import Path

# 确保项目根目录在 sys.path 中
_project_root = Path(__file__).resolve().parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))


def setup_logging(verbose: bool = False) -> None:
    """配置日志输出。"""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        description="将数据文件同步到企业微信智能表格",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s --file sales.csv --doc-name "销售报表"
  %(prog)s --files q1.csv q2.csv --doc-name "季度汇总"
  %(prog)s --file data.xlsx --doc-name "数据表" --admin-phone 13800138000
  %(prog)s --file data.csv --doc-name "报表" --full-sync
        """,
    )

    # 数据源（二选一）
    source_group = parser.add_mutually_exclusive_group(required=True)
    source_group.add_argument(
        "--file",
        type=str,
        help="单个数据文件路径（CSV/JSON/Excel/Markdown）",
    )
    source_group.add_argument(
        "--files",
        type=str,
        nargs="+",
        help="多个数据文件路径（每个文件生成独立子表）",
    )

    # 文档配置
    parser.add_argument(
        "--doc-name",
        type=str,
        required=True,
        help="智能表格文档名称",
    )
    parser.add_argument(
        "--admin-phone",
        type=str,
        default="",
        help="文档管理员手机号（覆盖 .env 配置）",
    )

    # 同步模式
    parser.add_argument(
        "--full-sync",
        action="store_true",
        default=False,
        help="强制全量重新同步（忽略增量状态）",
    )

    # 调试
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        default=False,
        help="输出详细调试日志",
    )

    return parser.parse_args()


def main() -> int:
    """主函数。"""
    args = parse_args()
    setup_logging(args.verbose)
    logger = logging.getLogger("sync_to_smartsheet")

    try:
        # 导入引擎（延迟导入，确保 logging 先配置好）
        from sync.engine import SyncEngine

        engine = SyncEngine(admin_phone=args.admin_phone)

        if args.file:
            # 单文件同步
            file_path = os.path.abspath(args.file)
            if not os.path.exists(file_path):
                logger.error("文件不存在: %s", file_path)
                return 1

            logger.info("准备同步: %s → %s", file_path, args.doc_name)
            result = engine.sync_file(
                file_path=file_path,
                doc_name=args.doc_name,
                force_full=args.full_sync,
            )
        else:
            # 多文件同步
            file_paths = []
            for fp in args.files:
                abs_path = os.path.abspath(fp)
                if not os.path.exists(abs_path):
                    logger.error("文件不存在: %s", abs_path)
                    return 1
                file_paths.append(abs_path)

            logger.info(
                "准备同步 %d 个文件 → %s", len(file_paths), args.doc_name
            )
            result = engine.sync_files(
                file_paths=file_paths,
                doc_name=args.doc_name,
                force_full=args.full_sync,
            )

        # 输出结果
        logger.info("╔══════════════════════════════════════╗")
        logger.info("║         同步完成                      ║")
        logger.info("╚══════════════════════════════════════╝")
        logger.info("文档 ID:   %s", result.get("docid", "N/A"))
        logger.info("文档链接:  %s", result.get("url", "N/A"))
        logger.info("同步子表:  %d 个", result.get("sheets_synced", 0))

        return 0

    except EnvironmentError as e:
        logger.error("配置错误: %s", e)
        logger.error("请检查 .env 文件或环境变量配置。参考 .env.example")
        return 2

    except ValueError as e:
        logger.error("数据错误: %s", e)
        return 3

    except RuntimeError as e:
        logger.error("API 错误: %s", e)
        return 4

    except KeyboardInterrupt:
        logger.info("用户中断操作")
        return 130

    except Exception as e:
        logger.exception("未预期的错误: %s", e)
        return 99


if __name__ == "__main__":
    sys.exit(main())
