#!/usr/bin/env python3
"""只读交叉核对脚本：嘉立创 EDA 官方导出的 Protel2 网表 vs 自研 SchematicGraph 解析结果。

用法（在 Netsight-EDA 仓库根目录执行）：
    PYTHONPATH=src python scripts/netlist_cross_check.py --cases cases
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from netsight.graph import SchematicGraph
from netsight.parser import parse_eprj3_project


def parse_protel_netlist(text: str) -> dict[str, Any]:
    """解析嘉立创 EDA 导出的 PROTEL NETLIST 2.0（组件块 [] + 网络块 ()）。"""
    lines = text.replace("\ufeff", "").splitlines()
    comp_blocks: list[list[str]] = []
    net_blocks: list[list[str]] = []
    mode: str | None = None
    buf: list[str] = []
    for raw in lines:
        s = raw.strip()
        if s == "[":
            mode, buf = "comp", []
            continue
        if s == "]":
            if mode == "comp":
                comp_blocks.append(buf)
            mode, buf = None, []
            continue
        if s == "(":
            mode, buf = "net", []
            continue
        if s == ")":
            if mode == "net":
                net_blocks.append(buf)
            mode, buf = None, []
            continue
        if mode is not None and s:
            # 官方导出文件含 \r\r\n 造成的空行，这里仅保留非空行
            buf.append(s)

    designators: list[str] = []
    for block in comp_blocks:
        for i, line in enumerate(block):
            if line == "DESIGNATOR" and i + 1 < len(block):
                designators.append(block[i + 1])
                break

    nets: dict[str, set[tuple[str, str]]] = {}
    for block in net_blocks:
        if not block:
            continue
        name = block[0].strip()
        pins: set[tuple[str, str]] = set()
        for line in block[1:]:
            if not line:
                continue
            token = line.split()[0].strip()
            if "-" not in token:
                continue
            designator, pin = token.split("-", 1)
            pins.add((designator.strip(), pin.strip()))
        nets[name] = pins
    return {"format": "Protel2", "designators": sorted(set(designators)), "nets": nets}


def analyze_case(case_dir: Path) -> dict[str, Any]:
    case_id = case_dir.name
    proj_dir = case_dir / "project"
    netlist_path = case_dir / "expected" / "official_netlist.net"
    summary_path = case_dir / "expected" / "expected_summary.json"
    official = parse_protel_netlist(netlist_path.read_text(encoding="utf-8", errors="replace"))
    summary = json.loads(summary_path.read_text(encoding="utf-8"))

    graph = SchematicGraph.from_project(parse_eprj3_project(proj_dir))
    graph_summary = graph.to_summary_dict()
    graph_nets: dict[str, set[tuple[str, str]]] = {
        name: {(p.designator, p.pin_number) for p in info.pins} for name, info in graph.nets.items()
    }

    off_names = set(official["nets"].keys())
    gr_names = set(graph_nets.keys())
    sum_names = set(summary.get("nets") or [])
    common = sorted(off_names & gr_names)
    only_off = sorted(off_names - gr_names)
    only_gr = sorted(gr_names - off_names)

    exact_nets = [n for n in common if official["nets"][n] == graph_nets[n]]
    diff_nets: list[dict[str, Any]] = []
    for n in common:
        if official["nets"][n] != graph_nets[n]:
            diff_nets.append(
                {
                    "net": n,
                    "only_in_official": sorted(f"{d}.{p}" for d, p in official["nets"][n] - graph_nets[n]),
                    "only_in_graph": sorted(f"{d}.{p}" for d, p in graph_nets[n] - official["nets"][n]),
                }
            )

    off_pins = {(n, d, p) for n, pins in official["nets"].items() for d, p in pins}
    gr_pins = {(n, d, p) for n, pins in graph_nets.items() for d, p in pins}
    matched_pins = off_pins & gr_pins
    union_pins = off_pins | gr_pins

    off_refs = set(official["designators"])
    gr_refs = set(graph_summary.get("designators") or [])
    comp_match = off_refs == gr_refs

    parsed_vs_summary = {
        "nets_equal_expected_summary": gr_names == sum_names,
        "sheet_count_equal": graph_summary["sheet_count"] == summary.get("sheet_count"),
        "sheets_equal": graph_summary["sheets"] == summary.get("sheets"),
        "component_count_equal": graph_summary["component_count"] == summary.get("component_count"),
        "designators_equal_expected_summary": graph_summary["designators"] == summary.get("designators"),
        "net_count_equal": graph_summary["net_count"] == summary.get("net_count"),
        "buses_equal": graph_summary["buses"] == summary.get("buses"),
        "floating_pins_equal": sorted(graph_summary["floating_pins"]) == sorted(summary.get("floating_pins") or []),
    }

    return {
        "case_id": case_id,
        "official_netlist": f"cases/{case_id}/expected/official_netlist.net",
        "counts": {
            "official_components": len(off_refs),
            "graph_components": len(gr_refs),
            "official_nets": len(off_names),
            "graph_nets": len(gr_names),
            "expected_summary_nets": len(sum_names),
            "official_pin_entries": len(off_pins),
            "graph_pin_entries": len(gr_pins),
        },
        "checks": {
            "components_exact_match": comp_match,
            "official_vs_graph_net_names_equal": off_names == gr_names,
            "graph_vs_expected_summary_net_names_equal": gr_names == sum_names,
            "official_vs_expected_summary_net_names_equal": off_names == sum_names,
            "common_nets": len(common),
            "exact_net_matches": len(exact_nets),
            "pins_matched": len(matched_pins),
            "pins_union": len(union_pins),
        },
        "rates": {
            "net_name_set_consistency": 1.0 if off_names == gr_names else (len(common) / len(off_names | gr_names) if (off_names | gr_names) else 1.0),
            "net_pin_exact_rate": (len(exact_nets) / len(common)) if common else 1.0,
            "pin_entry_exact_rate": (len(matched_pins) / len(union_pins)) if union_pins else 1.0,
            "netlist_equivalent": bool(comp_match and off_names == gr_names and len(exact_nets) == len(common) == len(off_names)),
        },
        "only_in_official_nets": only_off,
        "only_in_graph_nets": only_gr,
        "net_differences": diff_nets,
        "graph_vs_expected_summary": parsed_vs_summary,
        "graph_summary": {
            "sheets": graph_summary["sheets"],
            "component_count": graph_summary["component_count"],
            "net_count": graph_summary["net_count"],
            "buses": graph_summary["buses"],
            "floating_pins": graph_summary["floating_pins"],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NetSight CAL-07 官方 Protel2 网表 vs SchematicGraph 只读交叉核对")
    parser.add_argument("--cases", default="cases", help="cases 目录（相对仓库根目录或绝对路径）")
    parser.add_argument("--out", default="", help="可选：结果 JSON 输出路径")
    args = parser.parse_args(argv)

    cases_root = Path(args.cases)
    case_dirs = sorted(p for p in cases_root.iterdir() if p.is_dir() and (p / "expected" / "official_netlist.net").is_file())
    if not case_dirs:
        print("未找到任何包含 expected/official_netlist.net 的案例目录", file=sys.stderr)
        return 2
    results = [analyze_case(d) for d in case_dirs]
    summary = {
        "tool": "netlist_cross_check",
        "read_only": True,
        "cases_total": len(results),
        "all_equivalent": all(r["rates"]["netlist_equivalent"] for r in results),
        "overall_net_pin_exact_rate": min(r["rates"]["net_pin_exact_rate"] for r in results),
        "overall_pin_entry_exact_rate": min(r["rates"]["pin_entry_exact_rate"] for r in results),
        "cases": results,
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out:
        outp = Path(args.out)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["all_equivalent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
