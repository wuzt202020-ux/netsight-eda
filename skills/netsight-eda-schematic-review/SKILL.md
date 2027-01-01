---
name: netsight-eda-schematic-review
description: 用 NetSight 图鉴（netsight-eda）对嘉立创EDA专业版 `.eprj3` 原理图做可溯源审图问答、11 个确定性工具调用、规则体检与画布高亮/红圈截图联动。当用户询问原理图网络、引脚连接、跨页网络、悬空引脚、电源路径、BOM 属性、设计隐患，或需要把审图结果在嘉立创EDA中实时定位时使用。
---

# NetSight 图鉴 — 原理图可溯源审图 Skill

## 1. 这是什么

NetSight 图鉴（`netsight-eda`）面向 **嘉立创EDA专业版（V4.1.60+，实测基线 V4.1.148）** 的 `.eprj3` 文件夹工程，提供：

- **确定性离线图谱内核**：纯 Python 标准库解析 `.eprj3` / `.esch2`（含多文档 SYMBOL/FOOTPRINT/DEVICE/BLOB/SCH_PAGE、墓碑行归并、坐标零误差变换、跨页网络合并、总线展开），不依赖 Node.js、不启动 GUI；
- **11 个只读审图工具**：每个结论返回强结构化 `ToolResult` + 可点击定位的 `EvidenceRef` 坐标证据；
- **画布联动**：`locate` 自动切页 → 选中图元 → 打红圈指示标记 + 视口特写放大 → 导出 PNG 截图；
- **多厂商 Agent 与评测台**：OpenAI 兼容适配层（DeepSeek / 通义千问 / 智谱 / Kimi / OpenAI / 本地 Ollama、llama.cpp 等）+ 43 题模拟/真实跑批与兼容矩阵。

核心原则：**绝不让大模型盲猜电路连接**。任何回答必须建立在工具返回的图谱证据之上；查无此物必须明确拒答。

## 2. 何时触发本 Skill

- 用户给出 `.eprj3` 工程目录/索引，询问「哪些引脚悬空」「R3 上拉到哪个网络」「I2C_SDA 跨了哪几页」「从 VIN 到 GND 经过哪些器件」「有没有单端网络/电源域隐患」等审图问题；
- 用户需要生成工程结构总览、BOM 属性核对、规则体检报告；
- 用户希望把审图命中项在嘉立创EDA画布中高亮、打红圈并截图；
- 用户需要对外展示审图 Agent 的多厂商兼容性评测（同一题库 × 多模型跑批矩阵）。

不适用：纯电路理论答疑（无需工具时直接回答）、PCB 版图布线精修、修改工程内容（NetSight 所有审图工具均为**只读**）。

## 3. 前置条件与快速验证

> 以下命令均在仓库根目录执行；零第三方依赖，仅需 **Python 3.10+**。

```bash
# 未安装包时：设置 PYTHONPATH 指向 src（Windows PowerShell 用 $env:PYTHONPATH="src"）
export PYTHONPATH=src

# 1) 自检模块与 11 个工具
python -m netsight info
python -m netsight tools

# 2) 离线解析任意 .eprj3 工程并做规则体检
python -m netsight inspect <project_dir_or_file.eprj3> --rules
```

画布联动前置：本机运行 **嘉立创EDA专业版 V4.1.60+** 并打开目标工程（或传入 `--headless` 由桥接打开临时会话）。桥接不可用时 `inspect/tool` 仍可离线工作。

## 4. 三种使用形态

### 4.1 CLI（最简）

```bash
# 结构总览 + 规则检查
python -m netsight inspect cases/case01_basic_power_led/project --rules

# 运行单个确定性工具（--args 为 JSON）
python -m netsight tool cases/case02_multipage_mcu_sensor/project find_net --args '{"query":"I2C_SDA"}'
python -m netsight tool cases/case03_hierarchy_bus_audit/project rule_checks

# 画布联动：执行工具 → 高亮选中 → 打红圈放大 → 截图
python -m netsight locate cases/case01_basic_power_led/project --tool list_floating --screenshot outputs/case01_floating.png

# 自然语言审图问答（需配置模型环境变量，见 §7）
python -m netsight ask cases/case01_basic_power_led/project "哪些引脚悬空？" --provider deepseek
python -m netsight ask cases/case01_basic_power_led/project "R1 限流电阻两端接哪里？" --locate --screenshot outputs/case01_r1.png
```

### 4.2 MCP Server（挂进任意支持 MCP 的 AI 工具）

以零依赖 stdio JSON-RPC 2.0 换行协议提供 3 个高层工具：

