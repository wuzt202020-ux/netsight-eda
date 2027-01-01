"""嘉立创EDA专业版 `.eprj3` / `.esch2` 原理图确定性离线解析器。

坐标变换公式已基于嘉立创EDA V4.1.148 实测校准（86 个引脚样本，含 8 组全旋转×镜像
非对称器件，与编辑器 `getAllPinsByPrimitiveId()` 误差为 0.0）：
1. 符号内 `PIN(x, y)` 直接为电气连接端点（无需按 length 偏移）；
2. 若 `yAxisDirection == "down"` 则先将 Y 取反归一化到 Y 向上坐标系；
3. 按磁盘 `COMPONENT.rotation` 逆时针旋转；
4. 若 `COMPONENT.isMirror == True`，在旋转之后对 X 轴取反（左右镜像）；
5. 加上元件中心 `(cx, cy)` 即得图页绝对引脚坐标。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from netsight.models import (
    BusGroup,
    ComponentInstance,
    FloatingNetLabel,
    PinInstance,
    ProjectModel,
    SheetModel,
    SymbolDef,
    SymbolPinDef,
    WireGroup,
    WireSegment,
)

DOC_TYPE_TO_ROLE: dict[int, str] = {
    2: "part",
    17: "block_symbol",
    18: "netflag",
    19: "netport",
    20: "sheet",
    21: "non_electrical",
    22: "short_symbol",
}


def _norm_y(y: float, y_dir: str | None) -> float:
    return -float(y) if y_dir == "down" else float(y)


def _clean_float(val: float) -> float:
    rounded = round(val, 4)
    return 0.0 if rounded == 0.0 else rounded


def transform_pin_coords(
    cx: float,
    cy: float,
    px: float,
    py: float,
    disk_rotation: float,
    is_mirror: bool,
    *,
    pin_y_dir: str | None = "up",
    comp_y_dir: str | None = "up",
) -> tuple[float, float]:
    """将符号局部引脚坐标精确映射至原理图图页绝对坐标（统一 Y 向上）。"""
    lx = float(px)
    ly = _norm_y(py, pin_y_dir)
    ccx = float(cx)
    ccy = _norm_y(cy, comp_y_dir)

    rad = math.radians(float(disk_rotation) % 360.0)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    # 90° 整数倍消除浮点三角误差
    if abs(cos_a) < 1e-12:
        cos_a = 0.0
    if abs(sin_a) < 1e-12:
        sin_a = 0.0

    xr = lx * cos_a - ly * sin_a
    yr = lx * sin_a + ly * cos_a
    if is_mirror:
        xr = -xr

    return (_clean_float(ccx + xr), _clean_float(ccy + yr))


def _iter_esch2_records(path: Path) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """解析 `.esch2` 逐行记录：`{"type":..,"ticket":..,"id":..}||{payload}|`。

    注意：空载荷记录 `{"type":...,"id":...}|||` 为嘉立创 EDA 的删除墓碑（tombstone），
    以 `body = None` 显式标记，供后续段内按 id/ticket 归并时彻底剔除已删除图元。
    """
    records: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.endswith("|"):
            line = line[:-1]
        if "||" not in line:
            continue
        head_s, body_s = line.split("||", 1)
        try:
            head = json.loads(head_s)
        except json.JSONDecodeError:
            continue
        if not isinstance(head, dict):
            continue
        body_s = body_s.strip()
        if not body_s:
            # 墓碑删除行（|||）
            records.append((head, None))
            continue
        try:
            parsed = json.loads(body_s)
            body: dict[str, Any] = parsed if isinstance(parsed, dict) else {"_value": parsed}
        except json.JSONDecodeError:
            continue
        records.append((head, body))
    return records


def _compact_section_records(
    raw_records: list[tuple[dict[str, Any], dict[str, Any] | None]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """对同一文档段内的记录按 (type, id) 执行墓碑剔除与最新 ticket 归并。"""
    latest: dict[tuple[str, str], tuple[int, int, dict[str, Any], dict[str, Any] | None]] = {}
    anonymous: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for order, (head, body) in enumerate(raw_records):
        rtype = str(head.get("type") or "")
        rid = str(head.get("id") or "")
        if not rid:
            if body is not None:
                anonymous.append((head, body))
            continue
        try:
            ticket = int(head.get("ticket", -1))
        except (TypeError, ValueError):
            ticket = -1
        key = (rtype, rid)
        prev = latest.get(key)
        if prev is None or (ticket, order) >= (prev[0], prev[1]):
            latest[key] = (ticket, order, head, body)

    live = [(order, head, body) for _, order, head, body in latest.values() if body is not None]
    live.sort(key=lambda x: x[0])
    return anonymous + [(head, body) for _, head, body in live]


def _split_sections(
    records: list[tuple[dict[str, Any], dict[str, Any] | None]],
) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for head, body in records:
        if head.get("type") == "DOCHEAD" and body is not None:
            current = {
                "docType": str(body.get("docType") or ""),
                "uuid": str(body.get("uuid") or ""),
                "dochead": body,
                "records": [],
            }
            sections.append(current)
        elif current is not None:
            current["records"].append((head, body))
    for sec in sections:
        sec["records"] = _compact_section_records(sec["records"])
    return sections


def _parse_symbol_section(section: dict[str, Any]) -> SymbolDef:
    meta: dict[str, Any] = {}
    parts: dict[str, dict[str, Any]] = {}
    pin_rows: list[tuple[str, dict[str, Any]]] = []
    attrs_by_parent: dict[str, dict[str, str]] = {}

    for head, body in section["records"]:
        rtype = head.get("type")
        rid = str(head.get("id") or "")
        if rtype == "META":
            meta = body
        elif rtype == "PART":
            parts[rid] = body
        elif rtype == "PIN":
            pin_rows.append((rid, body))
        elif rtype == "ATTR":
            parent_id = str(body.get("parentId") or "")
            key = str(body.get("key") or "")
            val = body.get("value")
            if parent_id and key:
                attrs_by_parent.setdefault(parent_id, {})[key] = "" if val is None else str(val)

    doc_type_raw = meta.get("docType", 2)
    try:
        doc_type = int(doc_type_raw)
    except (TypeError, ValueError):
        doc_type = 2

    pins: list[SymbolPinDef] = []
    for pid, body in pin_rows:
        pa = attrs_by_parent.get(pid, {})
        nc_val = pa.get("NO_CONNECT", "").strip().lower()
        pins.append(
            SymbolPinDef(
                pin_id=pid,
                part_id=str(body.get("partId") or ""),
                x=float(body.get("x", 0.0)),
                y=float(body.get("y", 0.0)),
                length=float(body.get("length", 0.0)),
                rotation=float(body.get("rotation", 0.0)),
                y_axis_direction=str(body.get("yAxisDirection") or "up"),
                pin_number=pa.get("Pin Number", "").strip(),
                pin_name=pa.get("Pin Name", "").strip(),
                pin_type=pa.get("Pin Type", "Undefined").strip() or "Undefined",
                no_connect=(nc_val == "yes"),
            )
        )

    return SymbolDef(
        uuid=section["uuid"],
        title=str(meta.get("title") or ""),
        doc_type=doc_type,
        parts=parts,
        pins=pins,
    )


def _resolve_value_expr(raw_value: str, attrs: dict[str, str]) -> str:
    """解析类似 `={Value}` 的属性引用模板。"""
    val = raw_value.strip()
    if val.startswith("={") and val.endswith("}"):
        ref_key = val[2:-1].strip()
        return attrs.get(ref_key, val).strip()
    return val


def parse_esch2_file(
    esch_path: str | Path,
    *,
    sheet_uuid: str = "",
    sheet_name: str = "",
    schematic_uuid: str = "",
    schematic_name: str = "",
    z_index: int = 1,
) -> SheetModel:
    """离线解析单张 `.esch2` 原理图图页文件。"""
    path = Path(esch_path).expanduser().resolve()
    records = _iter_esch2_records(path)
    sections = _split_sections(records)

    symbols: dict[str, SymbolDef] = {}
    sch_page_section: dict[str, Any] | None = None

    for sec in sections:
        if sec["docType"] == "SYMBOL":
            sym = _parse_symbol_section(sec)
            symbols[sym.uuid] = sym
        elif sec["docType"] == "SCH_PAGE":
            sch_page_section = sec

    page_uuid = sheet_uuid or (sch_page_section["uuid"] if sch_page_section else path.stem)
    page_name = sheet_name or path.stem
    sch_uuid = schematic_uuid
    sch_name = schematic_name or path.parent.name

    sheet = SheetModel(
        sheet_uuid=page_uuid,
        sheet_name=page_name,
        schematic_uuid=sch_uuid,
        schematic_name=sch_name,
        source_path=str(path),
        z_index=z_index,
        symbols=symbols,
    )

    if sch_page_section is None:
        return sheet

    comp_rows: list[tuple[str, dict[str, Any]]] = []
    wire_rows: dict[str, dict[str, Any]] = {}
    bus_rows: dict[str, dict[str, Any]] = {}
    line_rows: list[tuple[str, dict[str, Any]]] = []
    attrs_by_parent: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    floating_labels: list[FloatingNetLabel] = []
    pin_nc_overrides: dict[str, bool] = {}

    for head, body in sch_page_section["records"]:
        rtype = head.get("type")
        rid = str(head.get("id") or "")
        if rtype == "META":
            if not sheet_name and body.get("title"):
                sheet.sheet_name = str(body["title"])
            if not schematic_uuid and body.get("schematic"):
                sheet.schematic_uuid = str(body["schematic"])
            if body.get("zIndex") is not None:
                try:
                    sheet.z_index = int(body["zIndex"])
                except (TypeError, ValueError):
                    pass
        elif rtype == "COMPONENT":
            comp_rows.append((rid, body))
        elif rtype == "WIRE":
            wire_rows[rid] = body
        elif rtype == "BUS":
            bus_rows[rid] = body
        elif rtype == "LINE":
            line_rows.append((rid, body))
        elif rtype == "ATTR":
            parent_id = str(body.get("parentId") or "")
            key = str(body.get("key") or "")
            val = "" if body.get("value") is None else str(body.get("value"))
            attrs_by_parent.setdefault(parent_id, []).append((rid, body))

            if key == "_NETLABEL_" and val.strip():
                if body.get("x") is not None and body.get("y") is not None:
                    floating_labels.append(
                        FloatingNetLabel(
                            primitive_id=rid,
                            sheet_uuid=sheet.sheet_uuid,
                            sheet_name=sheet.sheet_name,
                            schematic_name=sheet.schematic_name,
                            name=val.strip(),
                            x=float(body["x"]),
                            y=_norm_y(float(body["y"]), body.get("yAxisDirection")),
                            parent_id=parent_id,
                        )
                    )
            elif key == "NO_CONNECT" and parent_id:
                norm_val = val.strip().lower()
                if norm_val in ("yes", "true", "1"):
                    pin_nc_overrides[parent_id] = True
                elif norm_val in ("no", "false", "0"):
                    pin_nc_overrides[parent_id] = False

    # 1. 组装 WIRE 与 BUS 组
    wires_map: dict[str, WireGroup] = {}
    for wid in wire_rows:
        wg = WireGroup(
            primitive_id=wid,
            sheet_uuid=sheet.sheet_uuid,
            sheet_name=sheet.sheet_name,
            schematic_name=sheet.schematic_name,
        )
        for _, abody in attrs_by_parent.get(wid, []):
            if abody.get("key") == "NET" and abody.get("value"):
                nval = str(abody["value"]).strip()
                if nval and nval not in wg.net_names:
                    wg.net_names.append(nval)
        wires_map[wid] = wg

    buses_map: dict[str, BusGroup] = {}
    for bid, bbody in bus_rows.items():
        bg = BusGroup(
            primitive_id=bid,
            sheet_uuid=sheet.sheet_uuid,
            sheet_name=sheet.sheet_name,
            schematic_name=sheet.schematic_name,
        )
        bus_entry = bbody.get("busEntry")
        if isinstance(bus_entry, dict):
            for entry_id, entry_val in bus_entry.items():
                if isinstance(entry_val, dict):
                    bg.entries.append(
                        {
                            "id": entry_id,
                            "point_x": float(entry_val.get("pointX", 0.0)),
                            "point_y": _norm_y(
                                float(entry_val.get("pointY", 0.0)),
                                entry_val.get("yAxisDirection") or bbody.get("yAxisDirection"),
                            ),
                            "rotation": float(entry_val.get("rotation", 0.0)),
                            "order": entry_val.get("order"),
                        }
                    )
        for _, abody in attrs_by_parent.get(bid, []):
            if abody.get("key") == "NET" and abody.get("value"):
                bg.bus_name = str(abody["value"]).strip()
        buses_map[bid] = bg

    for lid, lbody in line_rows:
        lg = str(lbody.get("lineGroup") or "")
        ydir = lbody.get("yAxisDirection")
        seg = WireSegment(
            primitive_id=lid,
            line_group=lg,
            start_x=_clean_float(float(lbody.get("startX", 0.0))),
            start_y=_clean_float(_norm_y(float(lbody.get("startY", 0.0)), ydir)),
            end_x=_clean_float(float(lbody.get("endX", 0.0))),
            end_y=_clean_float(_norm_y(float(lbody.get("endY", 0.0)), ydir)),
        )
        if lg in wires_map:
            wires_map[lg].segments.append(seg)
        elif lg in buses_map:
            buses_map[lg].segments.append(seg)

    # 2. 组装 COMPONENT 及其实例化引脚
    components: list[ComponentInstance] = []
    for cid, cbody in comp_rows:
        attrs: dict[str, str] = {}
        for _, abody in attrs_by_parent.get(cid, []):
            k = str(abody.get("key") or "")
            if k:
                v = abody.get("value")
                attrs[k] = "" if v is None else str(v)

        sym_uuid = attrs.get("Symbol", "").strip()
        dev_uuid = attrs.get("Device", "").strip()
        sym_def = symbols.get(sym_uuid)
        role = DOC_TYPE_TO_ROLE.get(sym_def.doc_type, "part") if sym_def else "part"

        designator = attrs.get("Designator", "").strip()
        raw_val = attrs.get("Value", "").strip()
        raw_name = attrs.get("Name", "").strip()
        resolved_name = _resolve_value_expr(raw_name, attrs) if raw_name else raw_val
        value = raw_val or (resolved_name if role == "part" else "")

        cx = _clean_float(float(cbody.get("x", 0.0)))
        cy = _clean_float(_norm_y(float(cbody.get("y", 0.0)), cbody.get("yAxisDirection")))
        rot = float(cbody.get("rotation", 0.0))
        mirror = bool(cbody.get("isMirror", False))
        part_id = str(cbody.get("partId") or "")

        pins: list[PinInstance] = []
        if sym_def and sym_def.pins:
            # 若为多部件器件，优先筛选匹配当前 partId 的引脚；若单部件或 partId 缺失则取全部引脚
            matching_pins = [
                sp for sp in sym_def.pins if not part_id or not sp.part_id or sp.part_id == part_id
            ]
            if not matching_pins:
                matching_pins = list(sym_def.pins)

            for sp in matching_pins:
                ax, ay = transform_pin_coords(
                    cx,
                    cy,
                    sp.x,
                    sp.y,
                    rot,
                    mirror,
                    pin_y_dir=sp.y_axis_direction,
                    comp_y_dir="up",  # cy 已归一化为 Y-up
                )
                derived_pid = f"{cid}-{sp.pin_id}"
                nc_flag = pin_nc_overrides.get(derived_pid, sp.no_connect)
                pins.append(
                    PinInstance(
                        sheet_uuid=sheet.sheet_uuid,
                        sheet_name=sheet.sheet_name,
                        schematic_name=sheet.schematic_name,
                        component_id=cid,
                        designator=designator,
                        pin_id=derived_pid,
                        symbol_pin_id=sp.pin_id,
                        pin_number=sp.pin_number,
                        pin_name=sp.pin_name,
                        pin_type=sp.pin_type,
                        x=ax,
                        y=ay,
                        no_connect=nc_flag,
                    )
                )

        components.append(
            ComponentInstance(
                primitive_id=cid,
                sheet_uuid=sheet.sheet_uuid,
                sheet_name=sheet.sheet_name,
                schematic_name=sheet.schematic_name,
                role=role,
                designator=designator,
                value=value,
                name=resolved_name,
                symbol_uuid=sym_uuid,
                device_uuid=dev_uuid,
                part_id=part_id,
                x=cx,
                y=cy,
                rotation=rot,
                is_mirror=mirror,
                attrs=attrs,
                pins=pins,
            )
        )

    sheet.components = components
    sheet.wires = list(wires_map.values())
    sheet.buses = list(buses_map.values())
    sheet.floating_labels = floating_labels
    return sheet


def parse_eprj3_project(target_path: str | Path) -> ProjectModel:
    """离线解析完整 `.eprj3` 工程目录、索引文件或单个 `.esch2` 文件。"""
    p = Path(target_path).expanduser().resolve()

    if p.is_file() and p.suffix.lower() == ".esch2":
        sheet = parse_esch2_file(p)
        return ProjectModel(name=p.stem, root_path=str(p.parent), sheets=[sheet])

    if p.is_file() and p.suffix.lower() == ".eprj3":
        index_file = p
        project_dir = p.parent
    elif p.is_dir():
        project_dir = p
        candidates = sorted(project_dir.glob("*.eprj3"))
        index_file = candidates[0] if candidates else None
    else:
        raise FileNotFoundError(f"路径不存在或不支持的工程格式: {target_path}")

    project_name = project_dir.name
    universal: dict[str, Any] = {}
    sheets: list[SheetModel] = []
    loaded_paths: set[Path] = set()

    if index_file and index_file.is_file():
        idx = json.loads(index_file.read_text(encoding="utf-8"))
        project_name = str(idx.get("name") or project_dir.name)
        universal = (
            idx.get("config", {})
            .get("settings", {})
            .get("UNIVERSAL", {})
            .get("data", {})
        )
        profile = idx.get("profile", {})
        schematics = profile.get("schematics", {}) or {}
        sheet_entries = profile.get("sheets", {}) or {}

        ordered_sheets = sorted(
            sheet_entries.values(),
            key=lambda s: (
                str(s.get("schematic_uuid", "")),
                int(s.get("zIndex") if s.get("zIndex") is not None else 9999),
                str(s.get("title", "")),
            ),
        )
        for sinfo in ordered_sheets:
            suuid = str(sinfo.get("uuid") or "")
            stitle = str(sinfo.get("title") or "")
            sch_uuid = str(sinfo.get("schematic_uuid") or "")
            sch_meta = schematics.get(sch_uuid, {})
            sch_name = str(sch_meta.get("name") or "")
            z_idx = int(sinfo.get("zIndex") if sinfo.get("zIndex") is not None else 1)

            esch_path = project_dir / "sch" / sch_name / f"{stitle}.esch2"
            if esch_path.is_file():
                loaded_paths.add(esch_path.resolve())
                sheets.append(
                    parse_esch2_file(
                        esch_path,
                        sheet_uuid=suuid,
                        sheet_name=stitle,
                        schematic_uuid=sch_uuid,
                        schematic_name=sch_name,
                        z_index=z_idx,
                    )
                )

    # 兜底扫描索引未列出的 .esch2 文件
    sch_root = project_dir / "sch"
    if sch_root.is_dir():
        for esch_path in sorted(sch_root.rglob("*.esch2")):
            resolved = esch_path.resolve()
            if resolved not in loaded_paths:
                sheets.append(parse_esch2_file(resolved))

    return ProjectModel(
        name=project_name,
        root_path=str(project_dir),
        sheets=sheets,
        universal_settings=universal,
    )
