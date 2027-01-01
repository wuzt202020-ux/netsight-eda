"""确定性原理图语义图谱引擎（器件 ↔ 引脚 ↔ 网络 ↔ 图页 ↔ 总线）。

核心电气连通准则（与嘉立创EDA专业版 V4.1.148 官方内核文档严格一致）：
1. 坐标容差 `CONNECT_TOLERANCE = 0.25`（0.01 inch 源码单位 = 2.5 mil）。
2. 同一 `WIRE` 组内所有线段天然连通。
3. 线段的**端点**落在另一条线段上（端点重合或 T 型交汇）即连通；
   两条正交线段仅在**中段十字交叉**绝不连通。
4. 器件引脚、电源/地标识（NetFlag）、网络端口（NetPort）的连接点命中导线或彼此重合即连通。
5. 跨页归并依据工程 `UNIVERSAL` 设置（默认开启同名网络标签跨页与电源/地跨层合并）。
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any

from netsight.models import (
    BusInfo,
    ComponentInstance,
    EvidenceRef,
    FloatingNetLabel,
    NetInfo,
    PinInstance,
    ProjectModel,
    SheetModel,
    WireSegment,
)

CONNECT_TOLERANCE = 0.25

_BUS_RANGE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\[(\d+)(?:\.\.|:)(\d+)\]$")
_GND_NET_RE = re.compile(r"^(?:A?D?P?GND|VSS|GNDA|GNDD|PGND|AGND|DGND|EARTH|0V)(?:[_0-9A-Z]*)$", re.IGNORECASE)
_PWR_NET_RE = re.compile(
    r"^(?:VCC|VDD|VIN|VOUT|VBUS|VBAT|VSYS|VREF|AVCC|DVCC|AVDD|DVDD|\+?\d+(?:\.\d+)?V\d*|\d+V\d+)$",
    re.IGNORECASE,
)


def _point_dist(x1: float, y1: float, x2: float, y2: float) -> float:
    return math.hypot(x1 - x2, y1 - y2)


def _point_on_segment(
    px: float,
    py: float,
    seg: WireSegment,
    tol: float = CONNECT_TOLERANCE,
) -> bool:
    """判断点 (px, py) 是否落在给定线段（含端点）的容差范围内。"""
    x1, y1, x2, y2 = seg.start_x, seg.start_y, seg.end_x, seg.end_y
    dx, dy = x2 - x1, y2 - y1
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return _point_dist(px, py, x1, y1) <= tol
    t = ((px - x1) * dx + (py - y1) * dy) / seg_len_sq
    t = max(0.0, min(1.0, t))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return _point_dist(px, py, proj_x, proj_y) <= tol


def is_ground_net(name: str) -> bool:
    return bool(_GND_NET_RE.match(name.strip()))


def is_power_net(name: str) -> bool:
    n = name.strip()
    if is_ground_net(n):
        return False
    return bool(_PWR_NET_RE.match(n))


def expand_bus_name(bus_name: str) -> tuple[str, int, int, list[str]] | None:
    """解析并展开 `DATA[0:3]` 或 `DATA[0..3]` 为成员网络列表。"""
    m = _BUS_RANGE_RE.match(bus_name.strip())
    if not m:
        return None
    prefix = m.group(1)
    start_idx = int(m.group(2))
    end_idx = int(m.group(3))
    step = 1 if end_idx >= start_idx else -1
    members = [f"{prefix}{i}" for i in range(start_idx, end_idx + step, step)]
    return (prefix, start_idx, end_idx, members)


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


class SchematicGraph:
    """确定性原理图语义图谱：所有审图工具的唯一真相来源。"""

    def __init__(self, project: ProjectModel) -> None:
        self.project = project
        self.sheets_by_name: dict[str, SheetModel] = {}
        self.components: list[ComponentInstance] = []
        self.components_by_designator: dict[str, list[ComponentInstance]] = defaultdict(list)
        self.components_by_id: dict[str, ComponentInstance] = {}
        self.pins: list[PinInstance] = []
        self.nets: dict[str, NetInfo] = {}
        self.floating_pins: list[PinInstance] = []
        self.no_connect_pins: list[PinInstance] = []
        self.unattached_labels: list[FloatingNetLabel] = []
        self.buses: dict[str, BusInfo] = {}
        self.member_to_bus: dict[str, str] = {}

        self._build()

    @classmethod
    def from_project(cls, project: ProjectModel) -> "SchematicGraph":
        return cls(project)

    def _build(self) -> None:
        # 收集每个全局候选网络的局部连通分量
        global_buckets: dict[str, dict[str, Any]] = {}
        anon_counter = 0

        for sheet in self.project.sheets:
            self.sheets_by_name[sheet.sheet_name] = sheet

            # 1. 注册总线信息
            for bg in sheet.buses:
                if bg.bus_name:
                    expanded = expand_bus_name(bg.bus_name)
                    if expanded:
                        prefix, s_idx, e_idx, members = expanded
                        binfo = BusInfo(
                            bus_name=bg.bus_name,
                            sheet_name=sheet.sheet_name,
                            primitive_id=bg.primitive_id,
                            prefix=prefix,
                            start_index=s_idx,
                            end_index=e_idx,
                            members=members,
                        )
                        self.buses[bg.bus_name] = binfo
                        for mem in members:
                            self.member_to_bus[mem] = bg.bus_name

            # 2. 分类本页器件
            part_comps: list[ComponentInstance] = []
            net_symbols: list[ComponentInstance] = []
            for comp in sheet.components:
                if comp.role == "part":
                    part_comps.append(comp)
                    self.components.append(comp)
                    self.components_by_id[comp.primitive_id] = comp
                    if comp.designator:
                        self.components_by_designator[comp.designator].append(comp)
                    self.pins.extend(comp.pins)
                elif comp.role in ("netflag", "netport"):
                    net_symbols.append(comp)

            # 3. 为本页所有电气对象分配并查集节点
            # 节点列表：wires -> part_pins -> net_symbol_points -> floating_labels
            nodes: list[tuple[str, Any]] = []
            wire_indices: list[tuple[int, list[WireSegment]]] = []
            for wg in sheet.wires:
                idx = len(nodes)
                nodes.append(("wire", wg))
                wire_indices.append((idx, wg.segments))

            pin_indices: list[tuple[int, PinInstance]] = []
            for comp in part_comps:
                for pin in comp.pins:
                    idx = len(nodes)
                    nodes.append(("pin", pin))
                    pin_indices.append((idx, pin))

            sym_indices: list[tuple[int, ComponentInstance, float, float]] = []
            for nsym in net_symbols:
                # 优先取符号的 1 号引脚坐标，缺省回落至符号中心 (x, y)
                if nsym.pins:
                    for sp in nsym.pins:
                        idx = len(nodes)
                        nodes.append(("netsym", nsym))
                        sym_indices.append((idx, nsym, sp.x, sp.y))
                else:
                    idx = len(nodes)
                    nodes.append(("netsym", nsym))
                    sym_indices.append((idx, nsym, nsym.x, nsym.y))

            flbl_indices: list[tuple[int, FloatingNetLabel]] = []
            for flbl in sheet.floating_labels:
                idx = len(nodes)
                nodes.append(("flbl", flbl))
                flbl_indices.append((idx, flbl))

            uf = _UnionFind(len(nodes))

            # 3a. Wire-Wire 端点命中连通（绝不连接十字交叉中段！）
            for i in range(len(wire_indices)):
                idx_a, segs_a = wire_indices[i]
                for j in range(i + 1, len(wire_indices)):
                    idx_b, segs_b = wire_indices[j]
                    if uf.find(idx_a) == uf.find(idx_b):
                        continue
                    connected = False
                    for sa in segs_a:
                        for sb in segs_b:
                            if (
                                _point_on_segment(sa.start_x, sa.start_y, sb)
                                or _point_on_segment(sa.end_x, sa.end_y, sb)
                                or _point_on_segment(sb.start_x, sb.start_y, sa)
                                or _point_on_segment(sb.end_x, sb.end_y, sa)
                            ):
                                connected = True
                                break
                        if connected:
                            break
                    if connected:
                        uf.union(idx_a, idx_b)

            # 3b. 所有点实体（器件引脚 + NetFlag/NetPort + FloatingNetLabel）命中 Wire 线段
            point_entities: list[tuple[int, float, float, str]] = []
            for idx, pin in pin_indices:
                point_entities.append((idx, pin.x, pin.y, "pin"))
            for idx, _, sx, sy in sym_indices:
                point_entities.append((idx, sx, sy, "netsym"))
            for idx, flbl in flbl_indices:
                point_entities.append((idx, flbl.x, flbl.y, "flbl"))

            for p_idx, px, py, _ in point_entities:
                for w_idx, segs in wire_indices:
                    if uf.find(p_idx) == uf.find(w_idx):
                        continue
                    if any(_point_on_segment(px, py, seg) for seg in segs):
                        uf.union(p_idx, w_idx)

            # 3c. 点对点直接贴合（例如引脚直接拼引脚，或 NetFlag 直接插在器件引脚上）
            for i in range(len(point_entities)):
                idx_a, ax, ay, kind_a = point_entities[i]
                for j in range(i + 1, len(point_entities)):
                    idx_b, bx, by, kind_b = point_entities[j]
                    if kind_a == "flbl" and kind_b == "flbl":
                        continue
                    if uf.find(idx_a) == uf.find(idx_b):
                        continue
                    if _point_dist(ax, ay, bx, by) <= CONNECT_TOLERANCE:
                        uf.union(idx_a, idx_b)

            # 4. 收集本页连通分量并确定每个分量的网络名
            groups: dict[int, list[tuple[str, Any]]] = defaultdict(list)
            for idx, item in enumerate(nodes):
                groups[uf.find(idx)].append(item)

            for items in groups.values():
                g_wires = [obj for kind, obj in items if kind == "wire"]
                g_pins = [obj for kind, obj in items if kind == "pin"]
                g_syms = [obj for kind, obj in items if kind == "netsym"]
                g_flbls = [obj for kind, obj in items if kind == "flbl"]

                # 纯孤立的悬浮网络标签
                if not g_wires and not g_pins and not g_syms and g_flbls:
                    self.unattached_labels.extend(g_flbls)
                    continue

                # 独立未连接的器件引脚（没有任何导线、电源符号、同点其他引脚）
                if len(g_pins) == 1 and not g_wires and not g_syms and not g_flbls:
                    pin = g_pins[0]
                    if pin.no_connect:
                        self.no_connect_pins.append(pin)
                    else:
                        self.floating_pins.append(pin)
                    continue

                # 没有任何器件引脚且没有显式名字的裸导线，忽略
                flag_names = [s.net_override for s in g_syms if s.role == "netflag" and s.net_override]
                port_names = [s.net_override for s in g_syms if s.role == "netport" and s.net_override]
                wire_names = [n for w in g_wires for n in w.net_names if n]
                flbl_names = [f.name for f in g_flbls if f.name]

                explicit_candidates = flag_names + port_names + wire_names + flbl_names
                explicit_name = explicit_candidates[0] if explicit_candidates else ""

                if not g_pins and not explicit_name:
                    continue

                if explicit_name:
                    is_explicit = True
                    # 判定跨页合入键
                    allow_cross = (
                        (bool(flag_names) and self.project.net_flag_cross_layer)
                        or (not flag_names and self.project.net_label_cross_page)
                        or bool(port_names)
                    )
                    bucket_key = explicit_name if allow_cross else f"{sheet.sheet_name}::{explicit_name}"
                    display_name = explicit_name
                else:
                    is_explicit = False
                    anon_counter += 1
                    anchor = sorted(p.ref_key for p in g_pins)[0] if g_pins else f"W{anon_counter}"
                    display_name = f"$NET_{sheet.sheet_name}_{anchor}"
                    bucket_key = f"__anon__{sheet.sheet_name}__{anon_counter}"

                bucket = global_buckets.setdefault(
                    bucket_key,
                    {
                        "name": display_name,
                        "is_explicit": is_explicit,
                        "has_power_flag": False,
                        "has_gnd_flag": False,
                        "sheets": [],
                        "pins": [],
                        "wire_ids": [],
                        "flag_evidences": [],
                        "port_evidences": [],
                    },
                )
                if sheet.sheet_name not in bucket["sheets"]:
                    bucket["sheets"].append(sheet.sheet_name)
                bucket["pins"].extend(g_pins)
                bucket["wire_ids"].extend(w.primitive_id for w in g_wires)

                for sym in g_syms:
                    ev = sym.to_evidence(display_name)
                    if sym.role == "netflag":
                        bucket["flag_evidences"].append(ev)
                        if is_ground_net(display_name):
                            bucket["has_gnd_flag"] = True
                        else:
                            bucket["has_power_flag"] = True
                    elif sym.role == "netport":
                        bucket["port_evidences"].append(ev)

        # 5. 生成最终全局 NetInfo 并回填每个 PinInstance.net_name
        for bucket in global_buckets.values():
            net_name = bucket["name"]
            # 若存在同页禁用跨页导致同名冲突，确保键唯一
            final_name = net_name
            if final_name in self.nets:
                suffix = 2
                while f"{net_name}#{suffix}" in self.nets:
                    suffix += 1
                final_name = f"{net_name}#{suffix}"

            # 排序引脚保证完全确定性输出
            sorted_pins = sorted(
                bucket["pins"],
                key=lambda p: (p.sheet_name, p.designator, p.pin_number, p.pin_id),
            )
            for p in sorted_pins:
                p.net_name = final_name

            gnd = bucket["has_gnd_flag"] or is_ground_net(final_name)
            pwr = (not gnd) and (bucket["has_power_flag"] or is_power_net(final_name))

            self.nets[final_name] = NetInfo(
                name=final_name,
                is_explicit=bucket["is_explicit"],
                is_power=pwr,
                is_ground=gnd,
                sheets=bucket["sheets"],
                pins=sorted_pins,
                wire_ids=bucket["wire_ids"],
                flag_evidences=bucket["flag_evidences"],
                port_evidences=bucket["port_evidences"],
            )

        self.floating_pins.sort(key=lambda p: (p.sheet_name, p.designator, p.pin_number))
        self.no_connect_pins.sort(key=lambda p: (p.sheet_name, p.designator, p.pin_number))

    def get_component_pins(self, designator: str) -> list[PinInstance]:
        key = designator.strip()
        comps = self.components_by_designator.get(key)
        if not comps:
            # 大小写不敏感匹配
            low = key.lower()
            for d, clist in self.components_by_designator.items():
                if d.lower() == low:
                    comps = clist
                    break
        if not comps:
            return []
        pins: list[PinInstance] = []
        for c in comps:
            pins.extend(c.pins)
        return sorted(pins, key=lambda p: (p.sheet_name, p.pin_number))

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project.name,
            "sheet_count": len(self.project.sheets),
            "sheets": [s.sheet_name for s in self.project.sheets],
            "component_count": len(self.components),
            "designators": sorted(self.components_by_designator.keys()),
            "net_count": len(self.nets),
            "nets": sorted(self.nets.keys()),
            "bus_count": len(self.buses),
            "buses": sorted(self.buses.keys()),
            "floating_pin_count": len(self.floating_pins),
            "floating_pins": [p.ref_key for p in self.floating_pins],
            "no_connect_pin_count": len(self.no_connect_pins),
            "unattached_label_count": len(self.unattached_labels),
        }
