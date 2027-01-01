#!/usr/bin/env python3
"""NetSight 图鉴 MCP Server（零依赖 Python 标准库，stdio JSON-RPC 2.0 换行协议）。

对外暴露 3 个高层审图工具：
- `netsight_inspect`：解析 .eprj3 工程并输出结构总览（可选附带 rule_checks 规则体检）；
- `netsight_tool`：调用 11 个确定性只读审图工具中的任意一个（返回结构化 ToolResult + EvidenceRef）；
- `netsight_locate`：执行指定工具并在运行中的嘉立创EDA专业版中高亮选中、打红圈指示标记并可选截图。

启动方式：
    PYTHONPATH=src python -m netsight.mcp.server --project <path-to-eprj3-project-or-index>
（安装后也可执行 `netsight-mcp --project <path>`；或在每次工具调用时通过 `project` 参数指定工程路径。）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from netsight import __version__ as NETSIGHT_VERSION
from netsight.bridge import LcedaBridge
from netsight.graph import SchematicGraph
from netsight.parser import parse_eprj3_project
from netsight.tools import SchematicToolSuite

SERVER_NAME = "netsight-eda-mcp"
SERVER_VERSION = NETSIGHT_VERSION
DEFAULT_PROTOCOL_VERSION = "2024-11-05"
TOOL_NAMES: tuple[str, ...] = (
    "project_summary",
    "find_net",
    "pin_net",
    "trace_pin",
    "net_fanout",
    "path_between",
    "list_floating",
    "cross_page_nets",
    "power_tree",
    "bom_attr",
    "rule_checks",
)


def _json_text(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class NetSightMcpState:
    """持有默认工程路径与已解析图缓存（只读、无写操作）。"""

    def __init__(self, default_project: str = "") -> None:
        self.default_project = default_project
        self._cache: dict[str, tuple[SchematicGraph, SchematicToolSuite]] = {}

    def resolve_project(self, project_arg: Any = None) -> tuple[str, SchematicGraph, SchematicToolSuite]:
        raw = str(project_arg or self.default_project or "").strip()
        if not raw:
            raise ValueError("未指定工程路径：请通过 server 启动参数 --project 或工具参数 project 提供 .eprj3 工程目录/索引路径")
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = (Path.cwd() / p).resolve()
        key = str(p)
        cached = self._cache.get(key)
        if cached is not None:
            graph, suite = cached
            return key, graph, suite
        if not p.exists():
            raise FileNotFoundError(f"工程路径不存在: {raw}")
        project = parse_eprj3_project(p)
        graph = SchematicGraph.from_project(project)
        suite = SchematicToolSuite(graph)
        self._cache[key] = (graph, suite)
        return key, graph, suite


def _tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "name": "netsight_inspect",
            "description": "离线解析嘉立创EDA专业版 .eprj3 工程并返回结构总览（图页、器件、网络、总线、悬空引脚统计）；可附带确定性规则体检结果。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "可选：.eprj3 工程目录或索引文件路径（缺省使用 server --project）"},
                    "rules": {"type": "boolean", "description": "是否同时运行 rule_checks 规则体检，默认 false"},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "netsight_tool",
            "description": "调用 NetSight 11 个确定性只读审图工具之一（find_net / pin_net / trace_pin / net_fanout / path_between / list_floating / cross_page_nets / power_tree / bom_attr / rule_checks / project_summary），返回结构化结果与 EvidenceRef 证据链。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "可选：.eprj3 工程目录或索引文件路径"},
                    "tool": {"type": "string", "enum": list(TOOL_NAMES), "description": "审图工具名称"},
                    "arguments": {"type": "object", "description": "工具入参 JSON 对象（与工具 Schema 一致）", "default": {}},
                },
                "required": ["tool"],
                "additionalProperties": False,
            },
        },
        {
            "name": "netsight_locate",
            "description": "执行指定审图工具并在运行中的嘉立创EDA专业版中自动切页、高亮选中、绘制红圈指示标记并可选导出画布截图（需本机嘉立创EDA专业版 V4.1.60+ 与桥接会话）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "可选：.eprj3 工程目录或索引文件路径"},
                    "tool": {"type": "string", "enum": list(TOOL_NAMES), "description": "审图工具名称"},
                    "arguments": {"type": "object", "description": "工具入参 JSON 对象", "default": {}},
                    "screenshot_path": {"type": "string", "description": "可选：画布截图 PNG 输出路径"},
                    "session_id": {"type": "string", "description": "可选：复用已有嘉立创EDA会话 ID"},
                    "clear_after": {"type": "boolean", "description": "截图后是否清除画布指示标记，默认 false"},
                    "headless": {"type": "boolean", "description": "是否需要无窗口模式打开临时会话，默认 false"},
                },
                "required": ["tool"],
                "additionalProperties": False,
            },
        },
    ]


def _call_tool(state: NetSightMcpState, name: str, arguments: dict[str, Any]) -> tuple[Any, bool]:
    """返回 (payload, is_error)。"""
    if not isinstance(arguments, dict):
        return {"ok": False, "error": "arguments 必须为 JSON 对象"}, True

    if name == "netsight_inspect":
        try:
            _, graph, suite = state.resolve_project(arguments.get("project"))
        except Exception as exc:
            return {"ok": False, "error": str(exc)}, True
        payload: dict[str, Any] = {
            "ok": True,
            "project": graph.project.name,
            "summary": graph.to_summary_dict(),
        }
        if bool(arguments.get("rules")):
            payload["rule_checks"] = suite.rule_checks().to_dict()
        return payload, False

    if name in ("netsight_tool", "netsight_locate"):
        tool = str(arguments.get("tool") or "").strip()
        tool_args = arguments.get("arguments") or {}
        if tool not in TOOL_NAMES:
            return {
                "ok": False,
                "error": f"未知审图工具: {tool}",
                "available_tools": list(TOOL_NAMES),
            }, True
        if not isinstance(tool_args, dict):
            return {"ok": False, "error": "arguments 必须为 JSON 对象"}, True
        try:
            resolved_path, _, suite = state.resolve_project(arguments.get("project"))
        except Exception as exc:
            return {"ok": False, "error": str(exc)}, True
        try:
            res = suite.call(tool, tool_args)
        except Exception as exc:
            return {"ok": False, "error": f"工具执行异常: {exc}"}, True
        res_dict = res.to_dict()
        if name == "netsight_tool":
            return res_dict, False
        # netsight_locate
        if not res.ok or not res.evidences:
            return {"ok": False, "error": "工具未命中可定位证据", "tool_result": res_dict}, True
        try:
            bridge = LcedaBridge()
            b_res = bridge.locate_and_capture(
                res.evidences,
                project_path=resolved_path,
                screenshot_path=arguments.get("screenshot_path") or None,
                session_id=arguments.get("session_id") or None,
                clear_after=bool(arguments.get("clear_after", False)),
                headless=bool(arguments.get("headless", False)),
            )
        except Exception as exc:
            return {"ok": False, "error": f"画布联动异常: {exc}", "tool_result": res_dict}, True
        return {"ok": bool(b_res.get("ok")), "tool_summary": res.summary, "bridge": b_res}, not bool(b_res.get("ok"))

    return {"ok": False, "error": f"未知 MCP 工具: {name}"}, True


def _error_response(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_message(state: NetSightMcpState, msg: Any) -> dict[str, Any] | None:
    """处理单条 JSON-RPC 消息；通知（无 id）返回 None。"""
    if not isinstance(msg, dict):
        return _error_response(None, -32600, "Invalid Request: 消息必须为 JSON 对象")
    has_id = "id" in msg
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}
    if not isinstance(method, str):
        return _error_response(req_id, -32600, "Invalid Request: 缺少 method") if has_id else None

    # 通知（notifications/initialized 等）无需返回
    if method.startswith("notifications/") or not has_id:
        return None

    if method == "initialize":
        client_ver = params.get("protocolVersion") if isinstance(params, dict) else None
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": str(client_ver or DEFAULT_PROTOCOL_VERSION),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "NetSight 图鉴 MCP：先调用 netsight_tool/netsight_inspect 获取确定性图谱证据，再基于工具结果回答；"
                    "查无此物必须明确拒答，不得编造位号/网络/规格参数。"
                ),
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": _tool_definitions()}}
    if method in ("resources/list",):
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}
    if method in ("prompts/list",):
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}
    if method == "tools/call":
        if not isinstance(params, dict):
            return _error_response(req_id, -32602, "Invalid params")
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        known = {t["name"] for t in _tool_definitions()}
        if name not in known:
            return _error_response(req_id, -32602, f"未知工具: {name}（可用: {sorted(known)}）")
        payload, is_error = _call_tool(state, name, arguments)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": _json_text(payload)}],
                "isError": bool(is_error),
            },
        }
    return _error_response(req_id, -32601, f"Method not found: {method}")


def serve(state: NetSightMcpState) -> int:
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    for line in sys.stdin:
        text = line.strip()
        if not text:
            continue
        try:
            msg = json.loads(text)
        except json.JSONDecodeError as exc:
            resp = _error_response(None, -32700, f"Parse error: {exc}")
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_message(state, msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m netsight.mcp.server",
        description="NetSight 图鉴 MCP Server（stdio JSON-RPC 2.0 换行协议，零第三方依赖）",
    )
    parser.add_argument(
        "--project",
        default=os.environ.get("NETSIGHT_PROJECT", ""),
        help="可选：默认 .eprj3 工程目录或索引文件路径（也可在每次工具调用时传 project）",
    )
    args = parser.parse_args(argv)
    state = NetSightMcpState(default_project=args.project)
    try:
        return serve(state)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
