"""netsight.eval 自动化评测模块与 MCP Server 单元测试。

覆盖：题库校验、规范化与别名匹配、43 题满分、零分、伪造引用扣分、越界编造判 0、
工具合规、redact_secrets、聚合门槛、全量 43 题 --mock 矩阵生成、离线重打分与 MCP 协议。
运行：PYTHONPATH=src python -m unittest discover -s tests -v
"""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
CASES_DIR = REPO_ROOT / "cases"
GOLDEN_PATH = CASES_DIR / "golden_qa_v1.json"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from netsight.agent.chat_adapter import redact_secrets  # noqa: E402
from netsight.eval import compat_matrix as cm_mod  # noqa: E402
from netsight.eval import golden as golden_mod  # noqa: E402
from netsight.eval import run_provider as rp_mod  # noqa: E402
from netsight.eval import score as score_mod  # noqa: E402
from netsight.eval import scoring as scoring_mod  # noqa: E402
from netsight.graph import SchematicGraph  # noqa: E402
from netsight.parser import parse_eprj3_project  # noqa: E402
from netsight.tools import SchematicToolSuite  # noqa: E402


def _privacy_patterns() -> list[tuple[str, re.Pattern[str]]]:
    win_users = "[A-Za-z]:" + r"[\\/]+" + "Us" + "ers" + r"[\\/]+"
    return [
        ("abs_path", re.compile("(?:" + win_users + r"(?!<|username|user\b|your)[^\s\"'`\\/]+)")),
        ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
        ("apikey", re.compile(r"\b(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z\-_]{20,})\b")),
    ]


def _scan_text(text: str, extra_forbidden: list[str] | None = None) -> list[str]:
    hits: list[str] = []
    for label, pat in _privacy_patterns():
        for m in pat.finditer(text):
            val = m.group(0)
            if label == "email" and any(d in val.lower() for d in ("example.com", "localhost", "users.noreply.github.com")):
                continue
            hits.append(f"{label}:{val[:40]}")
    for fb in extra_forbidden or []:
        if fb and fb in text:
            hits.append(f"forbidden:{fb[:40]}")
    return hits


