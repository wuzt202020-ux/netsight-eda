"""NetSight 图鉴命令行入口。"""

from __future__ import annotations

import argparse
import json
import platform
import sys

from netsight import __version__
from netsight.graph import SchematicGraph
from netsight.parser import parse_eprj3_project
from netsight.tools import SchematicToolSuite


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

    p_inspect = sub.add_parser("inspect", help="离线解析 .eprj3 / .esch2 工程并输出结构总览与规则检查")
    p_inspect.add_argument("target", help=".eprj3 工程目录、.eprj3 索引文件或单个 .esch2 文件路径")
    p_inspect.add_argument("--rules", action="store_true", help="同时运行确定性规则检查 (rule_checks)")

    p_tool = sub.add_parser("tool", help="对指定工程运行单个确定性只读审图工具")
    p_tool.add_argument("target", help=".eprj3 工程目录、.eprj3 索引文件或单个 .esch2 文件路径")
    p_tool.add_argument("tool_name", help="工具名（如 find_net、pin_net、trace_pin、list_floating、rule_checks）")
    p_tool.add_argument("--args", default="{}", help="JSON 格式工具入参，默认 '{}'")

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
                "parser": "ready (Phase 1)",
                "graph": "ready (Phase 1)",
                "tools": "ready (11 deterministic tools)",
                "bridge": "planned (Phase 2)",
                "agent": "planned (Phase 2)",
                "eval": "planned (Phase 3)",
            },
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "inspect":
        project = parse_eprj3_project(args.target)
        graph = SchematicGraph.from_project(project)
        out = graph.to_summary_dict()
        if args.rules:
            suite = SchematicToolSuite(graph)
            out["rule_checks"] = suite.rule_checks().to_dict()
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.command == "tool":
        try:
            tool_args = json.loads(args.args)
        except json.JSONDecodeError as exc:
            print(f"错误: --args 不是合法 JSON: {exc}", file=sys.stderr)
            return 2
        project = parse_eprj3_project(args.target)
        graph = SchematicGraph.from_project(project)
        suite = SchematicToolSuite(graph)
        res = suite.call(args.tool_name, tool_args)
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
        return 0 if res.ok else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
