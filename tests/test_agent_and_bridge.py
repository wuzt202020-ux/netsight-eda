"""测试 SchematicReviewAgent（多轮工具编排、证据收集、越界拒答、密钥脱敏）与画布标记构造。"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from netsight.agent.chat_adapter import ChatResponse, OpenAICompatAdapter, ProviderConfig, ToolCallRequest, redact_secrets
from netsight.agent.reviewer import SchematicReviewAgent
from netsight.bridge.eda_bridge import build_indicator_markers
from netsight.eval.run_provider import provider_config_from_dict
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
        fake_google = "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz123456"
        fake_aq = "AQ." + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
        raw = (
            f"Authorization: Bearer abcdef1234567890_secret key={fake_key} "
            f"goog={fake_google} aq={fake_aq} url=https://example.com?key=secretvalue12345"
        )
        cleaned = redact_secrets(raw)
        self.assertNotIn(fake_key, cleaned)
        self.assertNotIn(fake_google, cleaned)
        self.assertNotIn(fake_aq, cleaned)
        self.assertNotIn("secretvalue12345", cleaned)
        self.assertNotIn("abcdef1234567890", cleaned)
        self.assertIn("<REDACTED", cleaned)

    def test_agent_preserves_provider_extension_fields_on_tool_roundtrip(self) -> None:
        raw_assistant = {
            "role": "assistant",
            "content": None,
            "reasoning_content": "先检查全图悬空引脚",
            "tool_calls": [
                {
                    "id": "call_sig_1",
                    "type": "function",
                    "function": {"name": "list_floating", "arguments": "{}"},
                    "extra_content": {"google": {"thought_signature": "sig_demo_token"}},
                }
            ],
        }
        scripted = _ScriptedMockAdapter(
            [
                ChatResponse(
                    content="",
                    tool_calls=[ToolCallRequest(id="call_sig_1", name="list_floating", arguments_raw="{}")],
                    model_reported="gemini-3.5-flash",
                    raw_message=raw_assistant,
                    retries_used=1,
                ),
                ChatResponse(
                    content="唯一悬空引脚为 U2.7 (DISCH)。",
                    tool_calls=[],
                    model_reported="gemini-3.5-flash",
                ),
            ]
        )
        agent = SchematicReviewAgent(self.graph, scripted)
        ans = agent.ask("有哪些悬空引脚？")
        self.assertIsNone(ans.error)
        self.assertEqual(ans.retries_used, 1)
        # 第二轮请求应原样保留 reasoning_content 和 tool_calls[0].extra_content.google.thought_signature
        second_round_msgs = scripted.seen_messages[1]
        assistant_msg = second_round_msgs[2]
        self.assertEqual(assistant_msg.get("reasoning_content"), "先检查全图悬空引脚")
        self.assertEqual(
            assistant_msg["tool_calls"][0]["extra_content"]["google"]["thought_signature"],
            "sig_demo_token",
        )
        self.assertEqual(second_round_msgs[3]["tool_call_id"], "call_sig_1")

    def test_provider_config_optional_temperature_and_fallback_env(self) -> None:
        cfg = provider_config_from_dict(
            {
                "id": "gemini",
                "vendor": "Google Gemini",
                "model": "gemini-3.5-flash",
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "api_key_env": "PRIMARY_MISSING_ENV,SECONDARY_PRESENT_ENV",
                "temperature": None,
                "max_tokens": 4096,
            }
        )
        self.assertIsNone(cfg.temperature)
        self.assertEqual(cfg.retries, 4)
        with mock.patch.dict(os.environ, {"SECONDARY_PRESENT_ENV": "dummy-val-123"}, clear=False):
            os.environ.pop("PRIMARY_MISSING_ENV", None)
            ad = OpenAICompatAdapter(cfg)
            self.assertEqual(ad._resolve_api_key(), "dummy-val-123")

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
