"""NetSight 图鉴确定性只读审图工具集（11 个核心工具 + OpenAI Function Calling Schema）。

所有工具均仅从 `SchematicGraph` 计算并返回带完整 `EvidenceRef` 的结构化结果，
杜绝大模型编造引脚、位号或连接关系。
"""

from __future__ import annotations

import re
from collections import deque
from typing import Any

from netsight.graph.schematic_graph import SchematicGraph, is_ground_net, is_power_net
from netsight.models import ComponentInstance, EvidenceRef, NetInfo, PinInstance, RuleFinding, ToolResult

_TWO_PIN_PASSIVE_RE = re.compile(r"^(?:R|RN|C|L|FB|D|LED|F)\d", re.IGNORECASE)
_SUPPLY_PIN_NAME_RE = re.compile(r"(?:^|[^A-Z0-9])(VCC|VDD|AVCC|DVCC|AVDD|DVDD|V\+|VSYS|VIN|VOUT|VBAT)(?:$|[^A-Z0-9])", re.IGNORECASE)
_GND_PIN_NAME_RE = re.compile(r"(?:^|[^A-Z0-9])(GND|VSS|AGND|DGND|PGND|V-)(?:$|[^A-Z0-9])", re.IGNORECASE)


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def _pin_brief(pin: PinInstance) -> dict[str, Any]:
    return {
        "ref": pin.ref_key,
        "designator": pin.designator,
        "pin_number": pin.pin_number,
        "pin_name": pin.pin_name,
        "pin_type": pin.pin_type,
        "sheet": pin.sheet_name,
        "net": pin.net_name or None,
        "no_connect": pin.no_connect,
        "x": pin.x,
        "y": pin.y,
    }


def _dedup_evidences(evidences: list[EvidenceRef]) -> list[EvidenceRef]:
    seen: set[tuple[Any, ...]] = set()
    out: list[EvidenceRef] = []
    for e in evidences:
        k = (e.sheet_uuid, e.primitive_id, e.pin_number, e.kind, e.x, e.y)
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


