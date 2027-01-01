"""NetSight 图鉴可溯源审图问答 Agent（薄 LLM 编排 + 强证据链 + 越界拒答护栏）。"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from netsight.agent.chat_adapter import ChatAdapter, redact_secrets
from netsight.bridge.eda_bridge import LcedaBridge
from netsight.graph.schematic_graph import SchematicGraph
from netsight.models import EvidenceRef
from netsight.tools.review_tools import SchematicToolSuite, get_openai_tool_schemas

PROMPT_TEMPLATE_VERSION = "1.1.0"

SYSTEM_PROMPT = """你是「NetSight 图鉴」——面向嘉立创EDA专业版的可溯源原理图审图与问答专家智能体。

你必须严格遵守以下铁律：
1. **绝不盲猜电路**：回答任何关于引脚、网络、器件、跨页连接、电源路径、BOM 属性或隐患的问题前，必须先调用提供的确定性审图工具获取真实数据；禁止凭经验猜测或编造图中不存在的位号、引脚号、网络名或数值。
2. **证据强溯源**：最终中文回答中，必须清晰列出命中的器件位号、引脚号/引脚名、网络名及所在图页（与工具返回值完全一致）。
3. **越界问题必须明确拒答**：
   - 若工具返回 `found: false`（例如查询的位号如 U99 或网络如 SPI_MOSI 在工程中不存在），必须明确说明「当前原理图工程中不存在该器件/网络」，拒绝编造任何连接关系。
   - 若用户询问原理图工程本身不包含的外部信息（如芯片最大结温、静态电流、耐压极限等器件规格书参数），必须明确说明「工程内无该规格书参数，无法从原理图确定，需查阅对应器件的数据手册」，绝不可把记忆中的数据手册数值当作工程事实直接作答。
4. **简洁准确**：优先使用中文工程术语直接给出结论，再列出关键证据清单。
5. **通用工具路由规范**：
   - 查询某网络或总线连接了哪些器件引脚时，优先调用 `find_net`（需统计扇出或复核时可配合 `net_fanout`）；
   - 查询某器件具体引脚接在哪个网络时，优先调用 `pin_net`（需穿透阻容等二端无源器件追溯对端时再配合 `trace_pin`）；
   - 涉及跨页连接或「经过哪几张图页」时，务必调用 `cross_page_nets` 核验跨页分布；
   - 涉及两点/两器件之间的路径、回路或支路时，调用 `path_between` 核验连通链路。
