"""NetSight 图鉴命令行入口（Phase 0 骨架，后续逐步接入各子命令）。"""

from __future__ import annotations

import argparse
import json
import platform
import sys

from netsight import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="netsight",
        description="NetSight 图鉴：面向嘉立创EDA专业版的可溯源原理图审图与问答智能体",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"netsight-eda {__version__}",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("info", help="输出当前 NetSight 运行环境与模块状态")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "info":
        payload = {
            "name": "NetSight 图鉴 (netsight-eda)",
            "version": __version__,
            "python": platform.python_version(),
            "platform": sys.platform,
            "modules": {
                "parser": "planned (Phase 1)",
                "graph": "planned (Phase 1)",
                "tools": "planned (Phase 1)",
                "bridge": "planned (Phase 2)",
                "agent": "planned (Phase 2)",
                "eval": "planned (Phase 3)",
            },
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