class SchematicToolSuite:
    """绑定到单个 `SchematicGraph` 实例的确定性审图工具集。"""

    def __init__(self, graph: SchematicGraph) -> None:
        self.graph = graph
        self._dispatch = {
            "project_summary": self.project_summary,
            "find_net": self.find_net,
            "pin_net": self.pin_net,
            "trace_pin": self.trace_pin,
            "net_fanout": self.net_fanout,
            "path_between": self.path_between,
            "list_floating": self.list_floating,
            "cross_page_nets": self.cross_page_nets,
            "power_tree": self.power_tree,
            "bom_attr": self.bom_attr,
            "rule_checks": self.rule_checks,
        }

    def list_tool_names(self) -> list[str]:
        return list(self._dispatch.keys())

    def call(self, tool_name: str, arguments: dict[str, Any] | None = None) -> ToolResult:
        fn = self._dispatch.get(tool_name)
        if fn is None:
            return ToolResult(
                tool=tool_name,
                ok=False,
                summary=f"未知审图工具：{tool_name}",
                data={"available_tools": self.list_tool_names()},
            )
        kwargs = arguments or {}
        return fn(**kwargs)

    # ------------------------------------------------------------------
    # 辅助查找
    # ------------------------------------------------------------------

    def _resolve_net(self, net_name: str) -> NetInfo | None:
        key = net_name.strip()
        if key in self.graph.nets:
            return self.graph.nets[key]
        low = key.lower()
        for n, info in self.graph.nets.items():
            if n.lower() == low:
                return info
        return None

    def _resolve_components(self, designator: str) -> list[ComponentInstance]:
        key = designator.strip()
        if key in self.graph.components_by_designator:
            return self.graph.components_by_designator[key]
        low = key.lower()
        for d, comps in self.graph.components_by_designator.items():
            if d.lower() == low:
                return comps
        return []

    def _resolve_pin(self, designator: str, pin: str) -> tuple[list[ComponentInstance], PinInstance | None]:
        comps = self._resolve_components(designator)
        if not comps:
            return ([], None)
        target = str(pin).strip()
        target_low = target.lower()
        all_pins = [p for c in comps for p in c.pins]
        # 1. 精确引脚号匹配
        for p in all_pins:
            if p.pin_number == target or p.pin_number.lower() == target_low:
                return (comps, p)
        # 2. 精确引脚名匹配
        for p in all_pins:
            if p.pin_name.lower() == target_low:
                return (comps, p)
        # 3. 引脚名子串匹配（如 PB0 匹配 "PB0 (MOSI/DI/SDA/...)"）
        for p in all_pins:
            if target_low and target_low in p.pin_name.lower():
                return (comps, p)
        return (comps, None)

    # ------------------------------------------------------------------
    # 11 个确定性审图工具
    # ------------------------------------------------------------------

    def project_summary(self) -> ToolResult:
        """返回工程结构、图页清单、器件数、网络数、总线与悬空引脚总览。"""
        summary_data = self.graph.to_summary_dict()
        return ToolResult(
            tool="project_summary",
            ok=True,
            summary=(
                f"工程「{summary_data['project_name']}」共 {summary_data['sheet_count']} 张图页、"
                f"{summary_data['component_count']} 颗器件、{summary_data['net_count']} 个网络、"
                f"{summary_data['bus_count']} 条总线、{summary_data['floating_pin_count']} 个悬空引脚。"
            ),
            data=summary_data,
        )

    def find_net(self, query: str) -> ToolResult:
        """按网络名或总线名检索（支持精确匹配、总线展开 DATA[0:3] 与子串检索）。"""
        q = query.strip()
        q_low = q.lower()

        # 1. 总线精确匹配
        for bname, binfo in self.graph.buses.items():
            if bname.lower() == q_low:
                member_details = []
                evidences: list[EvidenceRef] = []
                for mem in binfo.members:
                    ninfo = self._resolve_net(mem)
                    if ninfo:
                        member_details.append(
                            {
                                "net": ninfo.name,
                                "sheets": ninfo.sheets,
                                "fanout": ninfo.fanout,
                                "pins": [_pin_brief(p) for p in ninfo.pins],
                            }
                        )
                        evidences.extend(p.to_evidence() for p in ninfo.pins)
                    else:
                        member_details.append({"net": mem, "sheets": [], "fanout": 0, "pins": []})
                return ToolResult(
                    tool="find_net",
                    ok=True,
                    summary=f"命中总线 {binfo.bus_name}（宽度 {len(binfo.members)}，成员 {', '.join(binfo.members)}）。",
                    data={
                        "found": True,
                        "match_type": "bus",
                        "bus_name": binfo.bus_name,
                        "sheet": binfo.sheet_name,
                        "width": len(binfo.members),
                        "members": binfo.members,
                        "member_details": member_details,
                    },
                    evidences=_dedup_evidences(evidences),
                )

        # 2. 精确网络匹配
        exact = self._resolve_net(q)
        if exact:
            evidences = [p.to_evidence() for p in exact.pins] + exact.flag_evidences + exact.port_evidences
            bus_parent = self.graph.member_to_bus.get(exact.name)
            return ToolResult(
                tool="find_net",
                ok=True,
                summary=(
                    f"命中网络 {exact.name}：分布于 {', '.join(exact.sheets)}，"
                    f"共连接 {exact.fanout} 个引脚（{', '.join(p.ref_key for p in exact.pins)}）。"
                ),
                data={
                    "found": True,
                    "match_type": "exact_net",
                    "net": exact.name,
                    "is_power": exact.is_power,
                    "is_ground": exact.is_ground,
                    "bus": bus_parent,
                    "sheets": exact.sheets,
                    "fanout": exact.fanout,
                    "pins": [_pin_brief(p) for p in exact.pins],
                },
                evidences=_dedup_evidences(evidences),
            )

        # 3. 子串模糊匹配
        matched_nets = [info for name, info in self.graph.nets.items() if q_low in name.lower()]
        matched_buses = [b for name, b in self.graph.buses.items() if q_low in name.lower()]
        if matched_nets or matched_buses:
            evidences = [p.to_evidence() for info in matched_nets for p in info.pins]
            return ToolResult(
                tool="find_net",
                ok=True,
                summary=f"按关键词「{q}」匹配到 {len(matched_nets)} 个网络、{len(matched_buses)} 条总线。",
                data={
                    "found": True,
                    "match_type": "fuzzy",
                    "query": q,
                    "nets": [
                        {
                            "net": info.name,
                            "sheets": info.sheets,
                            "fanout": info.fanout,
                            "pins": [_pin_brief(p) for p in info.pins],
                        }
                        for info in sorted(matched_nets, key=lambda x: x.name)
                    ],
                    "buses": [
                        {
                            "bus_name": b.bus_name,
                            "width": len(b.members),
                            "members": b.members,
                        }
                        for b in matched_buses
                    ],
                },
                evidences=_dedup_evidences(evidences),
            )

        return ToolResult(
            tool="find_net",
            ok=True,
            summary=f"工程中不存在名为或包含「{q}」的网络或总线。",
            data={
                "found": False,
                "query": q,
                "available_nets": sorted(self.graph.nets.keys()),
                "available_buses": sorted(self.graph.buses.keys()),
            },
        )

    def pin_net(self, designator: str, pin: str) -> ToolResult:
        """查询指定器件指定引脚所属网络、是否悬空/NC 及同网络其他连接点。"""
        comps, target_pin = self._resolve_pin(designator, pin)
        if not comps:
            return ToolResult(
                tool="pin_net",
                ok=True,
                summary=f"工程中不存在位号为「{designator}」的器件。",
                data={"found": False, "reason": "component_not_found", "designator": designator},
            )
        if target_pin is None:
            available = [f"{p.pin_number}({p.pin_name})" for c in comps for p in c.pins]
            return ToolResult(
                tool="pin_net",
                ok=True,
                summary=f"器件 {comps[0].designator} 中不存在引脚「{pin}」。",
                data={
                    "found": False,
                    "reason": "pin_not_found",
                    "designator": comps[0].designator,
                    "available_pins": available,
                },
            )

        if not target_pin.net_name:
            state_txt = "已标记 NO_CONNECT（非连接）" if target_pin.no_connect else "悬空（未连接且未标记 NO_CONNECT）"
            return ToolResult(
                tool="pin_net",
                ok=True,
                summary=f"{target_pin.ref_key} ({target_pin.pin_name}) 当前{state_txt}。",
                data={
                    "found": True,
                    "pin": _pin_brief(target_pin),
                    "connected": False,
                    "is_floating": not target_pin.no_connect,
                    "no_connect": target_pin.no_connect,
                    "net": None,
                    "peers": [],
                },
                evidences=[target_pin.to_evidence()],
            )

        net_info = self.graph.nets[target_pin.net_name]
        peers = [p for p in net_info.pins if p.pin_id != target_pin.pin_id]
        evidences = [target_pin.to_evidence()] + [p.to_evidence() for p in peers]
        return ToolResult(
            tool="pin_net",
            ok=True,
            summary=(
                f"{target_pin.ref_key} ({target_pin.pin_name}) 连接到网络 {net_info.name}，"
                f"同网络其他引脚共 {len(peers)} 个（{', '.join(p.ref_key for p in peers) or '无'}）。"
            ),
            data={
                "found": True,
                "pin": _pin_brief(target_pin),
                "connected": True,
                "is_floating": False,
                "no_connect": target_pin.no_connect,
                "net": net_info.name,
                "net_sheets": net_info.sheets,
                "peers": [_pin_brief(p) for p in peers],
            },
            evidences=_dedup_evidences(evidences),
        )

    def trace_pin(self, designator: str, pin: str, expand_passives: bool = True) -> ToolResult:
        """从指定器件引脚出发，追溯所连网络以及经二端无源器件（电阻/电容/LED等）延伸的下一跳网络。"""
        base = self.pin_net(designator, pin)
        if not base.data.get("found") or not base.data.get("connected"):
            return ToolResult(
                tool="trace_pin",
                ok=base.ok,
                summary=base.summary,
                data=base.data,
                evidences=base.evidences,
            )

        net_name = base.data["net"]
        net_info = self.graph.nets[net_name]
        evidences = list(base.evidences)
        passive_hops: list[dict[str, Any]] = []

        if expand_passives:
            for peer in net_info.pins:
                if peer.designator.lower() == designator.strip().lower():
                    continue
                comp = self.graph.components_by_id.get(peer.component_id)
                if not comp or len(comp.pins) != 2:
                    continue
                if not _TWO_PIN_PASSIVE_RE.match(comp.designator):
                    continue
                other_pin = next((p for p in comp.pins if p.pin_id != peer.pin_id), None)
                if not other_pin:
                    continue
                evidences.append(other_pin.to_evidence())
                passive_hops.append(
                    {
                        "via_component": comp.designator,
                        "value": comp.value,
                        "entry_pin": peer.ref_key,
                        "exit_pin": other_pin.ref_key,
                        "other_net": other_pin.net_name or None,
                        "other_net_is_power": bool(
                            other_pin.net_name and self.graph.nets[other_pin.net_name].is_power
                        ),
                        "other_net_is_ground": bool(
                            other_pin.net_name and self.graph.nets[other_pin.net_name].is_ground
                        ),
                    }
                )

        hop_desc = (
            "，经二端器件延伸至："
            + "；".join(f"{h['via_component']}({h['value']})→{h['other_net']}" for h in passive_hops)
            if passive_hops
            else ""
        )
        return ToolResult(
            tool="trace_pin",
            ok=True,
            summary=f"{base.summary}{hop_desc}",
            data={
                **base.data,
                "passive_hops": passive_hops,
            },
            evidences=_dedup_evidences(evidences),
        )

    def net_fanout(self, net_name: str) -> ToolResult:
        """查询指定网络的精确扇出数、跨越图页与所有挂载器件引脚。"""
        info = self._resolve_net(net_name)
        if not info:
            return ToolResult(
                tool="net_fanout",
                ok=True,
                summary=f"工程中不存在网络「{net_name}」。",
                data={"found": False, "net": net_name},
            )
        by_sheet: dict[str, list[dict[str, Any]]] = {}
        for p in info.pins:
            by_sheet.setdefault(p.sheet_name, []).append(_pin_brief(p))
        evidences = [p.to_evidence() for p in info.pins] + info.flag_evidences + info.port_evidences
        return ToolResult(
            tool="net_fanout",
            ok=True,
            summary=(
                f"网络 {info.name} 扇出度为 {info.fanout}（{len(set(p.designator for p in info.pins))} 颗器件），"
                f"分布于 {len(info.sheets)} 张图页：{', '.join(info.sheets)}。"
            ),
            data={
                "found": True,
                "net": info.name,
                "fanout": info.fanout,
                "sheet_count": len(info.sheets),
                "sheets": info.sheets,
                "is_power": info.is_power,
                "is_ground": info.is_ground,
                "by_sheet": by_sheet,
                "pins": [_pin_brief(p) for p in info.pins],
            },
            evidences=_dedup_evidences(evidences),
        )

    def path_between(
        self,
        start: str,
        end: str,
        ignore_ground: bool = True,
        max_depth: int = 12,
    ) -> ToolResult:
        """在器件-网络二分图上查找两个端点（位号或网络名）之间的最短电气路径。"""
        start_node = self._resolve_graph_endpoint(start)
        end_node = self._resolve_graph_endpoint(end)
        if start_node is None:
            return ToolResult(
                tool="path_between",
                ok=True,
                summary=f"未在工程中找到起点「{start}」（既不是已知位号也不是已知网络）。",
                data={"found": False, "missing": "start", "start": start, "end": end},
            )
        if end_node is None:
            return ToolResult(
                tool="path_between",
                ok=True,
                summary=f"未在工程中找到终点「{end}」（既不是已知位号也不是已知网络）。",
                data={"found": False, "missing": "end", "start": start, "end": end},
            )

        # 构建器件 <-> 网络无向邻接表
        adj: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for net_name, info in self.graph.nets.items():
            n_node = ("net", net_name)
            for p in info.pins:
                if not p.designator:
                    continue
                c_node = ("comp", p.designator)
                adj.setdefault(n_node, []).append(c_node)
                adj.setdefault(c_node, []).append(n_node)

        # BFS（允许起点或终点本身为 GND，但若 ignore_ground=True 则不经由 GND 中转）
        queue: deque[list[tuple[str, str]]] = deque([[start_node]])
        visited: set[tuple[str, str]] = {start_node}
        found_path: list[tuple[str, str]] | None = None

        while queue:
            path = queue.popleft()
            cur = path[-1]
            if cur == end_node:
                found_path = path
                break
            if len(path) >= max_depth:
                continue
            for nxt in sorted(set(adj.get(cur, []))):
                if nxt in visited:
                    continue
                if ignore_ground and nxt != end_node and nxt[0] == "net" and self.graph.nets[nxt[1]].is_ground:
                    continue
                visited.add(nxt)
                queue.append(path + [nxt])

        if not found_path:
            return ToolResult(
                tool="path_between",
                ok=True,
                summary=f"在限制深度 {max_depth} 内未找到从「{start}」到「{end}」的电气路径。",
                data={"found": False, "start": start, "end": end, "path": []},
            )

        evidences: list[EvidenceRef] = []
        steps: list[dict[str, Any]] = []
        for idx, (kind, label) in enumerate(found_path):
            if kind == "comp":
                comps = self._resolve_components(label)
                val = comps[0].value if comps else ""
                steps.append({"kind": "component", "name": label, "value": val})
                if comps:
                    evidences.append(comps[0].to_evidence())
            else:
                info = self.graph.nets[label]
                steps.append({"kind": "net", "name": label, "sheets": info.sheets})
                # 附带相邻器件在此网络上的引脚证据
                neighbor_comps = set()
                if idx > 0 and found_path[idx - 1][0] == "comp":
                    neighbor_comps.add(found_path[idx - 1][1])
                if idx + 1 < len(found_path) and found_path[idx + 1][0] == "comp":
                    neighbor_comps.add(found_path[idx + 1][1])
                for p in info.pins:
                    if not neighbor_comps or p.designator in neighbor_comps:
                        evidences.append(p.to_evidence())

        readable = " → ".join(
            f"{s['name']}({s['value']})" if s["kind"] == "component" and s.get("value") else s["name"]
            for s in steps
        )
        return ToolResult(
            tool="path_between",
            ok=True,
            summary=f"最短电气路径：{readable}",
            data={
                "found": True,
                "start": start,
                "end": end,
                "hop_count": len(steps) - 1,
                "readable_path": readable,
                "steps": steps,
            },
            evidences=_dedup_evidences(evidences),
        )

    def _resolve_graph_endpoint(self, name: str) -> tuple[str, str] | None:
        comps = self._resolve_components(name)
        if comps:
            return ("comp", comps[0].designator)
        net = self._resolve_net(name)
        if net:
            return ("net", net.name)
        return None

    def list_floating(self, designator: str | None = None, sheet_name: str | None = None) -> ToolResult:
        """列出所有未连接且未标记 NO_CONNECT 的悬空引脚。"""
        pins = list(self.graph.floating_pins)
        if designator:
            low = designator.strip().lower()
            pins = [p for p in pins if p.designator.lower() == low]
        if sheet_name:
            low = sheet_name.strip().lower()
            pins = [p for p in pins if p.sheet_name.lower() == low]

        evidences = [p.to_evidence() for p in pins]
        if not pins:
            return ToolResult(
                tool="list_floating",
                ok=True,
                summary="未检出悬空引脚（所有未连接引脚均不存在或已显式标记 NO_CONNECT）。",
                data={
                    "count": 0,
                    "floating_pins": [],
                    "no_connect_pins": [_pin_brief(p) for p in self.graph.no_connect_pins],
                },
            )
        refs = ", ".join(f"{p.ref_key}({p.pin_name})" for p in pins)
        return ToolResult(
            tool="list_floating",
            ok=True,
            summary=f"共检出 {len(pins)} 个悬空引脚：{refs}。",
            data={
                "count": len(pins),
                "floating_pins": [_pin_brief(p) for p in pins],
                "no_connect_pins": [_pin_brief(p) for p in self.graph.no_connect_pins],
            },
            evidences=evidences,
        )

    def cross_page_nets(self) -> ToolResult:
        """列出所有跨越至少 2 张原理图图页的网络及其分布图页。"""
        cross = [info for info in self.graph.nets.values() if len(info.sheets) >= 2]
        cross.sort(key=lambda x: (-len(x.sheets), x.name))
        evidences = [p.to_evidence() for info in cross for p in info.pins]

        if not cross:
            return ToolResult(
                tool="cross_page_nets",
                ok=True,
                summary=f"当前工程共 {len(self.graph.project.sheets)} 张图页，不存在跨页网络。",
                data={
                    "sheet_count": len(self.graph.project.sheets),
                    "sheets": [s.sheet_name for s in self.graph.project.sheets],
                    "cross_page_count": 0,
                    "nets": [],
                },
            )
        desc = "；".join(f"{n.name}({'/'.join(n.sheets)})" for n in cross)
        return ToolResult(
            tool="cross_page_nets",
            ok=True,
            summary=f"共 {len(cross)} 个跨页网络：{desc}。",
            data={
                "sheet_count": len(self.graph.project.sheets),
                "sheets": [s.sheet_name for s in self.graph.project.sheets],
                "cross_page_count": len(cross),
                "nets": [
                    {
                        "net": n.name,
                        "sheet_count": len(n.sheets),
                        "sheets": n.sheets,
                        "fanout": n.fanout,
                        "pins": [_pin_brief(p) for p in n.pins],
                    }
                    for n in cross
                ],
            },
            evidences=_dedup_evidences(evidences),
        )

    def power_tree(self) -> ToolResult:
        """梳理工程中的电源网络、地网络、稳压变换链路及各电源域下游负载。"""
        power_nets = sorted([n for n in self.graph.nets.values() if n.is_power], key=lambda x: x.name)
        gnd_nets = sorted([n for n in self.graph.nets.values() if n.is_ground], key=lambda x: x.name)
        power_names = {n.name for n in power_nets}

        # 识别连接多个不同电源域的器件（如 LDO / DC-DC 稳压器）
        regulators: list[dict[str, Any]] = []
        evidences: list[EvidenceRef] = []
        for comp in self.graph.components:
            in_nets: list[str] = []
            out_nets: list[str] = []
            other_pwr: list[str] = []
            for p in comp.pins:
                if p.net_name not in power_names:
                    continue
                pname = p.pin_name.upper()
                if "IN" in pname:
                    if p.net_name not in in_nets:
                        in_nets.append(p.net_name)
                elif "OUT" in pname:
                    if p.net_name not in out_nets:
                        out_nets.append(p.net_name)
                else:
                    if p.net_name not in other_pwr:
                        other_pwr.append(p.net_name)
            if in_nets and out_nets and set(in_nets) != set(out_nets):
                regulators.append(
                    {
                        "designator": comp.designator,
                        "value": comp.value,
                        "sheet": comp.sheet_name,
                        "input_nets": in_nets,
                        "output_nets": out_nets,
                    }
                )
                evidences.append(comp.to_evidence())

        domains = []
        for pn in power_nets:
            loads = sorted({p.designator for p in pn.pins if p.designator})
            domains.append(
                {
                    "net": pn.name,
                    "sheets": pn.sheets,
                    "fanout": pn.fanout,
                    "connected_components": loads,
                    "pins": [_pin_brief(p) for p in pn.pins],
                }
            )
            evidences.extend(p.to_evidence() for p in pn.pins)

        reg_txt = (
            "；电源变换链路："
            + "，".join(f"{'/'.join(r['input_nets'])} → {r['designator']}({r['value']}) → {'/'.join(r['output_nets'])}" for r in regulators)
            if regulators
            else ""
        )
        return ToolResult(
            tool="power_tree",
            ok=True,
            summary=(
                f"共识别 {len(power_nets)} 个电源网络（{', '.join(n.name for n in power_nets)}）、"
                f"{len(gnd_nets)} 个地网络（{', '.join(n.name for n in gnd_nets)}）{reg_txt}。"
            ),
            data={
                "power_nets": [n.name for n in power_nets],
                "ground_nets": [n.name for n in gnd_nets],
                "regulators": regulators,
                "domains": domains,
            },
            evidences=_dedup_evidences(evidences),
        )

    def bom_attr(self, designator: str | None = None, keyword: str | None = None) -> ToolResult:
        """查询指定位号器件属性或按关键词搜索 BOM 器件清单。"""
        matched: list[ComponentInstance] = []
        if designator:
            matched = self._resolve_components(designator)
            if not matched:
                return ToolResult(
                    tool="bom_attr",
                    ok=True,
                    summary=f"工程中不存在位号为「{designator}」的器件。",
                    data={"found": False, "designator": designator, "components": []},
                )
        elif keyword:
            kw = keyword.strip().lower()
            for c in self.graph.components:
                hay = " ".join(
                    [
                        c.designator,
                        c.value,
                        c.name,
                        c.attrs.get("Manufacturer Part", ""),
                        c.attrs.get("Supplier Part", ""),
                        c.attrs.get("Footprint", ""),
                        c.attrs.get("Description", ""),
                    ]
                ).lower()
                if kw in hay:
                    matched.append(c)
            if not matched:
                return ToolResult(
                    tool="bom_attr",
                    ok=True,
                    summary=f"未检索到包含关键词「{keyword}」的器件。",
                    data={"found": False, "keyword": keyword, "components": []},
                )
        else:
            matched = list(self.graph.components)

        matched.sort(key=lambda c: (c.designator, c.sheet_name))
        items = []
        evidences: list[EvidenceRef] = []
        for c in matched:
            evidences.append(c.to_evidence())
            items.append(
                {
                    "designator": c.designator,
                    "value": c.value,
                    "name": c.name,
                    "sheet": c.sheet_name,
                    "footprint": c.attrs.get("Footprint", ""),
                    "manufacturer": c.attrs.get("Manufacturer", ""),
                    "manufacturer_part": c.attrs.get("Manufacturer Part", ""),
                    "supplier_part": c.attrs.get("Supplier Part", ""),
                    "pin_count": len(c.pins),
                    "pins": [_pin_brief(p) for p in c.pins],
                }
            )
        return ToolResult(
            tool="bom_attr",
            ok=True,
            summary=f"共查到 {len(items)} 颗器件（{', '.join(i['designator'] for i in items[:10])}）。",
            data={"found": True, "count": len(items), "components": items},
            evidences=_dedup_evidences(evidences),
        )

    def rule_checks(self) -> ToolResult:
        """执行确定性原理图审图规则检查（悬空引脚 / 单端网络+拼写近似 / 电源域交叉 / 孤立悬浮标签）。"""
        findings: list[RuleFinding] = []
        all_evidences: list[EvidenceRef] = []

        # 规则 1：悬空引脚检查（自动排除 NO_CONNECT）
        for pin in self.graph.floating_pins:
            ev = pin.to_evidence()
            all_evidences.append(ev)
            findings.append(
                RuleFinding(
                    rule_id="FLOATING_PIN",
                    severity="error",
                    title="未标记非连接的悬空引脚",
                    message=f"器件 {pin.designator} 的引脚 {pin.pin_number}({pin.pin_name}) 位于图页 {pin.sheet_name}，既未连线也未设置 NO_CONNECT 属性。",
                    evidences=[ev],
                    metadata={"designator": pin.designator, "pin_number": pin.pin_number, "pin_name": pin.pin_name},
                )
            )

        # 规则 2：单端孤立网络 + 编辑距离疑似拼写差异检测
        single_nets = [
            info
            for info in self.graph.nets.values()
            if info.is_explicit and info.fanout == 1 and not info.is_power and not info.is_ground
        ]
        single_nets.sort(key=lambda x: x.name)

        typo_pairs: dict[str, list[str]] = {}
        for i in range(len(single_nets)):
            for j in range(i + 1, len(single_nets)):
                na, nb = single_nets[i].name, single_nets[j].name
                if min(len(na), len(nb)) >= 4 and _levenshtein(na.upper(), nb.upper()) <= 2:
                    typo_pairs.setdefault(na, []).append(nb)
                    typo_pairs.setdefault(nb, []).append(na)

        for info in single_nets:
            pin = info.pins[0]
            ev = pin.to_evidence()
            all_evidences.append(ev)
            similar = typo_pairs.get(info.name, [])
            typo_hint = f"；⚠️ 检测到名称极近的另一单端网络 {', '.join(similar)}，高度疑似网络标签拼写不一致！" if similar else ""
            findings.append(
                RuleFinding(
                    rule_id="SINGLE_PIN_NET",
                    severity="error" if similar else "warning",
                    title="单端孤立网络" + ("（疑似拼写不一致）" if similar else ""),
                    message=f"网络 {info.name} 仅连接了 {pin.ref_key}({pin.pin_name}) 1 个引脚（图页 {pin.sheet_name}）{typo_hint}",
                    evidences=[ev],
                    metadata={
                        "net": info.name,
                        "pin": pin.ref_key,
                        "suspected_typo_matches": similar,
                    },
                )
            )

        # 规则 3：电源域交叉 / 上拉电平与器件供电域不匹配启发式检查
        seen_domain_warnings: set[tuple[str, str, str, str]] = set()
        for comp in self.graph.components:
            if len(comp.pins) < 3 or _TWO_PIN_PASSIVE_RE.match(comp.designator):
                continue
            # 识别该 IC 的主供电电源域（排除同时承担 VIN/VOUT 转换的稳压器）
            supply_nets: set[str] = set()
            has_vin_vout = False
            pin_names_upper = [p.pin_name.upper() for p in comp.pins]
            if any("VIN" in n for n in pin_names_upper) and any("VOUT" in n for n in pin_names_upper):
                has_vin_vout = True
            if has_vin_vout:
                continue

            for p in comp.pins:
                if not p.net_name:
                    continue
                ninfo = self.graph.nets[p.net_name]
                if ninfo.is_power and (_SUPPLY_PIN_NAME_RE.search(p.pin_name) or p.pin_type.lower() == "power"):
                    supply_nets.add(p.net_name)
            if len(supply_nets) != 1:
                continue
            ic_supply = next(iter(supply_nets))

            # 检查该 IC 的非电源/非地信号引脚是否经由上拉电阻挂接到不同的电源域
            for p in comp.pins:
                if not p.net_name:
                    continue
                sig_net = self.graph.nets[p.net_name]
                if sig_net.is_power or sig_net.is_ground:
                    continue
                if _SUPPLY_PIN_NAME_RE.search(p.pin_name) or _GND_PIN_NAME_RE.search(p.pin_name):
                    continue
                # 若该信号网络同时挂接了下拉到 GND 的电阻（典型电阻分压节点，如 DIV_MID），
                # 则其连向另一电源域的电阻属于分压上臂而非上拉电阻，不报上拉电源域交叉误报
                has_pulldown_resistor = False
                for peer in sig_net.pins:
                    if peer.component_id == comp.primitive_id:
                        continue
                    pcomp = self.graph.components_by_id.get(peer.component_id)
                    if not pcomp or len(pcomp.pins) != 2 or not pcomp.designator.upper().startswith("R"):
                        continue
                    other_pin = next((rp for rp in pcomp.pins if rp.pin_id != peer.pin_id), None)
                    if other_pin and other_pin.net_name and self.graph.nets[other_pin.net_name].is_ground:
                        has_pulldown_resistor = True
                        break
                if has_pulldown_resistor:
                    continue
                for peer in sig_net.pins:
                    if peer.component_id == comp.primitive_id:
                        continue
                    pcomp = self.graph.components_by_id.get(peer.component_id)
                    if not pcomp or len(pcomp.pins) != 2 or not pcomp.designator.upper().startswith("R"):
                        continue
                    other_pin = next((rp for rp in pcomp.pins if rp.pin_id != peer.pin_id), None)
                    if not other_pin or not other_pin.net_name:
                        continue
                    other_net = self.graph.nets[other_pin.net_name]
                    if other_net.is_power and other_net.name != ic_supply:
                        sig_key = (comp.designator, p.net_name, pcomp.designator, other_net.name)
                        if sig_key in seen_domain_warnings:
                            continue
                        seen_domain_warnings.add(sig_key)
                        evs = [p.to_evidence(), peer.to_evidence(), other_pin.to_evidence()]
                        all_evidences.extend(evs)
                        findings.append(
                            RuleFinding(
                                rule_id="POWER_DOMAIN_MISMATCH",
                                severity="warning",
                                title="电源域交叉 / 上拉电平不匹配",
                                message=(
                                    f"器件 {comp.designator}({comp.value}) 由 {ic_supply} 供电，"
                                    f"但其信号引脚 {p.ref_key}({p.pin_name}, 网络 {p.net_name}) "
                                    f"经上拉电阻 {pcomp.designator}({pcomp.value}) 上拉到了不同电源域 {other_net.name}，"
                                    f"存在逻辑高电平裕量不足或倒灌风险。"
                                ),
                                evidences=evs,
                                metadata={
                                    "component": comp.designator,
                                    "ic_supply_net": ic_supply,
                                    "signal_net": p.net_name,
                                    "pullup_resistor": pcomp.designator,
                                    "pullup_supply_net": other_net.name,
                                },
                            )
                        )

        # 规则 4：孤立悬浮网络标签
        for flbl in self.graph.unattached_labels:
            ev = EvidenceRef(
                sheet_uuid=flbl.sheet_uuid,
                sheet_name=flbl.sheet_name,
                schematic_name=flbl.schematic_name,
                primitive_id=flbl.primitive_id,
                net_name=flbl.name,
                x=flbl.x,
                y=flbl.y,
                kind="netlabel",
            )
            all_evidences.append(ev)
            findings.append(
                RuleFinding(
                    rule_id="FLOATING_NETLABEL",
                    severity="warning",
                    title="孤立悬浮网络标签",
                    message=f"图页 {flbl.sheet_name} 存在未附着在任何导线或引脚上的网络标签「{flbl.name}」(x={flbl.x}, y={flbl.y})。",
                    evidences=[ev],
                    metadata={"label": flbl.name, "sheet": flbl.sheet_name},
                )
            )

        summary = (
            f"确定性规则检查完成，共发现 {len(findings)} 项隐患："
            + "；".join(f"[{f.rule_id}] {f.title}" for f in findings)
            if findings
            else "确定性规则检查完成，未发现悬空引脚、单端网络、电源域交叉或孤立网络标签。"
        )
        return ToolResult(
            tool="rule_checks",
            ok=True,
            summary=summary,
            data={
                "finding_count": len(findings),
                "findings": [f.to_dict() for f in findings],
            },
            evidences=_dedup_evidences(all_evidences),
        )