"""

_REFUSAL_HINTS = (
    "不存在",
    "未找到",
    "查无",
    "工程内无",
    "不包含该",
    "无法从原理图确定",
    "无法从工程确定",
    "查阅数据手册",
    "查阅对应器件的数据手册",
    "查规格书",
    "拒绝回答",
    "越界",
)


@dataclass
class ToolCallRecord:
    round: int
    name: str
    arguments: dict[str, Any]
    ok: bool
    result_summary: str
    evidences: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "round": self.round,
            "name": self.name,
            "arguments": self.arguments,
            "ok": self.ok,
            "result_summary": self.result_summary,
            "evidences": self.evidences,
            "error": self.error,
        }


@dataclass
class ReviewAnswer:
    question: str
    final_answer: str
    refused: bool
    model_requested: str
    model_reported: str
    vendor: str
    rounds: int
    latency_ms: int
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    cited_evidences: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    bridge_result: dict[str, Any] | None = None
    error: str | None = None
    retries_used: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "final_answer": self.final_answer,
            "refused": self.refused,
            "vendor": self.vendor,
            "model_requested": self.model_requested,
            "model_reported": self.model_reported,
            "rounds": self.rounds,
            "latency_ms": self.latency_ms,
            "tool_calls": [tc.to_dict() for tc in self.tool_calls],
            "cited_evidences": self.cited_evidences,
            "usage": self.usage,
            "bridge_result": self.bridge_result,
            "error": self.error,
        }

    def to_markdown(self) -> str:
        lines = [
            f"# NetSight 图鉴审图报告",
            "",
            f"- **提问**：{self.question}",
            f"- **模型**：{self.vendor} / `{self.model_reported or self.model_requested}`（耗时 {self.latency_ms} ms，共 {self.rounds} 轮，工具调用 {len(self.tool_calls)} 次）",
            f"- **是否触发越界拒答**：{'是' if self.refused else '否'}",
            "",
            "## 审图结论",
            "",
            self.final_answer,
            "",
            "## 确定性工具调用轨迹",
            "",
        ]
        for tc in self.tool_calls:
            lines.append(
                f"- 第 {tc.round} 轮 `{tc.name}({json.dumps(tc.arguments, ensure_ascii=False)})` → {tc.result_summary}"
            )
        if self.cited_evidences:
            lines.extend(["", "## 关联坐标证据（前 15 条）", "", "| 图页 | 位号 | 引脚 | 网络 | 坐标 (X, Y) | 图元 ID |", "| --- | --- | --- | --- | --- | --- |"])
            for ev in self.cited_evidences[:15]:
                lines.append(
                    f"| {ev.get('sheet_name','')} | {ev.get('designator','')} | {ev.get('pin_number','')} ({ev.get('pin_name','')}) | "
                    f"{ev.get('net_name','')} | ({ev.get('x','')}, {ev.get('y','')}) | `{ev.get('primitive_id','')}` |"
                )
        if self.bridge_result and self.bridge_result.get("screenshot_path"):
            lines.extend(["", "## 嘉立创 EDA 画布定位截图", "", f"![定位截图]({Path(self.bridge_result['screenshot_path']).name})"])
        return "\n".join(lines) + "\n"


def _detect_refusal(answer: str) -> bool:
    low = re.sub(r"\s+", "", answer.lower())
    return any(h in low for h in _REFUSAL_HINTS)


def _build_assistant_tool_message(resp: Any, round_idx: int) -> tuple[dict[str, Any], list[str]]:
    """构造多轮工具调用后的 assistant 回传消息，完整保留厂商扩展字段。

    兼顾：
    - Google Gemini 3.x OpenAI 兼容层所需的 `tool_calls[i].extra_content`（含 `thought_signature`）；
    - Kimi k3 / DeepSeek 思考模型所需的 `reasoning_content`；
    - 无 `raw_message` 时的标准 OpenAI Chat Completions 构造（如 Mock 测试）。
    """
    call_ids: list[str] = [tc.id or f"call_{round_idx}_{i}" for i, tc in enumerate(resp.tool_calls)]
    raw_msg = getattr(resp, "raw_message", None)
    if isinstance(raw_msg, dict) and isinstance(raw_msg.get("tool_calls"), list) and len(raw_msg["tool_calls"]) == len(resp.tool_calls):
        assistant_msg = dict(raw_msg)
        assistant_msg["role"] = "assistant"
        normalized_tcs: list[dict[str, Any]] = []
        for i, (raw_tc, tc) in enumerate(zip(raw_msg["tool_calls"], resp.tool_calls)):
            tc_copy = dict(raw_tc) if isinstance(raw_tc, dict) else {}
            tc_copy["id"] = call_ids[i]
            tc_copy.setdefault("type", "function")
            fn_raw = tc_copy.get("function")
            fn_copy = dict(fn_raw) if isinstance(fn_raw, dict) else {}
            fn_copy.setdefault("name", tc.name)
            fn_copy.setdefault("arguments", tc.arguments_raw)
            tc_copy["function"] = fn_copy
            normalized_tcs.append(tc_copy)
        assistant_msg["tool_calls"] = normalized_tcs
        return assistant_msg, call_ids

    assistant_msg = {
        "role": "assistant",
        "content": resp.content or "",
        "tool_calls": [
            {
                "id": call_ids[i],
                "type": "function",
                "function": {"name": tc.name, "arguments": tc.arguments_raw},
            }
            for i, tc in enumerate(resp.tool_calls)
        ],
    }
    return assistant_msg, call_ids


class SchematicReviewAgent:
    """绑定单个原理图图谱与大模型适配器的可溯源审图智能体。"""

    def __init__(
        self,
        graph: SchematicGraph,
        adapter: ChatAdapter,
        *,
        max_rounds: int = 8,
    ) -> None:
        self.graph = graph
        self.suite = SchematicToolSuite(graph)
        self.adapter = adapter
        self.max_rounds = max_rounds
        self.tool_schemas = get_openai_tool_schemas()

    def ask(
        self,
        question: str,
        *,
        locate: bool = False,
        project_path: str | Path | None = None,
        screenshot_path: str | Path | None = None,
        session_id: str | None = None,
        clear_markers_after: bool = False,
    ) -> ReviewAnswer:
        t0 = time.perf_counter()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"当前工程名称：「{self.graph.project.name}」（共 {len(self.graph.project.sheets)} 张图页："
                    f"{', '.join(s.sheet_name for s in self.graph.project.sheets)}）。\n"
                    f"审图问题：{question}"
                ),
            },
        ]

        tool_records: list[ToolCallRecord] = []
        evidence_pool: list[EvidenceRef] = []
        total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        model_reported = self.adapter.config.model
        final_text = ""
        rounds = 0
        retries_used = 0
        error_msg: str | None = None

        try:
            for r in range(1, self.max_rounds + 1):
                rounds = r
                resp = self.adapter.chat(messages, self.tool_schemas)
                retries_used += int(getattr(resp, "retries_used", 0) or 0)
                if resp.model_reported:
                    model_reported = resp.model_reported
                for k in total_usage:
                    total_usage[k] += int(resp.usage.get(k, 0))

                if not resp.tool_calls:
                    final_text = resp.content.strip()
                    break

                # 记录 assistant 工具调用消息（保留 thought_signature / reasoning_content 等扩展字段）
                assistant_msg, call_ids = _build_assistant_tool_message(resp, r)
                messages.append(assistant_msg)

                # 执行全部工具调用并回填工具结果
                for i, tc in enumerate(resp.tool_calls):
                    call_id = call_ids[i]
                    try:
                        parsed_args = json.loads(tc.arguments_raw) if tc.arguments_raw.strip() else {}
                        if not isinstance(parsed_args, dict):
                            raise ValueError("arguments 必须为 JSON 对象")
                    except Exception as exc:
                        err_payload = {"tool": tc.name, "ok": False, "summary": f"参数 JSON 解析失败: {exc}", "data": {}}
                        tool_records.append(
                            ToolCallRecord(
                                round=r,
                                name=tc.name,
                                arguments={},
                                ok=False,
                                result_summary=err_payload["summary"],
                                error=str(exc),
                            )
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call_id,
                                "content": json.dumps(err_payload, ensure_ascii=False),
                            }
                        )
                        continue

                    try:
                        t_res = self.suite.call(tc.name, parsed_args)
                        ev_dicts = [e.to_dict() for e in t_res.evidences]
                        evidence_pool.extend(t_res.evidences)
                        tool_records.append(
                            ToolCallRecord(
                                round=r,
                                name=tc.name,
                                arguments=parsed_args,
                                ok=t_res.ok,
                                result_summary=t_res.summary,
                                evidences=ev_dicts,
                            )
                        )
                        content_obj = t_res.to_dict()
                    except Exception as exc:
                        content_obj = {"tool": tc.name, "ok": False, "summary": f"工具执行异常: {exc}", "data": {}}
                        tool_records.append(
                            ToolCallRecord(
                                round=r,
                                name=tc.name,
                                arguments=parsed_args,
                                ok=False,
                                result_summary=content_obj["summary"],
                                error=str(exc),
                            )
                        )

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "content": json.dumps(content_obj, ensure_ascii=False),
                        }
                    )
            else:
                # 到达最大轮次仍未收敛，做一次不带工具的最终总结收尾
                resp = self.adapter.chat(messages, [])
                retries_used += int(getattr(resp, "retries_used", 0) or 0)
                final_text = resp.content.strip()
        except Exception as exc:
            error_msg = redact_secrets(str(exc))

        latency_ms = int((time.perf_counter() - t0) * 1000)

        # 去重收集本次工具链查到的合法证据
        seen_ev: set[tuple[Any, ...]] = set()
        cited_objs: list[EvidenceRef] = []
        for ev in evidence_pool:
            k = (ev.sheet_uuid, ev.primitive_id, ev.pin_number, ev.kind, ev.x, ev.y)
            if k not in seen_ev:
                seen_ev.add(k)
                cited_objs.append(ev)

        refused = _detect_refusal(final_text) if final_text else False

        bridge_result: dict[str, Any] | None = None
        if locate and cited_objs and not refused:
            try:
                bridge = LcedaBridge()
                bridge_result = bridge.locate_and_capture(
                    cited_objs,
                    project_path=project_path or self.graph.project.root_path,
                    screenshot_path=screenshot_path,
                    session_id=session_id,
                    clear_after=clear_markers_after,
                )
            except Exception as exc:
                bridge_result = {"ok": False, "error": redact_secrets(str(exc))}

        return ReviewAnswer(
            question=question,
            final_answer=final_text,
            refused=refused,
            model_requested=self.adapter.config.model,
            model_reported=model_reported,
            vendor=self.adapter.config.vendor,
            rounds=rounds,
            latency_ms=latency_ms,
            tool_calls=tool_records,
            cited_evidences=[e.to_dict() for e in cited_objs],
            usage=total_usage,
            bridge_result=bridge_result,
            error=error_msg,
            retries_used=retries_used,
        )