```bash
PYTHONPATH=src python -m netsight.mcp.server --project cases/case01_basic_power_led/project
```

安装后（`pip install -e .`）也可直接执行 `netsight-mcp --project <path>`。等价 MCP 客户端配置示例（按实际仓库位置替换 `<repo>`）：

```json
{
  "mcpServers": {
    "netsight-eda": {
      "command": "python",
      "args": ["-m", "netsight.mcp.server", "--project", "<repo>/cases/case01_basic_power_led/project"],
      "env": {"PYTHONPATH": "<repo>/src"}
    }
  }
}
```

| MCP 工具 | 作用 | 关键参数 |
| --- | --- | --- |
| `netsight_inspect` | 工程结构总览（可选规则体检） | `project?`, `rules?` |
| `netsight_tool` | 调用 11 个确定性审图工具之一 | `tool`（必填）, `arguments?`, `project?` |
| `netsight_locate` | 执行工具并在嘉立创EDA画布高亮/打红圈/截图 | `tool`（必填）, `arguments?`, `screenshot_path?`, `session_id?`, `clear_after?`, `headless?` |

### 4.3 Python API（嵌入自有 Agent）

```python
from netsight.graph import SchematicGraph
from netsight.parser import parse_eprj3_project
from netsight.tools import SchematicToolSuite

graph = SchematicGraph.from_project(parse_eprj3_project("cases/case01_basic_power_led/project"))
suite = SchematicToolSuite(graph)
res = suite.call("list_floating", {})
print(res.summary)                # 人类可读结论
print(res.to_dict()["evidences"]) # 可定位的 EvidenceRef 坐标证据
```

## 5. 11 个确定性只读审图工具速查

| 工具 | 入参 | 典型用途 |
| --- | --- | --- |
| `project_summary` | `{}` | 图页/器件/网络/总线/悬空脚数量总览 |
| `find_net` | `{"query": "网络名或总线名"}` | 网络成员、所在图页、坐标证据；总线名如 `DATA[0:3]` 返回位宽与成员 `DATA0..DATA3` |
| `pin_net` | `{"designator": "U2", "pin": "7"}` | 指定引脚所属网络 / 是否悬空或 NC / 同网络其他引脚；`pin` 可填引脚号或引脚名（如 `DISCH`、`SDA`） |
| `trace_pin` | `{"designator": "R3", "pin": "2", "expand_passives": true}` | 从引脚出发追溯网络，并可穿透电阻/电容/LED 等二端无源器件查对端网络 |
| `net_fanout` | `{"net_name": "3V3"}` | 网络的精确扇出数、分布图页与全部挂载引脚 |
| `path_between` | `{"start": "VIN", "end": "GND", "ignore_ground": true}` | 两个器件或网络之间的最短电气路径 |
| `list_floating` | `{}` 或 `{"designator": "U2", "sheet_name": "P1"}` | 全部未连接且未标 NO_CONNECT 的悬空引脚 |
| `cross_page_nets` | `{}` | 跨越 ≥2 张图页的网络及其图页分布 |
| `power_tree` | `{}` | 电源网络、地网络、稳压变换链路与各电源域下游器件 |
| `bom_attr` | `{"designator": "R1"}` 或 `{"keyword": "4.7k"}` | 阻容值、封装、料号、所在图页等 BOM 属性 |
| `rule_checks` | `{}` | 悬空引脚、单端孤立网络（含拼写近似配对）、电源域交叉/上拉电平不匹配、孤立悬浮网络标签 |

所有工具返回统一结构：`{tool, ok, summary, data, evidences[]}`；`EvidenceRef` 含 `sheet_uuid / sheet_name / schematic_name / primitive_id / designator / pin_number / pin_name / net_name / x / y / kind`。

## 6. 推荐工作范式（给 AI 助手的操作规程）

1. **先看全貌**：不确定工程规模时先调用 `project_summary` 或 `netsight_inspect`；
2. **再查明细**：按问题选择工具（悬空 → `list_floating`；某脚接哪 → `pin_net`；某网络成员 → `find_net` / `net_fanout`；回路 → `path_between` / `trace_pin`；跨页 → `cross_page_nets`；隐患 → `rule_checks`；BOM → `bom_attr`）；
3. **回答带证据**：中文结论必须列出位号、引脚号/引脚名、网络名与图页；引用 `evidences` 中的真实坐标/图元 ID，不得编造；
4. **越界必拒答**：
   - 工具返回 `found: false`（如查询 `U99`、`SPI_MOSI`）→ 明确说明「当前原理图工程中不存在该器件/网络」，禁止臆测连接；
   - 询问芯片规格书参数（最大电流、Flash 容量、页写入时间等）→ 说明「工程内无该规格书参数，无法从工程确定，需查阅对应器件的数据手册」，**不得把记忆值当作工程证据**；
