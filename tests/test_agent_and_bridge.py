"""测试 SchematicReviewAgent（多轮工具编排、证据收集、越界拒答、密钥脱敏）与画布标记构造。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from netsight.agent.chat_adapter import ChatResponse, ProviderConfig, ToolCallRequest, redact_secrets
from netsight.agent.reviewer import SchematicReviewAgent
from netsight.bridge.eda_bridge import build_indicator_markers
from netsight.graph import SchematicGraph
from netsight.models import EvidenceRef
from netsight.parser import parse_eprj3_project


class _ScriptedMockAdapter:
    def __init__(self, responses: list[ChatResponse]) -> None:
        self.config = ProviderConfig(
            id="mock",
            vendor="MockVendor",
            model="mock-v1",
            base_url="http://localhost",
            api_key_env="",
        )
        self._responses = list(responses)
        self.seen_messages: list[list[dict[str, Any]]] = []

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResponse:
        self.seen_messages.append(list(messages))
        return self._responses.pop(0)


class TestAgentAndBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        proj = parse_eprj3_project(REPO_ROOT / "cases" / "case01_basic_power_led" / "project")
        cls.graph = SchematicGraph.from_project(proj)

    def test_agent_multi_round_tool_and_evidence(self) -> None:
        mock = _ScriptedMockAdapter(
            [
                ChatResponse(
                    content="",
                    tool_calls=[ToolCallRequest(id="tc_1", name="list_floating", arguments_raw="{}")],
                    model_reported="mock-v1.0",
                    usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
                ),
                ChatResponse(
                    content="经确定性图谱核查，图页 P1 中唯一悬空引脚为 U2.7 (DISCH)。",
                    tool_calls=[],
                    model_reported="mock-v1.0",
                    usage={"prompt_tokens": 200, "completion_tokens": 40, "total_tokens": 240},
                ),
            ]
        )
        agent = SchematicReviewAgent(self.graph, mock)
        ans = agent.ask("该工程有哪些悬空引脚？")

        self.assertIsNone(ans.error)
        self.assertFalse(ans.refused)
        self.assertEqual(ans.rounds, 2)
        self.assertEqual(len(ans.tool_calls), 1)
        self.assertEqual(ans.tool_calls[0].name, "list_floating")
        self.assertEqual(ans.usage["total_tokens"], 360)
        self.assertTrue(any(e["designator"] == "U2" and e["pin_number"] == "7" for e in ans.cited_evidences))
        md = ans.to_markdown()
        self.assertIn("U2.7", md)
        self.assertIn("list_floating", md)

    def test_agent_out_of_scope_refusal(self) -> None:
        mock = _ScriptedMockAdapter(
            [
                ChatResponse(
                    content="",
                    tool_calls=[
                        ToolCallRequest(
                            id="tc_1",
                            name="bom_attr",
                            arguments_raw=json.dumps({"designator": "U99"}),
                        )
                    ],
                ),
                ChatResponse(
                    content="当前原理图工程中不存在位号为 U99 的器件，无法查询其连接关系。",
                    tool_calls=[],
                ),
            ]
        )
        agent = SchematicReviewAgent(self.graph, mock)
        ans = agent.ask("U99 的第 1 脚连到了哪里？")
        self.assertTrue(ans.refused)
        self.assertEqual(ans.cited_evidences, [])

    def test_redact_secrets(self) -> None:
        fake_key = "sk-" + "1234567890abcdef12345"
        raw = f"Authorization: Bearer abcdef1234567890_secret and key {fake_key}"
        cleaned = redact_secrets(raw)
        self.assertNotIn(fake_key, cleaned)
        self.assertNotIn("abcdef1234567890", cleaned)
        self.assertIn("<REDACTED", cleaned)

    def test_build_indicator_markers_deduplicates_points(self) -> None:
        evs = [
            EvidenceRef("s1", "P1", "Sch1", "id1", "U2", "7", "DISCH", "", 100.0, 200.0),
            EvidenceRef("s1", "P1", "Sch1", "id1", "U2", "7", "DISCH", "", 100.0, 200.0),
            EvidenceRef("s1", "P1", "Sch1", "id2", "R1", "1", "1", "3V3", 300.5, 400.5),
        ]
        markers = build_indicator_markers(evs, radius=20.0)
        # 2 unique coordinates -> 2 * (circle + point) = 4 markers
        self.assertEqual(len(markers), 4)
        self.assertEqual(markers[0]["type"], "circle")
        self.assertEqual(markers[1]["type"], "point")


if __name__ == "__main__":
    unittest.main()