def get_openai_tool_schemas() -> list[dict[str, Any]]:
    """导出标准 OpenAI Function Calling 工具定义，供 Phase 2 多厂商 ChatAdapter 直接调用。"""
    return [
        {
            "type": "function",
            "function": {
                "name": "project_summary",
                "description": "获取原理图工程总览：图页清单、器件数量、网络清单、总线清单与悬空引脚数量。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "find_net",
                "description": "按网络名或总线名（如 DATA[0:3]）检索网络成员、所在图页与引脚坐标证据。",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string", "description": "网络名、总线名或关键词"}},
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "pin_net",
                "description": "查询指定器件指定引脚所属的网络、是否悬空或 NC，以及同网络的其他引脚。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "designator": {"type": "string", "description": "器件位号，如 U2、R1"},
                        "pin": {"type": "string", "description": "引脚编号或引脚名称，如 7、DISCH、SDA"},
                    },
                    "required": ["designator", "pin"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "trace_pin",
                "description": "从指定器件引脚出发，追溯所连网络以及经由电阻/电容/LED等二端无源器件连接的下一跳网络（适合查上拉电源与限流支路）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "designator": {"type": "string", "description": "器件位号"},
                        "pin": {"type": "string", "description": "引脚编号或引脚名"},
                        "expand_passives": {"type": "boolean", "description": "是否自动穿透二端无源器件查对端网络，默认 true"},
                    },
                    "required": ["designator", "pin"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "net_fanout",
                "description": "查询指定网络的精确扇出数、分布图页及全部挂载引脚。",
                "parameters": {
                    "type": "object",
                    "properties": {"net_name": {"type": "string", "description": "网络名称"}},
                    "required": ["net_name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "path_between",
                "description": "查找任意两个器件或网络之间的最短电气连接路径（如 VIN 到 GND 或 J1 到 D1）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "start": {"type": "string", "description": "起点位号或网络名"},
                        "end": {"type": "string", "description": "终点位号或网络名"},
                        "ignore_ground": {"type": "boolean", "description": "是否避免经由 GND 中转，默认 true"},
                    },
                    "required": ["start", "end"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_floating",
                "description": "列出所有未连接且未标记 NO_CONNECT 的悬空引脚（可按位号或图页名过滤）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "designator": {"type": "string", "description": "可选：过滤指定器件位号"},
                        "sheet_name": {"type": "string", "description": "可选：过滤指定图页名"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "cross_page_nets",
                "description": "列出工程中所有跨越至少 2 张原理图图页的网络及其分布页面。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "power_tree",
                "description": "识别工程中的电源网络、地网络、稳压变换链路及各电源域下游器件。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "bom_attr",
                "description": "按位号或型号/值关键词查询器件 BOM 属性（阻容值、封装、料号、所在图页等）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "designator": {"type": "string", "description": "可选：精确位号"},
                        "keyword": {"type": "string", "description": "可选：型号/值/封装关键词"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "rule_checks",
                "description": "运行确定性原理图审图规则检查：悬空引脚、单端孤立网络（含疑似拼写错误配对）、电源域交叉/上拉电平不匹配、孤立悬浮网络标签。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    ]