5. **需要视觉溯源时**：对命中证据调用 `netsight_locate`（或 CLI `locate`）打红圈并截图，把截图路径与结论一并交付；
6. **规则检查解读**：`rule_checks` 返回 `finding_count` 与 `findings[]`，按 `rule_id / severity / metadata` 解读；对故意保留的缺陷（如悬空演示脚）应如实报告，不要擅自修改工程。

## 7. 多厂商问答与评测矩阵

配置环境变量（**不要把密钥写入任何文件或提交到仓库**；仓库 `.env` 已被 `.gitignore` 忽略，参考 `.env.example` 与 `providers.example.json`）：

```bash
# DeepSeek 示例（在本地 .env 或系统环境变量中设置，变量名按 providers 配置）
# DEEPSEEK_API_KEY=<your-key>
python -m netsight ask cases/case01_basic_power_led/project "哪些引脚悬空？" --provider deepseek --report outputs/report.md
```

自动评测与兼容矩阵（纯离线自检用 `--mock`，真实跑批去掉 `--mock`）：

```bash
# 单厂商 43 题（--mock 基于每题 expected_tool_calls 确定性本地模拟，无需 API Key）
python -m netsight.eval.run_provider --provider mock_deterministic --golden cases/golden_qa_v1.json --cases cases --out outputs/compat/demo/providers/mock --mock

# 多厂商兼容矩阵：输出 compat_matrix.json / compat_matrix.md / run_manifest.json
python -m netsight.eval.compat_matrix --providers providers.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat

# 对已有 per_question.jsonl 离线重打分（不重新调用模型）
python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question outputs/compat/<run_id>/providers/<id>/per_question.jsonl --cases cases
```

评测口径：三维确定性打分（`fact_score` 事实命中+工具合规、`evidence_score` 证据引用、`refusal_score` 越界拒答）；`verified_pass` 要求三案 `status=ok`、可答准确率 ≥95%、证据引用率 ≥95%、拒答准确率 ≥90%、工具合规 ≥85% 且有效工具调用 >0，并记录 `code_commit / golden_sha256 / scoring_spec_version / prompt_template_version` 以便跨厂商同版本比较。

## 8. 示例：一次完整的审图问答

用户问：「I2C_SDA 跨了哪几页？上拉电阻是谁？R3 两端接哪里？」

```bash
python -m netsight tool cases/case02_multipage_mcu_sensor/project find_net --args '{"query":"I2C_SDA"}'
python -m netsight tool cases/case02_multipage_mcu_sensor/project pin_net --args '{"designator":"R3","pin":"1"}'
python -m netsight tool cases/case02_multipage_mcu_sensor/project pin_net --args '{"designator":"R3","pin":"2"}'
python -m netsight locate cases/case02_multipage_mcu_sensor/project --tool find_net --args '{"query":"I2C_SDA"}' --screenshot outputs/case02_i2c_sda.png
```

回答应给出：`I2C_SDA` 跨 `MCU` 与 `Sensor` 两页，成员 `U2.5`(PB0 (SDA))、`U3.5`(SDA)、`R3.2`；`R3` 一端接 `3V3`、另一端接 `I2C_SDA`，即 `R3` 为 `I2C_SDA` 的 4.7kΩ 上拉电阻；并附上证据与截图路径。

## 9. 边界、隐私与排障

- **只读安全**：11 个工具与 `inspect` 不修改任何工程文件；`locate` 仅操作编辑器选中状态/指示标记与截图输出，不改电路。
- **隐私**：公开交付物不包含本机用户名路径、个人邮箱、真实账号 UUID 或 API Key；`providers.json` 只写 `api_key_env` 环境变量名；评测日志经 `redact_secrets()` 脱敏；示例工程入库前用 `scripts/sanitize_eprj3.py` 清洗并在提交前运行 `scripts/privacy_check.py`。
- **排障**：
  - `cannot find .eprj3` → 确认传入的是工程目录或 `.eprj3` 索引文件；
  - `locate` 失败 → 检查嘉立创EDA专业版是否运行（V4.1.60+）与桥接是否已连接（`doctor`），必要时用 `--headless` 或显式 `--session`；
  - `run_provider` 报缺少环境变量 → 该厂商 `api_key_env` 未配置，可先用 `--mock` 验证链路；
  - 规则检查无命中但目测有隐患 → `rule_checks` 是确定性离线规则（悬空/单端/拼写/电源域/悬浮标签），不替代官方 DRC；可结合 `find_net/pin_net` 逐项核对。
