"""NetSight 图鉴核心数据模型与证据链结构定义。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class EvidenceRef:
    """可回溯至原理图精确位置与嘉立创 EDA 图元的标准证据指针。"""

    sheet_uuid: str
    sheet_name: str
    schematic_name: str
    primitive_id: str
    designator: str = ""
    pin_number: str = ""
    pin_name: str = ""
    net_name: str = ""
    x: float | None = None
    y: float | None = None
    kind: str = "pin"  # pin | component | wire | netflag | netport | bus | netlabel

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SymbolPinDef:
    """符号文档（SYMBOL 段）内定义的局部引脚模板。"""

    pin_id: str
    part_id: str
    x: float
    y: float
    length: float
    rotation: float
    y_axis_direction: str = "up"
    pin_number: str = ""
    pin_name: str = ""
    pin_type: str = "Undefined"
    no_connect: bool = False


@dataclass
class SymbolDef:
    """嵌入式符号文档模型。"""

    uuid: str
    title: str
    doc_type: int  # 2=PART, 17=BLOCK, 18=NETFLAG, 19=NETPORT, 20=SHEET, 21=NON_ELEC, 22=SHORT
    parts: dict[str, dict[str, Any]] = field(default_factory=dict)
    pins: list[SymbolPinDef] = field(default_factory=list)


@dataclass
class PinInstance:
    """原理图图页上具体器件的实例化引脚（带实测校准后的精确绝对坐标）。"""

    sheet_uuid: str
    sheet_name: str
    schematic_name: str
    component_id: str
    designator: str
    pin_id: str  # <component_id>-<symbol_pin_id>
    symbol_pin_id: str
    pin_number: str
    pin_name: str
    pin_type: str
    x: float
    y: float
    no_connect: bool = False
    net_name: str = ""

    @property
    def ref_key(self) -> str:
        return f"{self.designator}.{self.pin_number}" if self.designator else f"{self.component_id}.{self.pin_number}"

    def to_evidence(self) -> EvidenceRef:
        return EvidenceRef(
            sheet_uuid=self.sheet_uuid,
            sheet_name=self.sheet_name,
            schematic_name=self.schematic_name,
            primitive_id=self.component_id,
            designator=self.designator,
            pin_number=self.pin_number,
            pin_name=self.pin_name,
            net_name=self.net_name,
            x=self.x,
            y=self.y,
            kind="pin",
        )


@dataclass
class ComponentInstance:
    """图页上的器件或特殊符号实例（part / netflag / netport / sheet 等）。"""

    primitive_id: str
    sheet_uuid: str
    sheet_name: str
    schematic_name: str
    role: str  # part | netflag | netport | sheet | block_symbol | non_electrical | short_symbol
    designator: str
    value: str
    name: str
    symbol_uuid: str
    device_uuid: str
    part_id: str
    x: float
    y: float
    rotation: float
    is_mirror: bool
    attrs: dict[str, str] = field(default_factory=dict)
    pins: list[PinInstance] = field(default_factory=list)

    @property
    def net_override(self) -> str:
        """对于 netflag / netport 返回其承载的显式网络名。"""
        if self.role == "netflag":
            return (self.attrs.get("Global Net Name") or self.attrs.get("Name") or "").strip()
        if self.role == "netport":
            return (self.attrs.get("Name") or self.attrs.get("Global Net Name") or "").strip()
        return ""

    def to_evidence(self, net_name: str = "") -> EvidenceRef:
        return EvidenceRef(
            sheet_uuid=self.sheet_uuid,
            sheet_name=self.sheet_name,
            schematic_name=self.schematic_name,
            primitive_id=self.primitive_id,
            designator=self.designator,
            net_name=net_name or self.net_override,
            x=self.x,
            y=self.y,
            kind="component" if self.role == "part" else self.role,
        )


@dataclass
class WireSegment:
    """单条导线或总线线段（统一 Y 向上坐标）。"""

    primitive_id: str
    line_group: str
    start_x: float
    start_y: float
    end_x: float
    end_y: float


@dataclass
class WireGroup:
    """原理图导线连通组（WIRE 记录 + 成员 LINE + ATTR NET）。"""

    primitive_id: str
    sheet_uuid: str
    sheet_name: str
    schematic_name: str
    segments: list[WireSegment] = field(default_factory=list)
    net_names: list[str] = field(default_factory=list)


@dataclass
class BusGroup:
    """原理图总线组（BUS 记录 + 成员 LINE + busEntry + ATTR NET）。"""

    primitive_id: str
    sheet_uuid: str
    sheet_name: str
    schematic_name: str
    bus_name: str = ""
    segments: list[WireSegment] = field(default_factory=list)
    entries: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class FloatingNetLabel:
    """图页级 _NETLABEL_ 属性（可能贴附导线或孤立悬浮）。"""

    primitive_id: str
    sheet_uuid: str
    sheet_name: str
    schematic_name: str
    name: str
    x: float
    y: float
    parent_id: str = ""


@dataclass
class SheetModel:
    """单张原理图图页的完整离线解析结果。"""

    sheet_uuid: str
    sheet_name: str
    schematic_uuid: str
    schematic_name: str
    source_path: str
    z_index: int = 1
    symbols: dict[str, SymbolDef] = field(default_factory=dict)
    components: list[ComponentInstance] = field(default_factory=list)
    wires: list[WireGroup] = field(default_factory=list)
    buses: list[BusGroup] = field(default_factory=list)
    floating_labels: list[FloatingNetLabel] = field(default_factory=list)


@dataclass
class ProjectModel:
    """整个 `.eprj3` 工程的原理图解析结果。"""

    name: str
    root_path: str
    sheets: list[SheetModel] = field(default_factory=list)
    universal_settings: dict[str, Any] = field(default_factory=dict)

    @property
    def net_label_cross_page(self) -> bool:
        return bool(self.universal_settings.get("netLabelCrossPageConnection", True))

    @property
    def net_flag_cross_layer(self) -> bool:
        return bool(self.universal_settings.get("netFlagCrossLayerConnection", True))


@dataclass
class NetInfo:
    """跨页归并后的确定性全局网络信息。"""

    name: str
    is_explicit: bool
    is_power: bool
    is_ground: bool
    sheets: list[str] = field(default_factory=list)
    pins: list[PinInstance] = field(default_factory=list)
    wire_ids: list[str] = field(default_factory=list)
    flag_evidences: list[EvidenceRef] = field(default_factory=list)
    port_evidences: list[EvidenceRef] = field(default_factory=list)

    @property
    def fanout(self) -> int:
        return len(self.pins)


@dataclass
class BusInfo:
    """展开后的总线语义信息（例如 DATA[0:3] -> DATA0..DATA3）。"""

    bus_name: str
    sheet_name: str
    primitive_id: str
    prefix: str
    start_index: int
    end_index: int
    members: list[str] = field(default_factory=list)


@dataclass
class RuleFinding:
    """确定性审图规则命中项。"""

    rule_id: str
    severity: str  # error | warning | info
    title: str
    message: str
    evidences: list[EvidenceRef] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "title": self.title,
            "message": self.message,
            "evidences": [e.to_dict() for e in self.evidences],
            "metadata": self.metadata,
        }


@dataclass
class ToolResult:
    """审图工具统一返回结构（强结构化 + 强制证据链）。"""

    tool: str
    ok: bool
    summary: str
    data: Any
    evidences: list[EvidenceRef] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "ok": self.ok,
            "summary": self.summary,
            "data": self.data,
            "evidences": [e.to_dict() for e in self.evidences],
        }
