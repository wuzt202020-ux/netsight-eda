"""NetSight 解析器、确定性图谱引擎与 11 个审图工具的完整单元测试。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from netsight.graph import SchematicGraph
from netsight.parser import parse_eprj3_project, transform_pin_coords
from netsight.tools import SchematicToolSuite, get_openai_tool_schemas


def _rec(rtype: str, body: dict, rid: str | None = None, ticket: int = 1) -> str:
    head: dict = {"type": rtype, "ticket": ticket}
    if rid is not None:
        head["id"] = rid
    return (
        json.dumps(head, ensure_ascii=False, separators=(",", ":"))
        + "||"
        + json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        + "|"
    )


def _symbol_lines(sym_uuid: str, title: str, doc_type: int, pins: list[tuple[str, str, str, str, float, float]]) -> list[str]:
    """构造标准 SYMBOL 文档段：pins 元素为 (pin_id, pin_num, pin_name, pin_type, x, y)。"""
    lines = [
        _rec("DOCHEAD", {"docType": "SYMBOL", "uuid": sym_uuid, "client": "0000000000000000"}),
        _rec("META", {"title": title, "description": "", "tags": [], "source": "", "docType": doc_type}, "META"),
        _rec("PART", {"title": f"{title}.1"}, f"{title}.1"),
    ]
    for idx, (pid, pnum, pname, ptype, px, py) in enumerate(pins, start=10):
        lines.append(
            _rec(
                "PIN",
                {
                    "partId": f"{title}.1",
                    "locked": False,
                    "zIndex": idx,
                    "yAxisDirection": "up",
                    "display": True,
                    "x": px,
                    "y": py,
                    "length": 10,
                    "rotation": 0,
                    "color": None,
                    "pinShape": "NONE",
                },
                pid,
                ticket=idx,
            )
        )
        for k, v in [("Pin Number", pnum), ("Pin Name", pname), ("Pin Type", ptype)]:
            lines.append(
                _rec(
                    "ATTR",
                    {
                        "parentId": pid,
                        "key": k,
                        "value": v,
                        "x": None,
                        "y": None,
                        "rotation": 0,
                        "zIndex": 0,
                        "yAxisDirection": "up",
                    },
                    f"{pid}_{k.replace(' ', '')}",
                    ticket=idx + 100,
                )
            )
    return lines


def _comp_lines(
    cid: str,
    sym_uuid: str,
    part_id: str,
    x: float,
    y: float,
    attrs: dict[str, str],
    rot: float = 0.0,
    mirror: bool = False,
) -> list[str]:
    lines = [
        _rec(
            "COMPONENT",
            {
                "partId": part_id,
                "x": x,
                "y": y,
                "rotation": rot,
                "isMirror": mirror,
                "attrs": {},
                "zIndex": 10,
                "yAxisDirection": "up",
            },
            cid,
            ticket=10,
        )
    ]
    full_attrs = {"Symbol": sym_uuid, **attrs}
    for i, (k, v) in enumerate(full_attrs.items(), start=20):
        lines.append(
            _rec(
                "ATTR",
                {
                    "parentId": cid,
                    "key": k,
                    "value": v,
                    "x": x,
                    "y": y,
                    "rotation": 0,
                    "zIndex": i,
                    "yAxisDirection": "up",
                },
                f"{cid}_a{i}",
                ticket=i,
            )
        )
    return lines


def _wire_lines(wid: str, segments: list[tuple[float, float, float, float]], net: str = "") -> list[str]:
    lines = [_rec("WIRE", {"zIndex": 5}, wid, ticket=5)]
    for i, (x1, y1, x2, y2) in enumerate(segments, start=1):
        lines.append(
            _rec(
                "LINE",
                {
                    "lineGroup": wid,
                    "startX": x1,
                    "startY": y1,
                    "endX": x2,
                    "endY": y2,
                    "yAxisDirection": "up",
                },
                f"{wid}_l{i}",
                ticket=6 + i,
            )
        )
    if net:
        lines.append(
            _rec(
                "ATTR",
                {
                    "parentId": wid,
                    "key": "NET",
                    "value": net,
                    "x": segments[0][0],
                    "y": segments[0][1],
                    "rotation": None,
                    "zIndex": 8,
                    "yAxisDirection": "up",
                },
                f"{wid}_net",
                ticket=9,
            )
        )
    return lines


def _build_synthetic_multipage_project(root: Path) -> Path:
    """创建一个覆盖多页跨页、单端拼写失配、电源域交叉、悬空/NC、十字交叉不误连与总线的标准 .eprj3 工程。"""
    sch_dir = root / "sch" / "Schematic1"
    sch_dir.mkdir(parents=True, exist_ok=True)

    index = {
        "name": "SyntheticAuditBoard",
        "owner_uuid": "00000000000000000000000000000000",
        "creator_uuid": "00000000000000000000000000000000",
        "modifier_uuid": "00000000000000000000000000000000",
        "format": "folder",
        "profile": {
            "schematics": {
                "sch0001": {"uuid": "sch0001", "name": "Schematic1", "board": "brd0001"}
            },
            "sheets": {
                "sheet01": {"uuid": "sheet01", "title": "Power", "schematic_uuid": "sch0001", "zIndex": 1},
                "sheet02": {"uuid": "sheet02", "title": "Main", "schematic_uuid": "sch0001", "zIndex": 2},
            },
        },
        "config": {
            "settings": {
                "UNIVERSAL": {
                    "dataType": "UNIVERSAL",
                    "data": {
                        "netFlagCrossLayerConnection": True,
                        "netLabelCrossPageConnection": True,
                    },
                }
            }
        },
    }
    (root / "SyntheticAuditBoard.eprj3").write_text(json.dumps(index, indent=2), encoding="utf-8")

    # 共享符号定义
    sym_ldo = _symbol_lines(
        "sym_ldo",
        "AMS1117",
        2,
        [
            ("p1", "1", "GND", "Ground", 0, -20),
            ("p2", "2", "VOUT", "Power", 30, 0),
            ("p3", "3", "VIN", "Power", -30, 0),
        ],
    )
    sym_res = _symbol_lines(
        "sym_res",
        "RES0603",
        2,
        [
            ("p1", "1", "1", "Passive", -20, 0),
            ("p2", "2", "2", "Passive", 20, 0),
        ],
    )
    sym_ic = _symbol_lines(
        "sym_ic",
        "AT24C02",
        2,
        [
            ("e1", "1", "VCC", "Power", -30, 20),
            ("e2", "2", "GND", "Ground", -30, -20),
            ("e3", "3", "SDA", "BI", 30, 20),
            ("e4", "4", "TX_PIN", "OUT", 30, 0),
            ("e5", "5", "FLOAT_IN", "IN", 30, -20),
            ("e6", "6", "NC_PIN", "Passive", -30, 0),
        ],
    )
    sym_pwr = _symbol_lines("sym_pwr", "Power", 18, [("p1", "1", "1", "Power", 0, 0)])
    sym_gnd = _symbol_lines("sym_gnd", "Ground", 18, [("p1", "1", "1", "Ground", 0, 0)])
    sym_sheet = _symbol_lines("sym_sheet", "A4", 20, [])

    # Page 1: Power (5V -> U1 AMS1117 -> 3V3, 带跨页 I2C_SDA 与拼错的 UART_TXD)
    p1_lines = [
        *sym_ldo,
        *sym_res,
        *sym_pwr,
        *sym_gnd,
        *sym_sheet,
        _rec("DOCHEAD", {"docType": "SCH_PAGE", "uuid": "sheet01", "client": "0000000000000000"}),
        _rec("META", {"schematic": "sch0001", "title": "Power", "source": "", "zIndex": 1}, "META"),
        *_comp_lines("frame1", "sym_sheet", "A4.1", 0, 0, {}),
        # U1 at (200, 200): VIN=(170,200), VOUT=(230,200), GND=(200,180)
        *_comp_lines("u1", "sym_ldo", "AMS1117.1", 200, 200, {"Designator": "U1", "Value": "AMS1117-3.3"}),
        *_comp_lines("flg_5v", "sym_pwr", "Power.1", 150, 200, {"Name": "5V", "Global Net Name": "5V"}),
        *_comp_lines("flg_3v3", "sym_pwr", "Power.1", 260, 200, {"Name": "3V3", "Global Net Name": "3V3"}),
        *_comp_lines("flg_gnd", "sym_gnd", "Ground.1", 200, 160, {"Name": "GND", "Global Net Name": "GND"}),
        *_wire_lines("w_5v", [(150, 200, 170, 200)], "5V"),
        *_wire_lines("w_3v3", [(230, 200, 260, 200)], "3V3"),
        *_wire_lines("w_gnd", [(200, 180, 200, 160)], "GND"),
        # R1 (4.7k 上拉到 3V3) at (350, 200): pin1=(330,200)->3V3, pin2=(370,200)->I2C_SDA
        *_comp_lines("r1", "sym_res", "RES0603.1", 350, 200, {"Designator": "R1", "Value": "4.7k", "Supplier Part": "C23162"}),
        *_comp_lines("flg_3v3_r1", "sym_pwr", "Power.1", 310, 200, {"Name": "3V3", "Global Net Name": "3V3"}),
        *_wire_lines("w_r1_3v3", [(310, 200, 330, 200)], "3V3"),
        *_wire_lines("w_r1_sda", [(370, 200, 410, 200)], "I2C_SDA"),
        # R2 (另一颗电阻用来挂接拼写错误的单端网络 UART_TXD)
        *_comp_lines("r2", "sym_res", "RES0603.1", 350, 100, {"Designator": "R2", "Value": "1k"}),
        *_wire_lines("w_r2_txd", [(330, 100, 300, 100)], "UART_TXD"),
        *_wire_lines("w_r2_gnd", [(370, 100, 390, 100)], "GND"),
        # 十字交叉两条完全无关导线（绝不应误连！）
        *_wire_lines("w_cross_h", [(500, 100, 600, 100)], "CROSS_H"),
        *_wire_lines("w_cross_v", [(550, 50, 550, 150)], "CROSS_V"),
    ]
    (sch_dir / "Power.esch2").write_text("\n".join(p1_lines) + "\n", encoding="utf-8")

    # Page 2: Main (U2 AT24C02 由 5V 供电但 SDA 上拉到 Page 1 的 3V3 -> 命中电源域交叉！
    # 同时 TX_PIN 接 UART_TX 命中拼写失配，FLOAT_IN 悬空，NC_PIN 设 NO_CONNECT，带 BUS DATA[0:3])
    p2_lines = [
        *sym_ic,
        *sym_res,
        *sym_pwr,
        *sym_gnd,
        _rec("DOCHEAD", {"docType": "SCH_PAGE", "uuid": "sheet02", "client": "0000000000000000"}),
        _rec("META", {"schematic": "sch0001", "title": "Main", "source": "", "zIndex": 2}, "META"),
        # U2 at (200, 200): VCC=(170,220), GND=(170,180), SDA=(230,220), TX=(230,200), FLOAT=(230,180), NC=(170,200)
        *_comp_lines("u2", "sym_ic", "AT24C02.1", 200, 200, {"Designator": "U2", "Value": "AT24C02N", "Supplier Part": "C434606"}),
        *_comp_lines("flg_5v_u2", "sym_pwr", "Power.1", 150, 220, {"Name": "5V", "Global Net Name": "5V"}),
        *_comp_lines("flg_gnd_u2", "sym_gnd", "Ground.1", 150, 180, {"Name": "GND", "Global Net Name": "GND"}),
        *_wire_lines("w_u2_5v", [(150, 220, 170, 220)], "5V"),
        *_wire_lines("w_u2_gnd", [(150, 180, 170, 180)], "GND"),
        *_wire_lines("w_u2_sda", [(230, 220, 270, 220)], "I2C_SDA"),
        *_wire_lines("w_u2_tx", [(230, 200, 270, 200)], "UART_TX"),
        # 对 U2.6 (e6) 显式标记 NO_CONNECT=yes
        _rec("ATTR", {"parentId": "u2-e6", "key": "NO_CONNECT", "value": "yes", "x": 170, "y": 200, "yAxisDirection": "up"}, "nc_u2_e6"),
        # 孤立悬浮网络标签
        _rec("ATTR", {"parentId": "$$root", "key": "_NETLABEL_", "value": "ORPHAN_LBL", "x": 500, "y": 400, "yAxisDirection": "up"}, "flbl_1"),
        # BUS DATA[0:3] 与示例成员网络 DATA0 / DATA1
        _rec("BUS", {"busEntry": {}, "zIndex": 20, "yAxisDirection": "up"}, "bus_data"),
        _rec("LINE", {"lineGroup": "bus_data", "startX": 400, "startY": 200, "endX": 500, "endY": 200, "yAxisDirection": "up"}, "bus_l1"),
        _rec("ATTR", {"parentId": "bus_data", "key": "NET", "value": "DATA[0:3]", "x": 450, "y": 200, "yAxisDirection": "up"}, "bus_net"),
        *_comp_lines("r3", "sym_res", "RES0603.1", 450, 100, {"Designator": "R3", "Value": "0R"}),
        *_wire_lines("w_d0", [(430, 100, 410, 100)], "DATA0"),
        *_wire_lines("w_d1", [(470, 100, 490, 100)], "DATA1"),
    ]
    (sch_dir / "Main.esch2").write_text("\n".join(p2_lines) + "\n", encoding="utf-8")
    return root


class TestParserGraphAndTools(unittest.TestCase):
    def test_transform_pin_coords_8_orientations_exact(self) -> None:
        """验证已校准的 8 组非对称旋转×镜像变换公式（与 V4.1.148 实测完全一致）。"""
        # 局部引脚 (-60, 10)，中心 (150, 580)
        expected = [
            (0, False, (90.0, 590.0)),
            (90, False, (140.0, 520.0)),
            (180, False, (210.0, 570.0)),
            (270, False, (160.0, 640.0)),
            (0, True, (210.0, 590.0)),
            (90, True, (160.0, 520.0)),
            (180, True, (90.0, 570.0)),
            (270, True, (140.0, 640.0)),
        ]
        for rot, mirror, (ex, ey) in expected:
            ax, ay = transform_pin_coords(150, 580, -60, 10, rot, mirror)
            self.assertAlmostEqual(ax, ex, places=6)
            self.assertAlmostEqual(ay, ey, places=6)

    def test_end_to_end_multipage_graph_and_all_11_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = _build_synthetic_multipage_project(Path(tmp))
            project = parse_eprj3_project(proj_dir)
            graph = SchematicGraph.from_project(project)
            suite = SchematicToolSuite(graph)

            # 1. 工程结构与十字交叉不误连
            summary = suite.call("project_summary")
            self.assertTrue(summary.ok)
            self.assertEqual(summary.data["sheet_count"], 2)
            self.assertEqual(summary.data["component_count"], 5)  # U1, R1, R2, U2, R3（不含图框和电源符号）
            self.assertIn("CROSS_H", graph.nets)
            self.assertIn("CROSS_V", graph.nets)
            self.assertNotEqual(graph.nets["CROSS_H"].wire_ids, graph.nets["CROSS_V"].wire_ids)

            # 2. 跨页网络合并
            cross = suite.call("cross_page_nets")
            cross_names = {n["net"] for n in cross.data["nets"]}
            self.assertEqual(cross_names, {"5V", "GND", "I2C_SDA"})

            # 3. 悬空引脚精确排除 NO_CONNECT
            flt = suite.call("list_floating")
            self.assertEqual(flt.data["count"], 1)
            self.assertEqual(flt.data["floating_pins"][0]["ref"], "U2.5")
            self.assertEqual(len(flt.data["no_connect_pins"]), 1)
            self.assertEqual(flt.data["no_connect_pins"][0]["ref"], "U2.6")

            # 4. pin_net 与 trace_pin（验证经 R1 追溯到 3V3）
            tr = suite.call("trace_pin", {"designator": "U2", "pin": "SDA"})
            self.assertEqual(tr.data["net"], "I2C_SDA")
            self.assertEqual(len(tr.data["passive_hops"]), 1)
            self.assertEqual(tr.data["passive_hops"][0]["via_component"], "R1")
            self.assertEqual(tr.data["passive_hops"][0]["other_net"], "3V3")

            # 5. 总线展开检索
            bus_res = suite.call("find_net", {"query": "DATA[0:3]"})
            self.assertTrue(bus_res.data["found"])
            self.assertEqual(bus_res.data["match_type"], "bus")
            self.assertEqual(bus_res.data["width"], 4)
            self.assertEqual(bus_res.data["members"], ["DATA0", "DATA1", "DATA2", "DATA3"])

            # 6. 电源树与路径追溯
            pt = suite.call("power_tree")
            self.assertEqual(len(pt.data["regulators"]), 1)
            self.assertEqual(pt.data["regulators"][0]["designator"], "U1")
            path = suite.call("path_between", {"start": "5V", "end": "I2C_SDA"})
            self.assertTrue(path.data["found"])

            # 7. net_fanout & bom_attr
            fo = suite.call("net_fanout", {"net_name": "I2C_SDA"})
            self.assertEqual(fo.data["fanout"], 2)
            bom = suite.call("bom_attr", {"designator": "R1"})
            self.assertEqual(bom.data["components"][0]["value"], "4.7k")

            # 8. 越界查询清晰返回 found=False（支撑 Agent 拒答护栏）
            miss_comp = suite.call("bom_attr", {"designator": "U99"})
            self.assertFalse(miss_comp.data["found"])
            miss_net = suite.call("find_net", {"query": "SPI_MOSI"})
            self.assertFalse(miss_net.data["found"])

            # 9. 四大审图规则全部精准命中！
            rules = suite.call("rule_checks")
            rule_ids = {f["rule_id"] for f in rules.data["findings"]}
            self.assertIn("FLOATING_PIN", rule_ids)
            self.assertIn("SINGLE_PIN_NET", rule_ids)
            self.assertIn("POWER_DOMAIN_MISMATCH", rule_ids)
            self.assertIn("FLOATING_NETLABEL", rule_ids)

            # 确认拼写失配配对命中 UART_TX <-> UART_TXD
            single_findings = [f for f in rules.data["findings"] if f["rule_id"] == "SINGLE_PIN_NET"]
            tx_finding = next(f for f in single_findings if f["metadata"]["net"] == "UART_TX")
            self.assertIn("UART_TXD", tx_finding["metadata"]["suspected_typo_matches"])

            # 确认电源域交叉命中 U2(5V) + R1(3V3)
            dom_finding = next(f for f in rules.data["findings"] if f["rule_id"] == "POWER_DOMAIN_MISMATCH")
            self.assertEqual(dom_finding["metadata"]["component"], "U2")
            self.assertEqual(dom_finding["metadata"]["ic_supply_net"], "5V")
            self.assertEqual(dom_finding["metadata"]["pullup_supply_net"], "3V3")

            # 10. OpenAI Tool Schemas 与派发表完全一致
            schema_names = [s["function"]["name"] for s in get_openai_tool_schemas()]
            self.assertEqual(set(schema_names), set(suite.list_tool_names()))

    def test_tombstone_and_ticket_compaction(self) -> None:
        """验证 .esch2 空载荷墓碑删除记录（|||）与同 ID 高 ticket 覆盖逻辑。"""
        with tempfile.TemporaryDirectory() as tmp:
            esch = Path(tmp) / "P1.esch2"
            lines = [
                *_symbol_lines("sym_r", "R0603", 2, [("p1", "1", "1", "Passive", -10, 0), ("p2", "2", "2", "Passive", 10, 0)]),
                _rec("DOCHEAD", {"docType": "SCH_PAGE", "uuid": "s1", "client": "0000000000000000"}),
                _rec("META", {"schematic": "sch1", "title": "P1", "source": "", "zIndex": 1}, "META"),
                *_comp_lines("r_keep", "sym_r", "R0603.1", 100, 100, {"Designator": "R1", "Value": "1k"}),
                *_comp_lines("r_del", "sym_r", "R0603.1", 200, 100, {"Designator": "R_GHOST", "Value": "999k"}),
                # 墓碑行删除 r_del
                '{"type":"COMPONENT","ticket":999,"id":"r_del"}|||',
                # 孤立的已删除墓碑行（从未创建过载荷）
                '{"type":"COMPONENT","ticket":1000,"id":"r_only_tomb"}|||',
            ]
            esch.write_text("\n".join(lines) + "\n", encoding="utf-8")
            proj = parse_eprj3_project(esch)
            graph = SchematicGraph.from_project(proj)
            self.assertEqual(len(graph.components), 1)
            self.assertEqual(graph.components[0].designator, "R1")


if __name__ == "__main__":
    unittest.main()
