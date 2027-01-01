#!/usr/bin/env python3
"""NetSight 图鉴 — 三案一键复现套件（纯 Python 标准库，只读）。

一条命令按顺序完成 5 项验证（本脚本只读仓库与工程，不修改任何工程文件）：
  1. 三套真实 .eprj3 工程离线解析，并与 `expected/expected_summary.json` 逐字段核对；
  2. CAL-07：官方 Protel2 网表 vs 自研 SchematicGraph 的 100% 电气等价校验（复用 scripts/netlist_cross_check.py）；
  3. `rule_checks()` 种子缺陷精准命中校验（case01=1 / case02=2 / case03=4，零误报）；
  4. 精选高频审图工具示范输出（case02 跨页 I2C_SDA、case03 原生总线 DATA[0:3] 等）；
  5. 调用 `netsight.eval.compat_matrix --mock` 完成 43 题全链路复现（输出写入系统临时目录，不污染仓库）。

用法示例：
    python cases/run_all_cases.py
    python cases/run_all_cases.py --case case02_multipage_mcu_sensor
    python cases/run_all_cases.py --skip-mock --out outputs/repro_report.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

CASE_ORDER = [
    "case01_basic_power_led",
    "case02_multipage_mcu_sensor",
    "case03_hierarchy_bus_audit",
]
EXPECTED_RULE_COUNTS = {
    "case01_basic_power_led": 1,
    "case02_multipage_mcu_sensor": 2,
    "case03_hierarchy_bus_audit": 4,
}
SUMMARY_KEYS = [
    "sheet_count",
    "sheets",
    "component_count",
    "designators",
    "net_count",
    "nets",
    "bus_count",
    "buses",
    "floating_pin_count",
    "floating_pins",
    "no_connect_pin_count",
    "unattached_label_count",
]
MOCK_RUN_ID = "run-all-cases-mock"


def find_repo_root(explicit: str | None = None) -> Path:
    """定位 Netsight-EDA 仓库根目录：--repo / 环境变量 / 当前目录 / 脚本所在目录及其父目录。"""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_repo = os.environ.get("NETSIGHT_REPO", "").strip()
    if env_repo:
        candidates.append(Path(env_repo))
    here = Path(__file__).resolve()
    candidates.append(Path.cwd())
    candidates.extend(here.parents)
    for cand in candidates:
        try:
            root = cand.expanduser().resolve()
        except OSError:
            continue
        if (root / "src" / "netsight").is_dir() and (root / "cases" / "golden_qa_v1.json").is_file():
            return root
    raise FileNotFoundError(
        "未找到 Netsight-EDA 仓库根目录（需包含 src/netsight 与 cases/golden_qa_v1.json）。"
        "请在仓库内运行，或使用 --repo 指定仓库根目录。"
    )


def _ensure_import_path(repo: Path) -> None:
    src = str(repo / "src")
    if src not in sys.path:
        sys.path.insert(0, src)


def _load_netlist_module(repo: Path) -> Any:
    path = repo / "scripts" / "netlist_cross_check.py"
    if not path.is_file():
        raise FileNotFoundError(f"缺少 {path.relative_to(repo).as_posix()}（CAL-07 交叉核对脚本）")
    spec = importlib.util.spec_from_file_location("netsight_netlist_cross_check", str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 scripts/netlist_cross_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _norm_list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        return []
    return sorted((str(v) for v in value))


def check_case_summary(case_id: str, repo: Path, graph: Any) -> dict[str, Any]:
    case_dir = repo / "cases" / case_id
    expected = json.loads((case_dir / "expected" / "expected_summary.json").read_text(encoding="utf-8"))
    actual = graph.to_summary_dict()
    mismatches: dict[str, Any] = {}
    for key in SUMMARY_KEYS:
        if key not in expected:
            continue
        exp_v = expected[key]
        act_v = actual.get(key)
        if isinstance(exp_v, list) and isinstance(act_v, list):
            if _norm_list(exp_v) != _norm_list(act_v):
                mismatches[key] = {"expected": exp_v, "actual": act_v}
        elif exp_v != act_v:
            mismatches[key] = {"expected": exp_v, "actual": act_v}
    return {
        "case_id": case_id,
        "pass": not mismatches,
        "mismatches": mismatches,
        "sheets": actual.get("sheets"),
        "component_count": actual.get("component_count"),
        "net_count": actual.get("net_count"),
        "buses": actual.get("buses"),
        "floating_pins": actual.get("floating_pins"),
        "expected_component_count": expected.get("component_count"),
        "expected_net_count": expected.get("net_count"),
    }


def _rule_signature(finding: dict[str, Any]) -> str:
    payload = {
        "rule_id": finding.get("rule_id"),
        "severity": finding.get("severity"),
        "metadata": finding.get("metadata") or {},
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def check_rule_checks(case_id: str, repo: Path, suite: Any) -> dict[str, Any]:
    expected_path = repo / "cases" / case_id / "expected" / "expected_rules.json"
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    expected_data = expected.get("data") if isinstance(expected.get("data"), dict) else expected
    expected_findings = expected_data.get("findings") or []
    expected_count = int(expected_data.get("finding_count", len(expected_findings)))

    res = suite.rule_checks()
    actual_findings = list((res.data or {}).get("findings") or [])
    actual_count = int((res.data or {}).get("finding_count", len(actual_findings)))
    expected_sigs = sorted(_rule_signature(f) for f in expected_findings)
    actual_sigs = sorted(_rule_signature(f) for f in actual_findings)

    want_count = EXPECTED_RULE_COUNTS.get(case_id, expected_count)
    passed = bool(res.ok) and actual_count == expected_count == want_count and expected_sigs == actual_sigs
    return {
        "case_id": case_id,
        "pass": passed,
        "ok": bool(res.ok),
        "summary": res.summary,
        "expected_count": expected_count,
        "actual_count": actual_count,
        "expected_rule_ids": [f.get("rule_id") for f in expected_findings],
        "actual_rule_ids": [f.get("rule_id") for f in actual_findings],
        "exact_signature_match": expected_sigs == actual_sigs,
        "findings": [
            {"rule_id": f.get("rule_id"), "severity": f.get("severity"), "metadata": f.get("metadata") or {}}
            for f in actual_findings
        ],
    }


def _pin_refs(items: Any) -> list[str]:
    refs: list[str] = []
    if not isinstance(items, list):
        return refs
    for p in items:
        if not isinstance(p, dict):
            continue
        ref = p.get("ref") or (
            f"{p.get('designator')}.{p.get('pin_number')}" if p.get("designator") else ""
        )
        if ref:
            refs.append(str(ref))
    return refs


def run_demo_tools(case_id: str, suite: Any) -> dict[str, Any]:
    """执行该案例的代表性高频审图工具，并断言关键确定性事实。"""
    demos: list[dict[str, Any]] = []
    passed = True
    if case_id == "case01_basic_power_led":
        res = suite.call("list_floating", {})
        refs = _pin_refs((res.data or {}).get("floating_pins"))
        ok = bool(res.ok) and refs == ["U2.7"]
        demos.append(
            {
                "tool": "list_floating",
                "summary": res.summary,
                "facts": {"floating_pins": refs, "no_connect_pins": _pin_refs((res.data or {}).get("no_connect_pins"))},
                "pass": ok,
            }
        )
        passed = passed and ok
    elif case_id == "case02_multipage_mcu_sensor":
        res_cross = suite.call("cross_page_nets", {})
        cross_nets = (res_cross.data or {}).get("nets") or []
        target = next((n for n in cross_nets if n.get("net") == "I2C_SDA"), None)
        cross_names = sorted(str(n.get("net")) for n in cross_nets if isinstance(n, dict))
        ok_cross = bool(res_cross.ok) and target is not None and sorted(target.get("sheets") or []) == ["MCU", "Sensor"]
        demos.append(
            {
                "tool": "cross_page_nets",
                "summary": res_cross.summary,
                "facts": {
                    "cross_page_count": (res_cross.data or {}).get("cross_page_count"),
                    "cross_page_nets": cross_names,
                    "I2C_SDA_sheets": (target or {}).get("sheets"),
                    "I2C_SDA_fanout": (target or {}).get("fanout"),
                },
                "pass": ok_cross,
            }
        )
        res_find = suite.call("find_net", {"query": "I2C_SDA"})
        pins = _pin_refs((res_find.data or {}).get("pins"))
        ok_find = bool(res_find.ok) and bool((res_find.data or {}).get("found")) and sorted(pins) == ["R3.2", "U2.5", "U3.5"]
        demos.append(
            {
                "tool": "find_net(query=I2C_SDA)",
                "summary": res_find.summary,
                "facts": {"sheets": (res_find.data or {}).get("sheets"), "fanout": (res_find.data or {}).get("fanout"), "pins": pins},
                "pass": ok_find,
            }
        )
        passed = passed and ok_cross and ok_find
    elif case_id == "case03_hierarchy_bus_audit":
        res = suite.call("find_net", {"query": "DATA[0:3]"})
        data = res.data or {}
        members = list(data.get("members") or [])
        member_details = {m.get("net"): _pin_refs(m.get("pins")) for m in (data.get("member_details") or []) if isinstance(m, dict)}
        ok = (
            bool(res.ok)
            and bool(data.get("found"))
            and data.get("bus_name") == "DATA[0:3]"
            and int(data.get("width") or 0) == 4
            and members == ["DATA0", "DATA1", "DATA2", "DATA3"]
            and sorted(member_details.get("DATA1", [])) == ["J2.2", "J3.2"]
        )
        demos.append(
            {
                "tool": "find_net(query=DATA[0:3])",
                "summary": res.summary,
                "facts": {
                    "bus_name": data.get("bus_name"),
                    "width": data.get("width"),
                    "members": members,
                    "DATA1_pins": member_details.get("DATA1"),
                },
                "pass": ok,
            }
        )
        passed = passed and ok
    return {"case_id": case_id, "pass": passed, "demos": demos}


def run_mock_matrix(repo: Path, timeout_sec: int = 300) -> dict[str, Any]:
    """以子进程调用 `python -m netsight.eval.compat_matrix --mock`，输出仅写系统临时目录。"""
    env = os.environ.copy()
    src = str(repo / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    with tempfile.TemporaryDirectory(prefix="netsight_run_all_cases_") as tmp:
        out_root = Path(tmp) / "compat"
        cmd = [
            sys.executable,
            "-m",
            "netsight.eval.compat_matrix",
            "--mock",
            "--golden",
            "cases/golden_qa_v1.json",
            "--cases",
            "cases",
            "--out",
            str(out_root),
            "--run-id",
            MOCK_RUN_ID,
        ]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(repo),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
                check=False,
            )
        except Exception as exc:
            return {"pass": False, "error": f"启动 compat_matrix 失败: {exc}"}
        if proc.returncode != 0:
            return {
                "pass": False,
                "error": f"compat_matrix 退出码 {proc.returncode}",
                "stderr": (proc.stderr or "").strip()[:400],
            }
        matrix_path = out_root / MOCK_RUN_ID / "compat_matrix.json"
        if not matrix_path.is_file():
            return {"pass": False, "error": "未找到 compat_matrix.json 输出"}
        matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
        providers = matrix.get("providers") or []
        if not providers:
            return {"pass": False, "error": "compat_matrix.json 无 providers 记录"}
        p = providers[0]
        cases = [
            {
                "case_id": c.get("case_id"),
                "questions_total": c.get("questions_total"),
                "questions_correct": c.get("questions_correct"),
                "pass_rate": c.get("pass_rate"),
                "answer_accuracy": c.get("answer_accuracy"),
                "refusal_accuracy": c.get("refusal_accuracy"),
                "evidence_rate": c.get("evidence_rate"),
            }
            for c in (p.get("cases") or [])
        ]
        ok = (
            matrix.get("mode") == "mock"
            and bool(p.get("verified_pass"))
            and int(p.get("questions_total") or 0) == 43
            and int(p.get("questions_correct") or 0) == 43
            and abs(float(p.get("overall_score") or 0.0) - 1.0) < 1e-9
            and abs(float(p.get("answer_accuracy") or 0.0) - 1.0) < 1e-9
            and abs(float(p.get("refusal_accuracy") or 0.0) - 1.0) < 1e-9
            and abs(float(p.get("evidence_rate") or 0.0) - 1.0) < 1e-9
            and abs(float(p.get("tool_compliance") or 0.0) - 1.0) < 1e-9
            and len(cases) == 3
            and all(c.get("pass_rate") == 1.0 for c in cases)
        )
        return {
            "pass": bool(ok),
            "mode": matrix.get("mode"),
            "run_id": matrix.get("run_id"),
            "provider_id": p.get("provider_id"),
            "vendor": p.get("vendor"),
            "model": p.get("model"),
            "model_version_reported": p.get("model_version_reported"),
            "questions_total": p.get("questions_total"),
            "questions_correct": p.get("questions_correct"),
            "overall_score": p.get("overall_score"),
            "answer_accuracy": p.get("answer_accuracy"),
            "refusal_accuracy": p.get("refusal_accuracy"),
            "evidence_rate": p.get("evidence_rate"),
            "tool_compliance": p.get("tool_compliance"),
            "verified_pass": bool(p.get("verified_pass")),
            "verified_vendor_count": (matrix.get("compat_summary") or {}).get("verified_vendor_count"),
            "cases": cases,
            "mock_output_note": "本次 --mock 矩阵输出写入系统临时目录并在校验后自动清理（不污染仓库）",
        }


def run_all(
    repo: Path,
    case_ids: list[str] | None = None,
    *,
    skip_mock: bool = False,
) -> dict[str, Any]:
    _ensure_import_path(repo)
    from netsight.agent.chat_adapter import redact_secrets
    from netsight.graph import SchematicGraph
    from netsight.parser import parse_eprj3_project
    from netsight.tools import SchematicToolSuite

    selected = [c for c in CASE_ORDER if not case_ids or c in case_ids]
    unknown = [c for c in (case_ids or []) if c not in CASE_ORDER]
    if unknown:
        raise ValueError(f"未知案例 ID: {unknown}；可选: {CASE_ORDER}")

    graphs: dict[str, Any] = {}
    suites: dict[str, Any] = {}
    for cid in selected:
        proj_dir = repo / "cases" / cid / "project"
        if not proj_dir.is_dir():
            raise FileNotFoundError(f"缺少工程目录: {proj_dir.relative_to(repo).as_posix()}")
        graphs[cid] = SchematicGraph.from_project(parse_eprj3_project(proj_dir))
        suites[cid] = SchematicToolSuite(graphs[cid])

    steps: dict[str, Any] = {}
    steps["parse_summary"] = [check_case_summary(cid, repo, graphs[cid]) for cid in selected]

    netlist_mod = _load_netlist_module(repo)
    netlist_rows = []
    for cid in selected:
        info = netlist_mod.analyze_case(repo / "cases" / cid)
        rates = info.get("rates") or {}
        counts = info.get("counts") or {}
        checks = info.get("checks") or {}
        passed = bool(rates.get("netlist_equivalent")) and not info.get("net_differences")
        netlist_rows.append(
            {
                "case_id": cid,
                "pass": passed,
                "official_components": counts.get("official_components"),
                "graph_components": counts.get("graph_components"),
                "official_nets": counts.get("official_nets"),
                "graph_nets": counts.get("graph_nets"),
                "official_pin_entries": counts.get("official_pin_entries"),
                "graph_pin_entries": counts.get("graph_pin_entries"),
                "exact_net_matches": checks.get("exact_net_matches"),
                "pins_matched": checks.get("pins_matched"),
                "pins_union": checks.get("pins_union"),
                "net_name_set_consistency": rates.get("net_name_set_consistency"),
                "net_pin_exact_rate": rates.get("net_pin_exact_rate"),
                "pin_entry_exact_rate": rates.get("pin_entry_exact_rate"),
            }
        )
    steps["netlist_equivalence"] = netlist_rows

    steps["rule_checks"] = [check_rule_checks(cid, repo, suites[cid]) for cid in selected]
    steps["demo_tools"] = [run_demo_tools(cid, suites[cid]) for cid in selected]

    if skip_mock:
        steps["mock_matrix"] = {"skipped": True, "pass": True}
    else:
        steps["mock_matrix"] = run_mock_matrix(repo)

    pass_flags = {
        "parse_summary": all(r["pass"] for r in steps["parse_summary"]),
        "netlist_equivalence": all(r["pass"] for r in steps["netlist_equivalence"]),
        "rule_checks": all(r["pass"] for r in steps["rule_checks"]),
        "demo_tools": all(r["pass"] for r in steps["demo_tools"]),
        "mock_matrix": bool(steps["mock_matrix"].get("pass")),
    }
    if skip_mock:
        pass_flags["mock_matrix"] = True

    stats = {
        "netlist_components": sum(int(r.get("official_components") or 0) for r in netlist_rows),
        "netlist_nets": sum(int(r.get("official_nets") or 0) for r in netlist_rows),
        "netlist_pins_matched": sum(int(r.get("pins_matched") or 0) for r in netlist_rows),
        "netlist_pins_union": sum(int(r.get("pins_union") or 0) for r in netlist_rows),
        "rule_counts": {r["case_id"]: r["actual_count"] for r in steps["rule_checks"]},
    }
    return {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo": repo.name,
        "selected_cases": selected,
        "skip_mock": bool(skip_mock),
        "steps": steps,
        "pass_flags": pass_flags,
        "stats": stats,
        "all_pass": all(pass_flags.values()),
        "redact": redact_secrets,
    }


def render_report(result: dict[str, Any]) -> str:
    """渲染脱敏中文 Markdown 复现报告（全部使用仓库相对路径，无本机绝对路径）。"""
    steps = result["steps"]
    stats = result["stats"]
    mock = steps["mock_matrix"]
    lines: list[str] = [
        "# NetSight 图鉴 — 三案一键复现报告",
        "",
        f"- **生成时间**：{result['generated_at']}",
        f"- **仓库**：`{result['repo']}`（只读运行；本报告不含任何本机绝对路径）",
        f"- **覆盖案例**：{', '.join(result['selected_cases'])}",
        f"- **总体结论**：**{'全部通过 ✅' if result['all_pass'] else '存在失败项 ❌'}**",
        "",
        "## 1. 检查项总览",
        "",
        "| 序号 | 检查项 | 状态 | 关键指标 |",
        "| --- | --- | --- | --- |",
    ]
    flags = result["pass_flags"]
    lines.append(
        f"| 1 | 工程解析 vs `expected_summary.json` | {'PASS' if flags['parse_summary'] else 'FAIL'} | "
        f"{sum(1 for r in steps['parse_summary'] if r['pass'])}/{len(steps['parse_summary'])} 案例逐字段一致 |"
    )
    lines.append(
        f"| 2 | CAL-07 官方 Protel2 网表等价 | {'PASS' if flags['netlist_equivalence'] else 'FAIL'} | "
        f"{sum(1 for r in steps['netlist_equivalence'] if r['pass'])}/{len(steps['netlist_equivalence'])} 案例；"
        f"器件 {stats['netlist_components']}、网络 {stats['netlist_nets']}、引脚条目 {stats['netlist_pins_matched']}/{stats['netlist_pins_union']} 一致 |"
    )
    rule_counts_text = " / ".join(f"{cid.split('_')[0]}={cnt}" for cid, cnt in stats["rule_counts"].items())
    lines.append(
        f"| 3 | `rule_checks` 种子缺陷精准命中 | {'PASS' if flags['rule_checks'] else 'FAIL'} | "
        f"{rule_counts_text}（与 expected_rules 精确一致、0 误报） |"
    )
    demo_count = sum(len(d["demos"]) for d in steps["demo_tools"])
    lines.append(
        f"| 4 | 高频审图工具示范输出 | {'PASS' if flags['demo_tools'] else 'FAIL'} | {demo_count} 条示范调用全部命中关键事实 |"
    )
    if mock.get("skipped"):
        lines.append("| 5 | 43 题 `--mock` 全链路 | SKIPPED | `--skip-mock` 已跳过 |")
    else:
        lines.append(
            f"| 5 | 43 题 `--mock` 全链路 | {'PASS' if flags['mock_matrix'] else 'FAIL'} | "
            f"{mock.get('questions_correct', 0)}/{mock.get('questions_total', 0)} 全对；"
            f"overall_score={mock.get('overall_score')}；verified_pass={mock.get('verified_pass')} |"
        )

    lines.extend(["", "## 2. 逐案摘要核对（vs `expected/expected_summary.json`）", ""])
    lines.append("| 案例 | 状态 | 图页 | 器件数 | 网络数 | 总线 | 悬空引脚 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for r in steps["parse_summary"]:
        lines.append(
            f"| `{r['case_id']}` | {'PASS' if r['pass'] else 'FAIL'} | {', '.join(r.get('sheets') or [])} | "
            f"{r.get('component_count')} | {r.get('net_count')} | {', '.join(r.get('buses') or []) or '—'} | "
            f"{', '.join(r.get('floating_pins') or []) or '无'} |"
        )
    mism = [r for r in steps["parse_summary"] if r["mismatches"]]
    if mism:
        lines.extend(["", "差异明细：", "", "```json", json.dumps({r["case_id"]: r["mismatches"] for r in mism}, ensure_ascii=False, indent=2), "```"])

    lines.extend(["", "## 3. CAL-07 官方 Protel2 网表 100% 电气等价", ""])
    lines.append("| 案例 | 状态 | 器件(官方/图谱) | 网络(官方/图谱) | 官方引脚条目 | 图谱引脚条目 | 精确匹配网络 | 引脚匹配/并集 | 网络名一致率 | 网络成员精确率 | 引脚条目精确率 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in steps["netlist_equivalence"]:
        lines.append(
            f"| `{r['case_id']}` | {'PASS' if r['pass'] else 'FAIL'} | {r['official_components']}/{r['graph_components']} | "
            f"{r['official_nets']}/{r['graph_nets']} | {r['official_pin_entries']} | {r['graph_pin_entries']} | "
            f"{r['exact_net_matches']}/{r['official_nets']} | {r['pins_matched']}/{r['pins_union']} | "
            f"{int(round(100 * float(r['net_name_set_consistency'])))}% | {int(round(100 * float(r['net_pin_exact_rate'])))}% | "
            f"{int(round(100 * float(r['pin_entry_exact_rate'])))}% |"
        )

    lines.extend(["", "## 4. 确定性规则体检 `rule_checks`（种子缺陷 + 0 误报）", ""])
    for r in steps["rule_checks"]:
        lines.append(
            f"### `{r['case_id']}` — {'PASS' if r['pass'] else 'FAIL'}（期望 {r['expected_count']} 项 / 实际 {r['actual_count']} 项）"
        )
        lines.append("")
        lines.append(f"> {r['summary']}")
        lines.append("")
        for f in r["findings"]:
            lines.append(f"- `{f['rule_id']}`（{f['severity']}）：`{json.dumps(f['metadata'], ensure_ascii=False)}`")
        lines.append("")

    lines.extend(["## 5. 精选高频审图工具示范输出", ""])
    for group in steps["demo_tools"]:
        lines.append(f"### `{group['case_id']}` — {'PASS' if group['pass'] else 'FAIL'}")
        lines.append("")
        for demo in group["demos"]:
            lines.append(f"- **`{demo['tool']}`**（{'PASS' if demo['pass'] else 'FAIL'}）：{demo['summary']}")
            lines.append(f"  - 关键事实：`{json.dumps(demo['facts'], ensure_ascii=False)}`")
        lines.append("")

    lines.extend(["## 6. 43 题 `--mock` 全链路复现（`netsight.eval.compat_matrix`）", ""])
    if mock.get("skipped"):
        lines.append("本次运行使用了 `--skip-mock`，未执行评测矩阵全链路。")
    elif mock.get("error"):
        lines.append(f"执行失败：`{mock['error']}`")
    else:
        lines.extend(
            [
                f"- **模式**：`{mock.get('mode')}`（确定性本地 Mock 适配器，基于每题 `expected_tool_calls` 驱动真实工具链；**非真实大模型成绩**）",
                f"- **Provider**：`{mock.get('provider_id')}` / {mock.get('vendor')} / `{mock.get('model')}`（reported: `{mock.get('model_version_reported')}`）",
                f"- **题目**：{mock.get('questions_correct')}/{mock.get('questions_total')} 全对；"
                f"overall_score={mock.get('overall_score')}，answer_accuracy={mock.get('answer_accuracy')}，"
                f"refusal_accuracy={mock.get('refusal_accuracy')}，evidence_rate={mock.get('evidence_rate')}，tool_compliance={mock.get('tool_compliance')}",
                f"- **verified_pass**：{mock.get('verified_pass')}；兼容性加分厂商数（mock 校验）：{mock.get('verified_vendor_count')}",
                "",
                "| 案例 | 通过率 | 正确/总数 | 可答准确率 | 拒答准确率 | 证据引用率 |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for c in mock.get("cases") or []:
            lines.append(
                f"| `{c['case_id']}` | {int(round(100 * float(c.get('pass_rate') or 0)))}% | "
                f"{c.get('questions_correct')}/{c.get('questions_total')} | {c.get('answer_accuracy')} | "
                f"{c.get('refusal_accuracy')} | {c.get('evidence_rate')} |"
            )
        lines.extend(["", f"> {mock.get('mock_output_note', '')}", ""])

    lines.extend(
        [
            "## 7. 结论与边界",
            "",
            "- 本套件全程**只读**：不修改任何 `.eprj3` 工程与仓库文件；`--mock` 输出仅写入系统临时目录并自动清理。",
            "- 本报告中的 43/43 为 `--mock` 确定性链路复现，不代表真实大模型成绩；真实多厂商跑批结果请以 `outputs/compat/<run_id>/compat_matrix.md` 为准。",
            f"- 总体结论：**{'ALL PASS' if result['all_pass'] else 'FAILED'}**",
            "",
        ]
    )
    return result["redact"]("\n".join(lines))


def print_summary(result: dict[str, Any]) -> None:
    steps = result["steps"]
    flags = result["pass_flags"]
    stats = result["stats"]
    mock = steps["mock_matrix"]
    print("=" * 78)
    print("NetSight 图鉴 — 三案一键复现套件（只读 / 零依赖 Python 标准库）")
    print(f"仓库: {result['repo']}  |  覆盖案例: {', '.join(result['selected_cases'])}")
    print("=" * 78)

    def mark(ok: bool) -> str:
        return "PASS" if ok else "FAIL"

    print(
        f"[1/5] 工程解析 vs expected_summary ............ {mark(flags['parse_summary'])}  "
        f"{sum(1 for r in steps['parse_summary'] if r['pass'])}/{len(steps['parse_summary'])} 案例一致"
    )
    for r in steps["parse_summary"]:
        print(
            f"      - {r['case_id']}: {', '.join(r.get('sheets') or [])} | 器件 {r.get('component_count')} | "
            f"网络 {r.get('net_count')} | 悬空 {r.get('floating_pins') or '无'} | {mark(r['pass'])}"
        )
    print(
        f"[2/5] CAL-07 官方 Protel2 网表 100% 等价 ....... {mark(flags['netlist_equivalence'])}  "
        f"器件 {stats['netlist_components']} | 网络 {stats['netlist_nets']} | 引脚 {stats['netlist_pins_matched']}/{stats['netlist_pins_union']}"
    )
    for r in steps["netlist_equivalence"]:
        print(
            f"      - {r['case_id']}: 网络 {r['exact_net_matches']}/{r['official_nets']} 精确匹配 | "
            f"引脚 {r['pins_matched']}/{r['pins_union']} | {mark(r['pass'])}"
        )
    counts_text = " / ".join(f"{cid.split('_')[0]}={cnt}" for cid, cnt in stats["rule_counts"].items())
    print(f"[3/5] rule_checks 种子缺陷精准命中 ............ {mark(flags['rule_checks'])}  {counts_text}")
    for r in steps["rule_checks"]:
        ids = ", ".join(r["actual_rule_ids"])
        print(f"      - {r['case_id']}: 实际 {r['actual_count']} 项（期望 {r['expected_count']}）: {ids} | {mark(r['pass'])}")
    print(f"[4/5] 高频审图工具示范输出 .................... {mark(flags['demo_tools'])}", end="")
    demo_bits = []
    for group in steps["demo_tools"]:
        for d in group["demos"]:
            if group["case_id"] == "case02_multipage_mcu_sensor" and d["tool"].startswith("find_net"):
                demo_bits.append(f"case02 I2C_SDA pins={d['facts'].get('pins')}")
            elif group["case_id"] == "case03_hierarchy_bus_audit":
                demo_bits.append(f"case03 {d['facts'].get('bus_name')} width={d['facts'].get('width')} members={d['facts'].get('members')}")
            elif group["case_id"] == "case01_basic_power_led":
                demo_bits.append(f"case01 floating={d['facts'].get('floating_pins')}")
    print("  " + " | ".join(demo_bits) if demo_bits else "")
    for group in steps["demo_tools"]:
        for d in group["demos"]:
            print(f"      - [{group['case_id']}] {d['tool']}: {d['summary']}")
    if mock.get("skipped"):
        print("[5/5] 43 题 --mock 全链路 ..................... SKIP  (--skip-mock)")
    else:
        okm = bool(mock.get("pass"))
        print(
            f"[5/5] 43 题 --mock 全链路 ..................... {mark(okm)}  "
            f"{mock.get('questions_correct', 0)}/{mock.get('questions_total', 0)} 全对 | score={mock.get('overall_score')} | "
            f"verified_pass={mock.get('verified_pass')}"
        )
        if mock.get("error"):
            print(f"      ! {mock.get('error')}")
    print("-" * 78)
    print(f"最终结果: {'ALL PASS ✅ (5/5)' if result['all_pass'] else 'FAILED ❌'}")
    print("=" * 78)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    parser = argparse.ArgumentParser(
        prog="python cases/run_all_cases.py",
        description="NetSight 图鉴三案一键复现套件（只读）：摘要核对 + CAL-07 网表等价 + rule_checks + 示范工具 + 43 题 --mock 矩阵",
    )
    parser.add_argument("--repo", default="", help="可选：Netsight-EDA 仓库根目录（缺省自动从当前/脚本目录探测）")
    parser.add_argument("--case", default="", help="可选：仅运行单个案例（case01_basic_power_led / case02_multipage_mcu_sensor / case03_hierarchy_bus_audit）")
    parser.add_argument("--skip-mock", action="store_true", help="跳过第 5 步 43 题 --mock 全链路评测")
    parser.add_argument("--out", default="", help="可选：导出脱敏后的中文 Markdown 复现报告路径")
    args = parser.parse_args(argv)

    try:
        repo = find_repo_root(args.repo or None)
        case_ids = [args.case.strip()] if args.case.strip() else None
        result = run_all(repo, case_ids, skip_mock=args.skip_mock)
    except Exception as exc:
        print(f"[ERROR] 复现执行失败: {exc}", file=sys.stderr)
        return 1

    print_summary(result)
    if args.out:
        report = render_report(result)
        outp = Path(args.out).expanduser()
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(report, encoding="utf-8")
        print(f"已导出脱敏中文复现报告: {outp.name}（{len(report)} 字符）")
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