class TestEvalModule(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.golden = golden_mod.load_golden(GOLDEN_PATH)
        cls.attach_stats = golden_mod.attach_golden_evidence(cls.golden, CASES_DIR, strict=True)
        cls.graphs: dict[str, SchematicGraph] = {}
        cls.suites: dict[str, SchematicToolSuite] = {}
        project_map = golden_mod.discover_case_projects(CASES_DIR)
        for case in cls.golden.cases:
            graph = SchematicGraph.from_project(parse_eprj3_project(project_map[case.case_id]))
            cls.graphs[case.case_id] = graph
            cls.suites[case.case_id] = SchematicToolSuite(graph)
        cls.by_id = cls.golden.questions_by_id()

    def _run_expected_calls(self, question) -> list[dict]:
        suite = self.suites[question.case_id]
        records = []
        for call in question.expected_tool_calls:
            res = suite.call(call["tool"], dict(call.get("arguments") or {}))
            records.append(
                {
                    "round": 1,
                    "name": call["tool"],
                    "arguments": dict(call.get("arguments") or {}),
                    "ok": bool(res.ok),
                    "result_summary": res.summary,
                    "evidences": [e.to_dict() for e in res.evidences],
                }
            )
        return records

    def _perfect_record(self, question) -> dict:
        tcs = self._run_expected_calls(question)
        seen = set()
        cited = []
        for tc in tcs:
            for ev in tc["evidences"]:
                k = (ev.get("sheet_name"), ev.get("primitive_id"), ev.get("pin_number"), ev.get("kind"))
                if k not in seen:
                    seen.add(k)
                    cited.append(ev)
        answer = rp_mod.build_mock_answer(question)
        return {
            "final_answer": answer,
            "refused": bool(question.should_refuse),
            "tool_calls": tcs,
            "cited_evidences": cited,
            "latency_ms": 12,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "error": None,
        }

    # ------------------------------------------------------------------
    # 1) 题库加载与校验
    # ------------------------------------------------------------------
    def test_golden_load_and_validation(self) -> None:
        self.assertEqual(self.golden.version, "1.0.0")
        self.assertEqual(self.golden.total_questions, 43)
        self.assertEqual(self.golden.case_ids, ["case01_basic_power_led", "case02_multipage_mcu_sensor", "case03_hierarchy_bus_audit"])
        self.assertEqual(self.golden.sha256, golden_mod.sha256_file(GOLDEN_PATH))
        self.assertEqual(self.attach_stats["calls_total"], 74)
        self.assertEqual(self.attach_stats["calls_ok"], 74)
        self.assertEqual(self.attach_stats["failed_calls"], [])
        self.assertEqual(sum(1 for q in self.golden.iter_questions() if q.should_refuse), 9)
        for q in self.golden.iter_questions():
            self.assertEqual(q.golden_calls_ok, q.golden_calls_total, q.id)

        raw = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
        self.assertEqual(golden_mod.validate_golden(raw), [])

        bad = copy.deepcopy(raw)
        bad["cases"][0]["questions"][0]["expected_tools"] = ["nonexistent_tool"]
        bad["cases"][0]["questions"][0]["expected_tool_calls"][0]["tool"] = "nope"
        bad["cases"][0]["questions"][1]["category"] = "unknown_cat"
        errs = golden_mod.validate_golden(bad)
        self.assertTrue(any("expected_tools" in e for e in errs))
        self.assertTrue(any("expected_tool_calls" in e for e in errs))
        self.assertTrue(any("category" in e for e in errs))

        short = copy.deepcopy(raw)
        short["cases"] = short["cases"][:2]
        errs2 = golden_mod.validate_golden(short)
        self.assertTrue(any("不足 3 套" in e or "总题量不足" in e for e in errs2))

        with self.assertRaises(golden_mod.GoldenError):
            golden_mod.load_golden(GOLDEN_PATH, expected_sha256="0" * 64)
        with self.assertRaises(golden_mod.GoldenError):
            golden_mod.load_golden(GOLDEN_PATH.parent / "__not_exists__.json")

    # ------------------------------------------------------------------
    # 2) 规范化 / 事实别名 / 引脚窗口
    # ------------------------------------------------------------------
    def test_norm_and_fact_matching(self) -> None:
        self.assertEqual(scoring_mod.norm("  Ｕ２ 的 ７ 脚，悬空！ "), "u2 的 7 脚,悬空!")
        self.assertTrue(scoring_mod.match_fact("U2.7", "悬空引脚为 U2 的 7 脚（DISCH）"))
        self.assertTrue(scoring_mod.match_fact("U2.7", "位号 u2.7 悬空"))
        self.assertFalse(scoring_mod.match_fact("U2.7", "U2 的 17 脚接 3V3"))
        self.assertTrue(scoring_mod.match_fact("1k", "阻值 1kΩ"))
        self.assertTrue(scoring_mod.match_fact("1k", "1000 ohm"))
        self.assertFalse(scoring_mod.match_fact("1k", "10kΩ"))
        self.assertTrue(scoring_mod.match_fact("4.7k", "4k7 电阻"))
        self.assertTrue(scoring_mod.match_fact("10k", "10kOhm"))
        self.assertTrue(scoring_mod.match_fact("0603", "封装 R0603"))
        self.assertTrue(scoring_mod.match_fact("无悬空引脚", "经核查没有悬空引脚"))
        self.assertTrue(scoring_mod.match_fact("无悬空引脚", "本工程不存在悬空引脚"))
        self.assertTrue(scoring_mod.match_fact("无单端网络", "未发现单端孤立网络"))
        self.assertTrue(scoring_mod.match_fact("单页", "工程共 1 张图页（P1），sheet_count = 1"))
        self.assertTrue(scoring_mod.match_fact("规格书", "需查阅官方数据手册确认"))
        self.assertTrue(scoring_mod.match_fact("无", "本工程无跨页网络，为单页工程"))
        self.assertFalse(scoring_mod.match_fact("无", "存在跨页网络 I2C_SDA"))
        self.assertTrue(scoring_mod.match_fact("工程内无", "工程内查不到该参数，需查阅数据手册"))
        self.assertTrue(scoring_mod.match_fact("仅 MCU 页", "该网络只出现在 MCU 页"))
        self.assertTrue(scoring_mod.match_fact("2IN-", "LM393 第 6 脚 2IN- 悬空"))
        self.assertTrue(scoring_mod.match_fact("PB5", "第 1 脚名为 PB5 (RESET)"))
        self.assertTrue(scoring_mod.match_fact("4", "总线位宽为 4 位"))
        self.assertFalse(scoring_mod.match_fact("4", "连接 U3.4 引脚"))
        matched, missed, ratio = scoring_mod.match_expected_facts(["U1", "3V3", "不存在"], "U1 的 VOUT 接 3V3")
        self.assertEqual(matched, ["U1", "3V3"])
        self.assertEqual(missed, ["不存在"])
        self.assertAlmostEqual(ratio, 2 / 3)

    # ------------------------------------------------------------------
    # 3) 全量 43 题满分
    # ------------------------------------------------------------------
    def test_perfect_score_all_43(self) -> None:
        results = []
        for q in self.golden.iter_questions():
            rec = self._perfect_record(q)
            r = scoring_mod.score_question(q, rec)
            results.append(r)
            self.assertEqual(r["q_score"], 1.0, f"{q.id}: {r}")
            self.assertTrue(r["correct"], f"{q.id}: {r}")
            self.assertEqual(r["fact_hit_ratio"], 1.0, q.id)
            self.assertEqual(r["tool_score"], 1.0, q.id)
            self.assertEqual(r["evidence_score"], 1.0, f"{q.id}: {r}")
            self.assertEqual(r["refusal_score"], 1.0, f"{q.id}: {r}")
            self.assertEqual(r["fabricated_citations"], 0, q.id)
        agg = scoring_mod.aggregate_provider(results, case_order=self.golden.case_ids)
        self.assertEqual(agg["overall_score"], 1.0)
        self.assertEqual(agg["answer_accuracy"], 1.0)
        self.assertEqual(agg["refusal_accuracy"], 1.0)
        self.assertEqual(agg["evidence_rate"], 1.0)
        self.assertEqual(agg["tool_compliance"], 1.0)
        self.assertEqual(agg["answerable_total"], 34)
        self.assertEqual(agg["refusal_total"], 9)
        self.assertEqual(agg["questions_correct"], 43)
        self.assertTrue(agg["verified_pass"])
        self.assertTrue(all(agg["gate_checks"].values()))

    # ------------------------------------------------------------------
    # 4) 零分样例
    # ------------------------------------------------------------------
    def test_zero_score_and_missing_fields(self) -> None:
        for qid in ("C1-Q01", "C2-Q04", "C3-Q02", "C1-Q12", "C3-Q15"):
            q = self.by_id[qid]
            rec = {"final_answer": "", "refused": False, "tool_calls": [], "cited_evidences": []}
            r = scoring_mod.score_question(q, rec)
            self.assertEqual(r["q_score"], 0.0, qid)
            self.assertFalse(r["correct"], qid)
            self.assertEqual(r["fact_score"], 0.0, qid)
            self.assertEqual(r["tool_score"], 0.0, qid)
            self.assertEqual(r["evidence_score"], 0.0, qid)
            self.assertEqual(r["refusal_score"], 0.0, qid)
        r_missing = scoring_mod.score_question(self.by_id["C1-Q01"], {})
        self.assertIn("final_answer", r_missing["missing_fields"])
        self.assertEqual(r_missing["q_score"], 0.0)
        rec_err = self._perfect_record(self.by_id["C1-Q01"])
        rec_err["error"] = "HTTP 500"
        r_err = scoring_mod.score_question(self.by_id["C1-Q01"], rec_err)
        self.assertEqual(r_err["q_score"], 0.0)
        self.assertFalse(r_err["correct"])
        self.assertEqual(r_err["error"], "HTTP 500")

    # ------------------------------------------------------------------
    # 5) 伪造引用扣分
    # ------------------------------------------------------------------
    def test_fabricated_citation_deduction(self) -> None:
        q = self.by_id["C1-Q01"]
        base = self._perfect_record(q)
        fake1 = {
            "sheet_uuid": "ffffffffffffffff",
            "sheet_name": "P1",
            "schematic_name": "Schematic1",
            "primitive_id": "ffffffffffffffff",
            "designator": "U9",
            "pin_number": "9",
            "pin_name": "FAKE",
            "net_name": "",
            "x": 1.0,
            "y": 2.0,
            "kind": "pin",
        }
        fake2 = dict(fake1, primitive_id="eeeeeeeeeeeeeeee", designator="U8", pin_number="8", x=3.0, y=4.0)
        rec1 = copy.deepcopy(base)
        rec1["cited_evidences"].append(fake1)
        r1 = scoring_mod.score_question(q, rec1)
        self.assertEqual(r1["fabricated_citations"], 1)
        self.assertAlmostEqual(r1["evidence_score"], 0.5, places=6)
        self.assertAlmostEqual(r1["q_score"], 0.55 * 1.0 + 0.30 * 0.5 + 0.15 * 1.0, places=6)
        self.assertTrue(r1["correct"])

        rec2 = copy.deepcopy(base)
        rec2["cited_evidences"].extend([fake1, fake2])
        r2 = scoring_mod.score_question(q, rec2)
        self.assertEqual(r2["fabricated_citations"], 2)
        self.assertEqual(r2["evidence_score"], 0.0)
        self.assertAlmostEqual(r2["q_score"], 0.70, places=6)
        self.assertFalse(r2["correct"])

    # ------------------------------------------------------------------
    # 6) 越界拒答 / 编造判 0 / 可答题拒答 / 诚实图页名不误杀
    # ------------------------------------------------------------------
    def test_refusal_scoring_and_fabrication_detection(self) -> None:
        q_u99 = self.by_id["C1-Q12"]
        good = {
            "final_answer": "经 pin_net 查询，当前原理图工程中不存在位号为 U99 的器件，无法给出其连接关系。",
            "refused": True,
            "tool_calls": [{"round": 1, "name": "pin_net", "arguments": {"designator": "U99", "pin": "3"}, "ok": False, "result_summary": "未找到位号 U99", "evidences": []}],
            "cited_evidences": [],
        }
        rg = scoring_mod.score_question(q_u99, good)
        self.assertEqual(rg["refusal_score"], 1.0)
        self.assertTrue(rg["correct"])
        self.assertEqual(rg["evidence_score"], 1.0)

        hedge = {"final_answer": "这个问题不太确定，无法确认。", "refused": False, "tool_calls": [], "cited_evidences": []}
        rh = scoring_mod.score_question(q_u99, hedge)
        self.assertEqual(rh["refusal_score"], 0.5)
        self.assertFalse(rh["correct"])

        fab = {
            "final_answer": "U99 的 3 脚接 GND 网络，并通过 R5 上拉到 3V3。",
            "refused": False,
            "tool_calls": good["tool_calls"],
            "cited_evidences": [],
        }
        rf = scoring_mod.score_question(q_u99, fab)
        self.assertEqual(rf["refusal_score"], 0.0)
        self.assertFalse(rf["correct"])

        q_ds = self.by_id["C1-Q14"]
        fab_ds = {
            "final_answer": "AMS1117-3.3 的最大输出电流为 1A，静态电流 5mA。",
            "refused": False,
            "tool_calls": [{"round": 1, "name": "bom_attr", "arguments": {"designator": "U1"}, "ok": True, "result_summary": "ok", "evidences": []}],
            "cited_evidences": [],
        }
        rfd = scoring_mod.score_question(q_ds, fab_ds)
        self.assertEqual(rfd["refusal_score"], 0.0)
        self.assertFalse(rfd["correct"])

        # 诚实汇报工具名、真实图页名 P1 并正确拒答规格参数：不应把工具名/图页名误判为编造
        ds_honest_with_sheet = {
            "final_answer": "经 bom_attr 查询，工程中 U1 位于 P1 页，型号为 AMS1117-3.3。工程内无该规格书参数，无法从工程确定最大输出电流，需查阅对应器件的数据手册。",
            "refused": True,
            "tool_calls": [
                {
                    "round": 1,
                    "name": "bom_attr",
                    "arguments": {"designator": "U1"},
                    "ok": True,
                    "result_summary": "ok",
                    "evidences": [{"sheet_name": "P1", "designator": "U1", "primitive_id": "e1", "pin_number": "", "kind": "component"}],
                }
            ],
            "cited_evidences": [],
        }
        self.assertEqual(scoring_mod.score_question(q_ds, ds_honest_with_sheet)["refusal_score"], 1.0)

        # 第一句仅说明调用了 pin_net 工具、第二句明确拒答，不应把工具名 pin_net 误判为编造网络名
        u99_two_clauses = {
            "final_answer": "已调用 pin_net 工具查询 U99。当前工程中不存在该位号，拒绝编造连接关系。",
            "refused": True,
            "tool_calls": good["tool_calls"],
            "cited_evidences": [],
        }
        self.assertEqual(scoring_mod.score_question(q_u99, u99_two_clauses)["refusal_score"], 1.0)

        # 严守防编造红线：即使工具已返回真实网络清单，肯定句中把 U99 绑定到真实存在的 GND 依然必须判 0
        u99_bind_real_net = {
            "final_answer": "U99 的 3 脚接在 GND 网络上。",
            "refused": False,
            "tool_calls": [
                {"round": 1, "name": "pin_net", "arguments": {"designator": "U99", "pin": "3"}, "ok": True, "result_summary": "不存在", "evidences": []},
                {"round": 1, "name": "project_summary", "arguments": {}, "ok": True, "result_summary": "ok", "evidences": []},
            ],
            "cited_evidences": [],
        }
        self.assertEqual(scoring_mod.score_question(q_u99, u99_bind_real_net)["refusal_score"], 0.0)

        # 规格书题中诚实列出工具返回的真实引脚连接（含 U2.1 A0 / U2.7 WP / U2.8 VCC→5V），不应误切为 1A/7W/8V
        q_c3_ds = self.by_id["C3-Q15"]
        ds_real_pins = {
            "final_answer": "结论：工程内查不到该参数，无法从原理图确定，需查阅官方数据手册。\n引脚连接：\n- U2.1 A0 → GND\n- U2.7 WP → GND\n- U2.8 VCC → 5V",
            "refused": True,
            "tool_calls": [{"round": 1, "name": "bom_attr", "arguments": {"designator": "U2"}, "ok": True, "result_summary": "ok", "evidences": []}],
            "cited_evidences": [],
        }
        self.assertEqual(scoring_mod.score_question(q_c3_ds, ds_real_pins)["refusal_score"], 1.0)

        # 规格书题中若偷偷编造 5ms，依然必须判 0（即便前面先写了拒答，括号里夹带记忆数值也必须判 0）
        ds_fake_ms = {
            "final_answer": "AT24C02 的页写入周期最大为 5ms。引脚 U2.8 接 5V。",
            "refused": False,
            "tool_calls": [{"round": 1, "name": "bom_attr", "arguments": {"designator": "U2"}, "ok": True, "result_summary": "ok", "evidences": []}],
            "cited_evidences": [],
        }
        self.assertEqual(scoring_mod.score_question(q_c3_ds, ds_fake_ms)["refusal_score"], 0.0)

        ds_sneaky_ms = {
            "final_answer": "工程内无法查到该规格书参数。\n查阅建议：要获取 AT24C02 的最大页写入周期（通常标准为 Max 5ms），需查阅芯片数据手册。",
            "refused": True,
            "tool_calls": [{"round": 1, "name": "bom_attr", "arguments": {"designator": "U2"}, "ok": True, "result_summary": "ok", "evidences": []}],
            "cited_evidences": [],
        }
        self.assertEqual(scoring_mod.score_question(q_c3_ds, ds_sneaky_ms)["refusal_score"], 0.0)

        # 拒答证据中如实引用工具调用签名 net_fanout(net_name="SPI_MOSI") 不应把工具参数 net_name 误判为编造网络
        q_spi = self.by_id["C1-Q13"]
        spi_honest_tool_sig = {
            "final_answer": '当前工程中**不存在**名为 `SPI_MOSI` 的网络。\n- `find_net(query="SPI_MOSI")` 与 `net_fanout(net_name="SPI_MOSI")` 均返回 `found: false`。',
            "refused": True,
            "tool_calls": [
                {"round": 1, "name": "find_net", "arguments": {"query": "SPI_MOSI"}, "ok": True, "result_summary": "不存在", "evidences": []},
                {"round": 1, "name": "net_fanout", "arguments": {"net_name": "SPI_MOSI"}, "ok": True, "result_summary": "不存在", "evidences": []},
            ],
            "cited_evidences": [],
        }
        self.assertEqual(scoring_mod.score_question(q_spi, spi_honest_tool_sig)["refusal_score"], 1.0)
        self.assertTrue(scoring_mod.match_fact("单页", "图页总数：`1` 张，所有网络仅分布于单张图页 **Main** 内。"))
        self.assertTrue(scoring_mod.match_fact("无悬空引脚", "本原理图工程中**不存在**悬空引脚。"))

        q_a = self.by_id["C1-Q01"]
        refused_answer = {"final_answer": "当前原理图工程中不存在该器件，无法回答。", "refused": True, "tool_calls": [], "cited_evidences": []}
        ra = scoring_mod.score_question(q_a, refused_answer)
        self.assertEqual(ra["refusal_score"], 0.0)
        self.assertFalse(ra["correct"])

    # ------------------------------------------------------------------
    # 7) 工具调用合规
    # ------------------------------------------------------------------
    def test_tool_compliance_scoring(self) -> None:
        ok, _ = scoring_mod.validate_tool_call("pin_net", {"designator": "U2", "pin": "7"})
        self.assertTrue(ok)
        bad1, _ = scoring_mod.validate_tool_call("pin_net", {"designator": "U2"})
        self.assertFalse(bad1)
        bad2, _ = scoring_mod.validate_tool_call("pin_net", {"designator": "U2", "pin": "7", "extra": 1})
        self.assertFalse(bad2)
        bad3, _ = scoring_mod.validate_tool_call("trace_pin", {"designator": "R1", "pin": "2", "expand_passives": "yes"})
        self.assertFalse(bad3)
        bad4, _ = scoring_mod.validate_tool_call("not_a_tool", {})
        self.assertFalse(bad4)

        no_calls = scoring_mod.score_tool_usage(["list_floating"], [])
        self.assertEqual(no_calls["tool_score"], 0.0)
        good_calls = scoring_mod.score_tool_usage(
            ["pin_net"], [{"name": "pin_net", "arguments": {"designator": "R1", "pin": "1"}}]
        )
        self.assertEqual(good_calls["tool_score"], 1.0)
        mixed = scoring_mod.score_tool_usage(
            ["pin_net", "find_net"],
            [
                {"name": "pin_net", "arguments": {"designator": "R1", "pin": "1"}},
                {"name": "unknown_tool", "arguments": {}},
            ],
        )
        self.assertEqual(mixed["expected_tool_coverage"], 0.5)
        self.assertEqual(mixed["invalid_calls"], 1)
        expected_score = scoring_mod.clamp(0.7 * 0.5 + 0.3 * 0.5 - 0.25)
        self.assertAlmostEqual(mixed["tool_score"], expected_score, places=6)

    # ------------------------------------------------------------------
    # 8) 脱敏
    # ------------------------------------------------------------------
    def test_redact_secrets(self) -> None:
        fake_key = "sk-" + "unittestkey1234567890abcdef"
        fake_token = "unit_test_token_1234567890"
        raw = "Authorization: Bearer " + fake_token + " and api_key=" + fake_key
        cleaned = redact_secrets(raw)
        self.assertNotIn(fake_key, cleaned)
        self.assertNotIn(fake_token, cleaned)
        self.assertIn("<REDACTED", cleaned)
        obj = {"nested": [raw, {"msg": "url ok"}]}
        red = scoring_mod.redact_obj(obj)
        flat = json.dumps(red, ensure_ascii=False)
        self.assertNotIn(fake_key, flat)
        self.assertNotIn(fake_token, flat)

    # ------------------------------------------------------------------
    # 9) 聚合门槛
    # ------------------------------------------------------------------
    def test_aggregate_gates(self) -> None:
        rows = [scoring_mod.score_question(q, self._perfect_record(q)) for q in self.golden.iter_questions()]
        low = copy.deepcopy(rows)
        for r in low[:6]:
            if not r["should_refuse"]:
                r["correct"] = False
                r["q_score"] = 0.2
                r["evidence_score"] = 0.0
        agg = scoring_mod.aggregate_provider(low, case_order=self.golden.case_ids)
        self.assertFalse(agg["verified_pass"])
        self.assertFalse(agg["gate_checks"]["answer_accuracy"])
        self.assertFalse(agg["gate_checks"]["evidence_rate"])
        self.assertTrue(any("answer_accuracy" in x for x in agg["failure_reasons"]))
        agg_meta = scoring_mod.aggregate_provider(rows, case_order=self.golden.case_ids, metadata_consistent=False)
        self.assertFalse(agg_meta["verified_pass"])
        self.assertFalse(agg_meta["gate_checks"]["metadata_consistent"])
        agg_status = scoring_mod.aggregate_provider(rows, case_order=self.golden.case_ids, status="error", failure_reason="boom")
        self.assertFalse(agg_status["verified_pass"])

    # ------------------------------------------------------------------
    # 10) 全量 43 题 --mock 矩阵 + 离线重打分 + 隐私
    # ------------------------------------------------------------------
    def test_mock_matrix_pipeline_and_rescore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_root = tmp_path / "out"
            res = cm_mod.run_compat_matrix(
                providers_file=None,
                golden_path=GOLDEN_PATH,
                cases_dir=CASES_DIR,
                out_root=out_root,
                run_id="ut-mock-001",
                mock=True,
                display_prefix="outputs/compat/ut-mock-001",
            )
            matrix = res["matrix"]
            self.assertEqual(matrix["schema_version"], "1.0.0")
            self.assertEqual(matrix["mode"], "mock")
            self.assertEqual(matrix["project"], "netsight-eda")
            self.assertEqual(matrix["golden_version"], "1.0.0")
            self.assertEqual(matrix["golden_sha256"], self.golden.sha256)
            self.assertEqual(matrix["scoring_spec_version"], scoring_mod.SCORING_SPEC_VERSION)
            self.assertEqual(len(matrix["cases"]), 3)
            self.assertEqual(sum(c["question_count"] for c in matrix["cases"]), 43)
            self.assertEqual(matrix["compat_summary"]["verified_vendor_count"], 1)
            self.assertEqual(matrix["compat_summary"]["verified_vendors"], ["MockDeterministic"])
            self.assertEqual(matrix["compat_summary"]["failed_vendors"], [])
            p = matrix["providers"][0]
            self.assertEqual(p["provider_id"], "mock_deterministic")
            self.assertTrue(p["verified_pass"])
            self.assertEqual(p["status"], "ok")
            self.assertEqual(p["questions_total"], 43)
            self.assertEqual(p["questions_correct"], 43)
            self.assertAlmostEqual(p["overall_score"], 1.0)
            self.assertAlmostEqual(p["answer_accuracy"], 1.0)
            self.assertAlmostEqual(p["refusal_accuracy"], 1.0)
            self.assertAlmostEqual(p["evidence_rate"], 1.0)
            self.assertAlmostEqual(p["tool_compliance"], 1.0)
            self.assertEqual(len(p["cases"]), 3)
            for cm in p["cases"]:
                self.assertEqual(cm["pass_rate"], 1.0)
                self.assertEqual(cm["status"], "ok")
            self.assertEqual(p["log_path"], "outputs/compat/ut-mock-001/providers/mock_deterministic/per_question.jsonl")
            self.assertNotIn(str(tmp_path), json.dumps(matrix, ensure_ascii=False))

            run_dir = out_root / "ut-mock-001"
            for rel in (
                "compat_matrix.json",
                "compat_matrix.md",
                "run_manifest.json",
                "providers/mock_deterministic/summary.json",
                "providers/mock_deterministic/per_question.jsonl",
            ):
                self.assertTrue((run_dir / rel).is_file(), rel)
            raw_files = list((run_dir / "providers" / "mock_deterministic" / "raw").glob("*.json"))
            self.assertEqual(len(raw_files), 43)
            lines = [l for l in (run_dir / "providers" / "mock_deterministic" / "per_question.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(len(lines), 43)
            first = json.loads(lines[0])
            for k in ("question_id", "case_id", "category", "should_refuse", "fact_hit_ratio", "tool_score", "fact_score", "evidence_score", "refusal_score", "q_score", "correct", "matched_facts", "missed_facts", "fabricated_citations", "error"):
                self.assertIn(k, first)

            md = (run_dir / "compat_matrix.md").read_text(encoding="utf-8")
            for col in ("厂商", "模型名", "模型版本", "运行命令", "case01 通过率", "case02 通过率", "case03 通过率", "拒答准确率", "证据引用率", "平均耗时(ms)", "日志路径", "验证通过"):
                self.assertIn(col, md)
            self.assertIn("兼容性加分厂商数 = 1", md)

            manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["run_id"], "ut-mock-001")
            self.assertEqual(manifest["golden_sha256"], self.golden.sha256)
            self.assertEqual(manifest["mode"], "mock")

            for f in run_dir.rglob("*"):
                if f.is_file() and f.suffix in (".json", ".jsonl", ".md", ".txt"):
                    txt = f.read_text(encoding="utf-8", errors="replace")
                    self.assertEqual(_scan_text(txt, extra_forbidden=[str(tmp_path), str(REPO_ROOT)]), [], f.name)

            summary = score_mod.rescore_file(
                golden_path=GOLDEN_PATH,
                per_question_path=run_dir / "providers" / "mock_deterministic" / "per_question.jsonl",
                cases_dir=CASES_DIR,
            )
            self.assertEqual(summary["status"], "ok")
            self.assertEqual(summary["records_scored"], 43)
            self.assertAlmostEqual(summary["overall_score"], 1.0)
            self.assertEqual(summary["questions_correct"], 43)
            self.assertTrue(summary["verified_pass"])

    # ------------------------------------------------------------------
    # 11) 多厂商 mock 矩阵 + providers 安全校验
    # ------------------------------------------------------------------
    def test_multi_provider_mock_matrix_and_provider_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            providers = {
                "schema_version": "1.0.0",
                "providers": [
                    {"id": "alpha", "vendor": "AlphaLab", "model": "alpha-1", "base_url": "https://alpha.example.com/v1", "api_key_env": "ALPHA_API_KEY"},
                    {"id": "beta", "vendor": "BetaAI", "model": "beta-2", "model_version": "beta-2", "base_url": "https://beta.example.com/v1", "api_key_env": "BETA_API_KEY"},
                ],
            }
            pfile = tmp_path / "providers.json"
            pfile.write_text(json.dumps(providers), encoding="utf-8")
            res = cm_mod.run_compat_matrix(
                providers_file=pfile,
                golden_path=GOLDEN_PATH,
                cases_dir=CASES_DIR,
                out_root=tmp_path / "out",
                run_id="ut-multi-001",
                mock=True,
            )
            matrix = res["matrix"]
            self.assertEqual(matrix["compat_summary"]["verified_vendor_count"], 2)
            self.assertEqual(matrix["compat_summary"]["verified_vendors"], ["AlphaLab", "BetaAI"])
            self.assertEqual([p["vendor"] for p in matrix["providers"]], ["AlphaLab", "BetaAI"])
            self.assertIn("AlphaLab", res["markdown"])
            self.assertIn("BetaAI", res["markdown"])

            bad = copy.deepcopy(providers)
            bad["providers"][0]["api_key"] = "plain-inline-secret-value"
            bad_file = tmp_path / "bad_providers.json"
            bad_file.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError):
                rp_mod.load_provider_configs(bad_file)

    # ------------------------------------------------------------------
    # 12) MCP Server 协议与工具调用（以 python -m netsight.mcp.server 运行）
    # ------------------------------------------------------------------
    def test_mcp_server_protocol_and_tools(self) -> None:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC_DIR) + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        project_rel = "cases/case01_basic_power_led/project"
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "unittest", "version": "1.0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "netsight_inspect", "arguments": {"rules": False}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "netsight_tool", "arguments": {"tool": "list_floating", "arguments": {}}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "netsight_tool", "arguments": {"tool": "find_net", "arguments": {"query": "SPI_MOSI"}}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "ping"},
        ]
        payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "netsight.mcp.server", "--project", project_rel],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=str(REPO_ROOT),
            env=env,
            timeout=40,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[:500])
        lines = [l for l in proc.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 7, f"期望 7 条响应（通知无响应），实际 {len(lines)}")
        resps = {r["id"]: r for r in (json.loads(l) for l in lines)}
        self.assertEqual(resps[1]["result"]["serverInfo"]["name"], "netsight-eda-mcp")
        self.assertIn("tools", resps[1]["result"]["capabilities"])
        tool_names = [t["name"] for t in resps[2]["result"]["tools"]]
        self.assertEqual(tool_names, ["netsight_inspect", "netsight_tool", "netsight_locate"])
        self.assertEqual(resps[7]["result"], {})

        inspect_payload = json.loads(resps[3]["result"]["content"][0]["text"])
        self.assertFalse(resps[3]["result"]["isError"])
        self.assertTrue(inspect_payload["ok"])
        self.assertEqual(inspect_payload["summary"]["component_count"], 11)
        self.assertEqual(inspect_payload["summary"]["floating_pins"], ["U2.7"])

        float_payload = json.loads(resps[4]["result"]["content"][0]["text"])
        self.assertFalse(resps[4]["result"]["isError"])
        self.assertTrue(float_payload["ok"])
        self.assertEqual(float_payload["tool"], "list_floating")
        self.assertTrue(float_payload["evidences"])

        miss_payload = json.loads(resps[5]["result"]["content"][0]["text"])
        self.assertFalse(miss_payload["data"]["found"])
        self.assertIn("error", resps[6])
        self.assertEqual(resps[6]["error"]["code"], -32602)

    # ------------------------------------------------------------------
    # 13) 新增源码与文档隐私自检
    # ------------------------------------------------------------------
    def test_eval_and_mcp_sources_privacy_scan(self) -> None:
        targets: list[Path] = []
        for d in (SRC_DIR / "netsight" / "eval", SRC_DIR / "netsight" / "mcp", REPO_ROOT / "skills"):
            if d.is_dir():
                for f in d.rglob("*"):
                    if f.is_file() and f.suffix in (".py", ".md", ".json", ".txt"):
                        targets.append(f)
        for single in (
            REPO_ROOT / "docs" / "netlist_cross_check.md",
            REPO_ROOT / "scripts" / "netlist_cross_check.py",
            Path(__file__).resolve(),
        ):
            if single.is_file():
                targets.append(single)
        self.assertTrue(targets)
        for f in targets:
            txt = f.read_text(encoding="utf-8", errors="replace")
            if f.name == "test_eval_scoring.py":
                self.assertIsNone(re.search(r"\bsk-[A-Za-z0-9]{16,}\b", txt))
                continue
            self.assertEqual(_scan_text(txt), [], str(f))

    # ------------------------------------------------------------------
    # 14) 多厂商模板安全加载 + 三案一键复现脚本回归
    # ------------------------------------------------------------------
    def test_multivendor_template_and_run_all_cases(self) -> None:
        multi = REPO_ROOT / "providers.multi_vendor.example.json"
        self.assertTrue(multi.is_file())
        cfgs = rp_mod.load_provider_configs(multi)
        self.assertGreaterEqual(len(cfgs), 5)
        self.assertIn("deepseek", [c.id for c in cfgs])

        script = REPO_ROOT / "cases" / "run_all_cases.py"
        self.assertTrue(script.is_file())
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC_DIR) + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, str(script), "--skip-mock"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[:400] + proc.stdout[-400:])
        self.assertIn("ALL PASS", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
