"""NetSight 图鉴命令行入口。"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

from netsight import __version__
from netsight.agent import OpenAICompatAdapter, ProviderConfig, SchematicReviewAgent
from netsight.bridge import LcedaBridge
from netsight.graph import SchematicGraph
from netsight.parser import parse_eprj3_project
from netsight.tools import SchematicToolSuite, get_openai_tool_schemas


def _load_provider(provider_id: str, providers_file: str | None) -> ProviderConfig:
    if providers_file:
        p = Path(providers_file).expanduser().resolve()
        data = json.loads(p.read_text(encoding="utf-8"))
        for item in data.get("providers", []):
            if item.get("id") == provider_id:
                raw_temp = item.get("temperature", 0.0)
                return ProviderConfig(
                    id=item["id"],
                    vendor=item["vendor"],
                    model=item["model"],
                    base_url=item["base_url"],
                    api_key_env=item.get("api_key_env", ""),
                    adapter=item.get("adapter", "openai_compat"),
                    model_version=item.get("model_version", item["model"]),
                    temperature=None if raw_temp is None else float(raw_temp),
                    max_tokens=int(item.get("max_tokens", 2048)),
                    retries=int(item.get("retries", 4)),
                )
        raise ValueError(f"在 {providers_file} 中未找到 provider id={provider_id}")
    if provider_id == "deepseek":
        return ProviderConfig.deepseek_default()
    raise ValueError(f"未提供 --providers 文件时仅支持默认 provider 'deepseek'，收到: {provider_id}")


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
    sub.add_parser("tools", help="列出全部 11 个确定性审图工具与参数说明")

    p_inspect = sub.add_parser("inspect", help="离线解析 .eprj3 / .esch2 工程并输出结构总览与规则检查")
    p_inspect.add_argument("target", help=".eprj3 工程目录、.eprj3 索引文件或单个 .esch2 文件路径")
    p_inspect.add_argument("--rules", action="store_true", help="同时运行确定性规则检查 (rule_checks)")

    p_tool = sub.add_parser("tool", help="对指定工程运行单个确定性只读审图工具")
    p_tool.add_argument("target", help=".eprj3 工程目录、.eprj3 索引文件或单个 .esch2 文件路径")
    p_tool.add_argument("tool_name", help="工具名（如 find_net、pin_net、trace_pin、list_floating、rule_checks）")
    p_tool.add_argument("--args", default="{}", help="JSON 格式工具入参，默认 '{}'")

    p_locate = sub.add_parser("locate", help="执行审图工具并联动嘉立创EDA高亮选中、打红圈指示标记与截图")
    p_locate.add_argument("target", help=".eprj3 工程目录或索引路径")
    p_locate.add_argument("--tool", required=True, help="工具名（如 list_floating、find_net、rule_checks）")
    p_locate.add_argument("--args", default="{}", help="JSON 格式工具入参")
    p_locate.add_argument("--screenshot", default="", help="可选：保存画布截图 PNG 路径")
    p_locate.add_argument("--session", default="", help="可选：复用已有嘉立创EDA会话 ID")
    p_locate.add_argument("--clear-after", action="store_true", help="截图后清除画布指示标记")
    p_locate.add_argument("--headless", action="store_true", help="无窗口模式打开临时会话")

    p_ask = sub.add_parser("ask", help="使用大模型 Agent 进行可溯源自然语言审图问答")
    p_ask.add_argument("target", help=".eprj3 工程目录或索引路径")
    p_ask.add_argument("question", help="中文自然语言审图问题")
    p_ask.add_argument("--provider", default="deepseek", help="模型厂商 ID（默认 deepseek）")
    p_ask.add_argument("--providers-file", default="", help="可选：多厂商配置文件路径（参考 providers.example.json）")
    p_ask.add_argument("--locate", action="store_true", help="自动联动嘉立创EDA画布定位与打指示标记")
    p_ask.add_argument("--screenshot", default="", help="联动定位时保存截图的路径")
    p_ask.add_argument("--report", default="", help="可选：导出 Markdown 审图报告路径")
    p_ask.add_argument("--json", action="store_true", help="以 JSON 格式输出完整轨迹")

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
                "bridge": "ready (select + indicator markers + zoom + screenshot)",
                "agent": "ready (OpenAI-compat multi-vendor + refusal guard)",
                "eval": "ready (43-question deterministic scoring + multi-vendor compat matrix)",
                "mcp": "ready (stdio JSON-RPC 2.0 server: netsight_inspect/tool/locate)",
            },
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "tools":
        print(json.dumps(get_openai_tool_schemas(), ensure_ascii=False, indent=2))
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

    if args.command == "locate":
        try:
            tool_args = json.loads(args.args)
        except json.JSONDecodeError as exc:
            print(f"错误: --args 不是合法 JSON: {exc}", file=sys.stderr)
            return 2
        project = parse_eprj3_project(args.target)
        graph = SchematicGraph.from_project(project)
        suite = SchematicToolSuite(graph)
        t_res = suite.call(args.tool, tool_args)
        if not t_res.ok or not t_res.evidences:
            print(json.dumps({"tool_result": t_res.to_dict(), "bridge": {"ok": False, "error": "工具未命中可定位证据"}}, ensure_ascii=False, indent=2))
            return 1
        bridge = LcedaBridge()
        b_res = bridge.locate_and_capture(
            t_res.evidences,
            project_path=args.target,
            screenshot_path=args.screenshot or None,
            session_id=args.session or None,
            clear_after=args.clear_after,
            headless=args.headless,
        )
        print(json.dumps({"tool_summary": t_res.summary, "bridge": b_res}, ensure_ascii=False, indent=2))
        return 0 if b_res.get("ok") else 1

    if args.command == "ask":
        project = parse_eprj3_project(args.target)
        graph = SchematicGraph.from_project(project)
        cfg = _load_provider(args.provider, args.providers_file or None)
        adapter = OpenAICompatAdapter(cfg)
        agent = SchematicReviewAgent(graph, adapter)
        ans = agent.ask(
            args.question,
            locate=args.locate,
            project_path=args.target,
            screenshot_path=args.screenshot or None,
        )
        if args.report:
            rp = Path(args.report).expanduser().resolve()
            rp.parent.mkdir(parents=True, exist_ok=True)
            rp.write_text(ans.to_markdown(), encoding="utf-8")
        if args.json:
            print(json.dumps(ans.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(ans.to_markdown())
        return 0 if not ans.error else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
