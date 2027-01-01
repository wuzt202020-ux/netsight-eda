# NetSight 图鉴 — 系统架构与模块接口契约（v0.1）

本文档定义 `Netsight-EDA` 的核心分层架构与数据契约，确保各模块高内聚、低耦合、可独立单元测试。

## 1. 运行时约束

- **Python 版本**：`>= 3.10`（兼顾本机 3.13 / 3.14 及评委常见环境）；
- **零重度依赖原则**：核心解析器、图谱引擎、审图工具、EDA CLI 桥接、OpenAI 兼容 HTTP 客户端全部基于 Python 标准库实现（`json`, `urllib`, `pathlib`, `subprocess`, `dataclasses`, `unittest`），评委克隆仓库后无需复杂依赖安装即可运行；
- **嘉立创 EDA 版本**：兼容桌面客户端 `V4.1.60+`（实测基线 `V4.1.148`）。

## 2. 六层模块划分

| 模块 | 职责 | 输入 | 输出 |
| --- | --- | --- | --- |
| `netsight.parser` | 离线解析 `.eprj3` 目录索引与各 `.esch2` 多段记录（`SYMBOL` / `FOOTPRINT` / `DEVICE` / `SCH_PAGE`），处理坐标翻转与旋转镜像引脚映射 | `.eprj3` 工程目录路径 | `ProjectModel`（图页、器件、引脚绝对坐标、导线线段、网络标签、电源标识、端口、总线） |
| `netsight.graph` | 将几何连线与电气命名合并为确定性语义图（点对点连通分量 + 同页/跨页 `NETLABEL`/`NETFLAG`/`PORT` 等价归并 + 总线展开） | `ProjectModel` | `SchematicGraph`（器件表、引脚表、网络表、邻接图、悬空集合） |
| `netsight.tools` | 向 Agent/CLI/MCP 暴露确定性只读审图工具（全部返回结构化 `ToolResult` + `EvidenceRef[]`） | `SchematicGraph` + 工具参数 | 标准化 JSON 证据包 |
| `netsight.bridge` | 封装 `lceda-pro` CLI 桥接，实现自动切页、`SCH_SelectControl.doSelectPrimitives`、`DMT_EditorControl.generateIndicatorMarkers`、`zoomToSelectedPrimitives` 与画布截图导出 | `EvidenceRef[]` + 会话 ID | 编辑器定位动作 + PNG 截图路径 |
| `netsight.agent` | 统一多厂商 `ChatAdapter` + 工具调用规划循环 + 证据引用校验 + 越界拒答护栏 | 自然语言问题 + `SchematicGraph` | `ReviewAnswer`（结论、引用证据、工具轨迹、可选截图） |
| `netsight.eval` | 加载 `cases/*/golden_qa.json`，对单模型或多厂商矩阵执行一键批测、准确率/定位率/拒答率打分，输出 Markdown/JSON 评测报告 | `cases/` + `providers.json` | 兼容性评测矩阵与复现日志 |

## 3. 核心证据链数据结构（所有审图工具强制遵守）

任何只读审图工具返回的命中对象都必须包含标准 `EvidenceRef`，确保既能向人类展示精确位置，又能直接喂给 `netsight.bridge` 驱动嘉立创 EDA 实时高亮：

```json
{
  "sheet_uuid": "38fc8f8474da4a79",
  "sheet_name": "P1",
  "schematic_name": "Schematic1",
  "primitive_id": "4dc7d7c4967a383f",
  "designator": "R1",
  "pin_number": "1",
  "pin_name": "1",
  "net_name": "VCC",
  "x": 400.0,
  "y": 630.0
}
```
