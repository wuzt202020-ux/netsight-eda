"""针对仓库中 3 套真实嘉立创EDA V4.1.148 生成的脱敏 .eprj3 工程的端到端回归测试。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from netsight.graph import SchematicGraph
from netsight.parser import parse_eprj3_project
from netsight.tools import SchematicToolSuite


class TestRealEprj3Cases(unittest.TestCase):
    def _load_suite(self, case_id: str) -> tuple[SchematicGraph, SchematicToolSuite]:
        proj_dir = REPO_ROOT / "cases" / case_id / "project"
        self.assertTrue(proj_dir.is_dir(), f"缺少测试工程: {proj_dir}")
        proj = parse_eprj3_project(proj_dir)
        graph = SchematicGraph.from_project(proj)
        return graph, SchematicToolSuite(graph)

    def test_case01_basic_power_led(self) -> None:
        graph, suite = self._load_suite("case01_basic_power_led")
        s = graph.to_summary_dict()
        self.assertEqual(s["sheet_count"], 1)
        self.assertEqual(s["component_count"], 11)
        self.assertEqual(s["net_count"], 8)
        self.assertEqual(s["floating_pins"], ["U2.7"])

        rules = suite.call("rule_checks").data["findings"]
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["rule_id"], "FLOATING_PIN")
        self.assertEqual(rules[0]["metadata"]["designator"], "U2")
        self.assertEqual(rules[0]["metadata"]["pin_number"], "7")

        # 验证 AMS1117 2/4 脚都连 3V3
        self.assertEqual(suite.call("pin_net", {"designator": "U1", "pin": "2"}).data["net"], "3V3")
        self.assertEqual(suite.call("pin_net", {"designator": "U1", "pin": "4"}).data["net"], "3V3")

        # 验证绿灯 D2 按实测反极性正确接线（1=K->GND, 2=A->LED2_A）
        self.assertEqual(suite.call("pin_net", {"designator": "D2", "pin": "1"}).data["net"], "GND")
        self.assertEqual(suite.call("pin_net", {"designator": "D2", "pin": "2"}).data["net"], "LED2_A")

    def test_case02_multipage_mcu_sensor(self) -> None:
        graph, suite = self._load_suite("case02_multipage_mcu_sensor")
        s = graph.to_summary_dict()
        self.assertEqual(s["sheet_count"], 3)
        self.assertEqual(s["sheets"], ["Power", "MCU", "Sensor"])
        self.assertEqual(s["component_count"], 14)
        self.assertEqual(s["net_count"], 10)
        self.assertEqual(s["floating_pins"], [])

        cross = suite.call("cross_page_nets").data["nets"]
        cross_map = {n["net"]: n["sheets"] for n in cross}
        self.assertEqual(set(cross_map.keys()), {"3V3", "GND", "I2C_SDA", "I2C_SCL", "UART_RX"})
        self.assertEqual(len(cross_map["3V3"]), 3)
        self.assertEqual(len(cross_map["I2C_SDA"]), 2)

        rules = suite.call("rule_checks").data["findings"]
        self.assertEqual(len(rules), 2)
        self.assertTrue(all(f["rule_id"] == "SINGLE_PIN_NET" for f in rules))
        tx = next(f for f in rules if f["metadata"]["net"] == "UART_TX")
        self.assertIn("UART_TXD", tx["metadata"]["suspected_typo_matches"])

    def test_case03_hierarchy_bus_audit(self) -> None:
        graph, suite = self._load_suite("case03_hierarchy_bus_audit")
        s = graph.to_summary_dict()
        self.assertEqual(s["sheet_count"], 1)
        self.assertEqual(s["component_count"], 17)
        self.assertEqual(s["net_count"], 14)
        self.assertEqual(s["buses"], ["DATA[0:3]"])
        self.assertEqual(s["floating_pins"], ["U3.6"])

        bus_res = suite.call("find_net", {"query": "DATA[0:3]"})
        self.assertTrue(bus_res.data["found"])
        self.assertEqual(bus_res.data["width"], 4)
        self.assertEqual(bus_res.data["members"], ["DATA0", "DATA1", "DATA2", "DATA3"])

        # 精确验证 4 项种子缺陷且无分压电阻误报！
        rules = suite.call("rule_checks").data["findings"]
        self.assertEqual(len(rules), 4)
        by_id = [f["rule_id"] for f in rules]
        self.assertEqual(by_id.count("FLOATING_PIN"), 1)
        self.assertEqual(by_id.count("SINGLE_PIN_NET"), 1)
        self.assertEqual(by_id.count("POWER_DOMAIN_MISMATCH"), 2)

    def test_all_74_golden_expected_tool_calls_execute_cleanly(self) -> None:
        golden = json.loads((REPO_ROOT / "cases" / "golden_qa_v1.json").read_text(encoding="utf-8"))
        total_calls = 0
        for c in golden["cases"]:
            _, suite = self._load_suite(c["case_id"])
            for q in c["questions"]:
                for tc in q.get("expected_tool_calls", []):
                    res = suite.call(tc["tool"], tc.get("arguments", {}))
                    self.assertTrue(res.ok, f"{q['id']} {tc} failed: {res.summary}")
                    total_calls += 1
        self.assertEqual(total_calls, 74)


if __name__ == "__main__":
    unittest.main()
