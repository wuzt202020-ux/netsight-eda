# NetSight 图鉴（Netsight-EDA）

> **#嘉立创EDA AI生态热身赛** ｜ **AI Agent 赛道**
>
> 面向 **嘉立创EDA 专业版（`.eprj3` + 本地桥接 CLI/MCP）** 的**可溯源原理图审图与问答智能体**：绝不让大模型盲猜电路连接，以零依赖确定性语义图谱引擎为内核（与官方 Protel2 网表 100% 电气等价），结合画布高亮/红圈特写联动、对外 MCP Server / Agent Skill 生态封装，以及多模型厂商兼容性评测矩阵，让原理图审图「有据可查、所答即所见、可一键复现」。

---

## 1. 核心痛点与设计理念

工程师接手陌生原理图、复用开源板卡或开展设计评审时，大量高频问题仍需人肉逐页翻查：
- 「哪些芯片引脚处于悬空状态？是否存在单端网络或拼写近似的漏连网络？」
- 「`R3` 上拉电阻两端分别连向哪个网络？上拉到 `3V3` 还是 `5V`？与器件供电域是否冲突？」
- 「`I2C_SDA` 跨越了哪几张图页？沿途挂接了哪些器件引脚与封装？」
- 「总线 `DATA[0:3]` 的位宽是多少？其中 `DATA1` 连向哪两个连接器引脚？」

直接把原始 `.eprj3` 文本丢给大模型往往产生**连接关系幻觉**；而传统 DRC/ERC 只能检查电气语法，无法回答设计意图问题。

**NetSight 图鉴采用「确定性内核 + 薄大模型层 + 编辑器实时溯源 + 标准化生态接口」架构**：

```text
用户自然语言审图问题 / 外部 AI 客户端（MCP & Skill）
        │
        ▼
[ 薄 LLM 编排层 (netsight.agent · 多厂商 OpenAI 兼容协议 + 越界拒答护栏) ]
   │  1) 意图拆解 → 结构化 Function Calling 工具调用
   │  2) 仅基于工具返回的确定性证据生成中文结论（查无此物 / 外部规格书参数强制拒答）
   ▼
[ 确定性语义图谱引擎 (netsight-core · 纯 Python 标准库零第三方依赖) ]
   ├── 离线解析 .eprj3 / .esch2（86 引脚真机校准 0 误差坐标 + 墓碑行归并 + 跨页合并 + 总线展开）
   ├── 与嘉立创 EDA V4.1.148 官方 Protel2 网表交叉核对：3 案 42 器件 / 32 网络 / 124 引脚 100% 电气等价
   └── 11 个只读审图工具（每条返回附带 {图页, 位号, 引脚, 网络, 图元ID, 坐标} EvidenceRef）
        │                                 │
        ▼（可选实时联动）                   ▼（标准生态接入 & 评测）
[ 嘉立创 EDA 桥接层 (netsight.bridge) ]   [ MCP Server / Skill / 多厂商兼容评测台 ]
   ├── 自动切换图页 + 选中高亮               ├── `python -m netsight.mcp.server`（零依赖 stdio MCP）
   ├── generateIndicatorMarkers 红圈标记     ├── `skills/netsight-eda-schematic-review/SKILL.md`
   └── zoomToRegion 聚焦缩放 + PNG 截图      └── 43 题黄金题库 × 多厂商兼容矩阵 (`netsight.eval`)
```

---

## 2. 项目目标验收表（持续更新）

| 序号 | 验收维度 | 量化指标 / 验收标准 | 当前状态 |
| --- | --- | --- | --- |
| G1 | `.eprj3` 原理图确定性解析 | 单页/多页跨页网络标签、电源标识、原生总线 `DATA[0:3]`、墓碑行归并、86 引脚 0 误差变换；CAL-07 官方网表交叉核对 3/3 案例 124/124 引脚 **100% 电气等价**（[netlist_cross_check.md](docs/netlist_cross_check.md)） | ✅ 已完成并 100% 验证 |
| G2 | 确定性只读审图工具集 | 提供 11 个确定性审图工具（`project_summary`、`find_net`、`pin_net`、`trace_pin`、`net_fanout`、`path_between`、`list_floating`、`cross_page_nets`、`power_tree`、`bom_attr`、`rule_checks`），3 案 74/74 黄金调用全绿，种子缺陷 100% 精准零误报 | ✅ 已完成并全绿 |
| G3 | 审图问答正确率与防幻觉 | **3 厂商同版本 129/129 全通过（100%）**：DeepSeek (`0.9833`)、Google Gemini `gemini-4-hydrogen` (`0.9907`)、月之暗面 Kimi `kimi-k3.2-flash` (`0.9851`)；三家可答均 **100% (34/34)**、越界拒答均 **100% (9/9，零编造)**、证据引用 **100%**、407/407 工具调用全部合法 | ✅ 已完成并三厂商全绿 |
| G4 | 嘉立创 EDA 画布联动溯源 | 在运行中的嘉立创EDA专业版（V4.1.60+，实测 V4.1.148）中自动切页、选中图元、打红圈指示标记、区域聚焦缩放并导出 PNG 截图；CLI `locate` 与 MCP `netsight_locate` 均已真机验证通过 | ✅ 已完成并真机验证 |
| G5 | 多模型厂商兼容性评测台 | 已落地 `netsight.eval` 43 题三维确定性评测与多厂商矩阵；**DeepSeek + Google Gemini + 月之暗面 Kimi 三厂商同版本 (`2be3011`) 全绿通过（`verified_vendor_count = 3`）**并归档完整脱敏日志（[compat_matrix.md](docs/benchmarks/live-3vendors-2be3011/compat_matrix.md)），内置 7 厂商模板支持一键横向扩展 | ✅ 已完成并三厂商全绿归档 |
| G6 | 一键复现与开源交付 | 3 套真实脱敏 `.eprj3` 异构工程 + 一键复现脚本（`cases/run_all_cases.py`）+ 三案说明卡片 + 29 项单测 + 三厂商真实跑批报告 + 演示脚本与投稿文案已入库；仅余录制演示视频并上传链接 | 🚧 仅待录制演示视频 |

### 真实多厂商大模型实测结果（`code_commit: 2be3011`，评分规范 `v1.1.1`，**兼容性加分厂商数 = 3**）

| 厂商 | 模型名 | 实际响应版本 | case01 通过率 | case02 通过率 | case03 通过率 | 拒答准确率 | 证据引用率 | 工具合规 | 综合得分 | 平均耗时 | 验证通过 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **DeepSeek** | `deepseek-chat` | `deepseek-flash` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 0.9186 | **0.9833** | 4123 ms | ✅ |
| **Google Gemini** | `gemini-4-hydrogen` | `gemini-4-hydrogen` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | **0.9702** | **0.9907** | 7195 ms | ✅ |
| **月之暗面 Kimi** | `kimi-k3.2-flash` | `kimi-k3.2-flash` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 0.9240 | **0.9851** | 22552 ms | ✅ |

> 三家厂商在精确同一代码基线 `2be3011` 与同一题库 `cases/golden_qa_v1.json`（SHA-256: `cf0461f4...`，含 34 道正常审图题 + 9 道越界拒答题及全部标准预期结果）上累计完成 **129 题真机实测（129/129 通过、407/407 合法工具调用、0 编造、0 伪造引用）**；适配层原生兼容标准 OpenAI 协议（DeepSeek）、Google Gemini `extra_content.google.thought_signature` 透传、以及 Kimi k3 思考模型 `temperature=1` + `reasoning_content` 透传与 429 限流退避恢复。
>
> - **完整脱敏日志与矩阵报告**：[docs/benchmarks/live-3vendors-2be3011/compat_matrix.md](docs/benchmarks/live-3vendors-2be3011/compat_matrix.md)（运行清单见 [run_manifest.json](docs/benchmarks/live-3vendors-2be3011/run_manifest.json)）。
> - **单厂商复跑命令**（配置 `.env` 后可直接复现三家完整 43 题测试）：
>   - DeepSeek：`python -m netsight.eval.run_provider --provider deepseek --providers providers.3vendors.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat/repro/providers/deepseek`
>   - Google Gemini：`python -m netsight.eval.run_provider --provider gemini --providers providers.3vendors.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat/repro/providers/gemini`
>   - 月之暗面 Kimi：`python -m netsight.eval.run_provider --provider moonshot --providers providers.3vendors.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat/repro/providers/moonshot`
> - **零 token 消耗离线复验全部三厂商 129 题评分**：
> ```powershell
> $env:PYTHONPATH = "src"
> python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question docs/benchmarks/live-3vendors-2be3011/providers/deepseek/per_question.jsonl --cases cases
> python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question docs/benchmarks/live-3vendors-2be3011/providers/gemini/per_question.jsonl --cases cases
> python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question docs/benchmarks/live-3vendors-2be3011/providers/moonshot/per_question.jsonl --cases cases
> ```

---

## 3. 目录结构

```text
Netsight-EDA/
├── README.md                 # 项目总览、验收表与快速上手
├── LICENSE                   # MIT 开源协议
├── pyproject.toml            # Python 包与命令行入口配置（Python >= 3.10，零外部依赖）
├── .env.example              # 多厂商 API 环境变量模板（真实 .env 已被 .gitignore 隔离）
├── providers.example.json    # 单厂商（DeepSeek）评测配置示例
├── providers.3vendors.example.json      # 已实测全绿的 3 厂商（DeepSeek + Google Gemini + Kimi）同版本配置
├── providers.multi_vendor.example.json  # 7 厂商（DeepSeek/Gemini/Kimi/通义/智谱/硅基流动/Ollama）多模型兼容配置模板
├── docs/
│   ├── architecture.md               # 系统架构与核心数据契约
│   ├── eprj3_format_calibration.md   # V4.1.148 真机格式校准规范（CAL-01~10）
│   ├── eval_scoring_spec.md          # 43 题三维确定性打分与多厂商兼容矩阵细则（v1.1.1）
│   ├── netlist_cross_check.md        # CAL-07 官方 Protel2 网表 100% 等价核对报告
│   ├── demo_video_script.md          # 3 分 40 秒参赛演示视频分镜脚本
│   ├── oshwhub_submission.md         # OSHWHub 参赛投稿文案与评审摘要
│   └── benchmarks/                   # 脱敏后的真实大模型 43 题跑批日志与矩阵归档
├── skills/
│   └── netsight-eda-schematic-review/
│       └── SKILL.md                  # 可直接挂载给 AI 助手的中文审图 Skill
├── scripts/
│   ├── netlist_cross_check.py        # 官方 Protel2 网表交叉核对脚本（可一键复跑）
│   ├── sanitize_eprj3.py             # .eprj3 工程脱敏清洗脚本
│   └── privacy_check.py              # 提交前隐私与密钥泄露扫描门禁
├── src/netsight/
│   ├── cli.py                # 命令行入口（info / tools / inspect / tool / locate / ask）
│   ├── models.py             # 统一数据结构与 EvidenceRef 证据契约
│   ├── parser/               # .eprj3 / .esch2 离线解析器
│   ├── graph/                # 器件-引脚-网络确定性图谱引擎
│   ├── tools/                # 11 个只读审图工具、OpenAI Schema 与规则体检
│   ├── bridge/               # 嘉立创EDA专业版画布高亮、红圈标记、缩放与截图联动
│   ├── agent/                # 多厂商 OpenAI 兼容适配层与可溯源问答编排
│   ├── eval/                 # Golden Q&A 评分器、单厂商跑批、多厂商兼容矩阵与离线重打分
│   └── mcp/                  # 零依赖 stdio JSON-RPC 2.0 MCP Server
├── cases/
│   ├── run_all_cases.py              # 评委友好一键复现总控脚本（5 项全自动检查 + 脱敏报告导出）
│   ├── golden_qa_v1.json             # 43 题黄金题库（34 可答 + 9 越界拒答，74 条标准工具调用）
│   ├── case01_basic_power_led/       # 单页 5V→3.3V LDO + 双 LED + NE555（含 README 与悬空脚 U2.7）
│   ├── case02_multipage_mcu_sensor/  # 3 页 MCU + EEPROM（含 README、跨页网络与 UART_TX/TXD 隐患）
│   └── case03_hierarchy_bus_audit/   # 混合电源域 + 比较器 + 原生总线 DATA[0:3]（含 README 与 4 项隐患）
└── tests/                    # 29 项自动化单元测试、真机案例回归与协议测试
```

---

## 4. 安装步骤与快速开始

### 4.1 环境要求与安装步骤

- **基础运行环境**：**Python 3.10+**。核心解析引擎、图谱、11 个审图工具、Agent 适配层、评测台与 MCP Server 均采用 **Python 标准库实现（零第三方依赖）**，无需联网安装额外 Python 依赖包。
- **可选：实时画布联动环境**：如需使用 `netsight locate`、`ask --locate` 或 MCP `netsight_locate`，需本机安装并运行 **嘉立创EDA 专业版客户端 V4.1.60+**（实测基线 `V4.1.148`），并启用内置 CLI 桥接能力（支持自动探测安装路径，也可在 `.env` 指定 `LCEDA_BIN`）。

```powershell
# 第一步：克隆仓库并进入目录
git clone https://github.com/wuzt202020-ux/netsight-eda.git
cd netsight-eda

# 第二步（二选一）：配置运行入口
# 方式 A（推荐 · 零安装直跑，无需改动系统 Python 环境）：
$env:PYTHONPATH = "src"
python -m netsight info

# 方式 B（标准可编辑安装，注册全局 `netsight` 与 `netsight-mcp` 命令）：
pip install --no-build-isolation -e .
netsight info

# 第三步（可选 · 仅调用云端大模型问答/跑批时需要）：
# 复制 .env.example 为本地 .env（已被 .gitignore 屏蔽），填入任意一家或多家厂商 Key
Copy-Item .env.example .env
```

### 4.2 零配置离线自检与单元测试

```powershell
$env:PYTHONPATH = "src"

# 1. 一键复现全部 3 套案例（解析核对 + 官方网表等价 + 规则 1/2/4 命中 + 高频工具 + 43 题 --mock）
python cases/run_all_cases.py

# 2. 查看模块状态与 11 个确定性审图工具
python -m netsight info
python -m netsight tools

# 3. 运行全部 29 项自动化测试（含 74 条黄金工具调用、43 题评分、多厂商协议透传、MCP 与一键复现回归）
python -m unittest discover -s tests -v

# 4. 复现 CAL-07 官方网表 100% 电气等价交叉核对
python scripts/netlist_cross_check.py --cases cases

# 5. 运行隐私与密钥安全扫描门禁
python scripts/privacy_check.py
```

### 4.3 原理图离线审图与画布联动定位

```powershell
# 离线解析工程总览 + 确定性规则体检
python -m netsight inspect cases/case03_hierarchy_bus_audit/project --rules

# 运行单个审图工具（支持全部 11 个只读工具）
python -m netsight tool cases/case02_multipage_mcu_sensor/project find_net --args '{"query":"I2C_SDA"}'

# 联动嘉立创 EDA 画布：自动切页 → 选中 → 打红圈聚焦 → 导出截图
python -m netsight locate cases/case01_basic_power_led/project --tool list_floating --headless --screenshot outputs/case01_floating.png
```

### 4.4 自然语言审图问答与多厂商评测矩阵

先复制 `.env.example` 为本地 `.env`（已被 `.gitignore` 忽略，绝不上传）并填入对应厂商 API Key（如 `DEEPSEEK_API_KEY`）：

```powershell
# 自然语言可溯源审图问答（支持 --report 导出 Markdown 报告、--locate 联动画布）
python -m netsight ask cases/case02_multipage_mcu_sensor/project "I2C_SDA 跨了哪几页？有哪些器件引脚？" --provider deepseek --report outputs/case02_report.md

# 无密钥离线验证 43 题评测与兼容矩阵全链路（--mock 确定性模式）
python -m netsight.eval.compat_matrix --providers providers.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat --mock

# 真实三厂商（DeepSeek + Google Gemini + 月之暗面 Kimi）同版本兼容矩阵跑批（去掉 --mock）
python -m netsight.eval.compat_matrix --providers providers.3vendors.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat

# 对已有 per_question.jsonl 离线重打分（不消耗模型 token）
python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question outputs/compat/<run_id>/providers/deepseek/per_question.jsonl --cases cases
```

### 4.5 作为 MCP Server 接入外部 AI 工具

支持标准 stdio JSON-RPC 2.0 换行协议，暴露 `netsight_inspect`、`netsight_tool`、`netsight_locate` 三个高层工具：

```json
{
  "mcpServers": {
    "netsight-eda": {
      "command": "python",
      "args": ["-m", "netsight.mcp.server", "--project", "<repo>/cases/case01_basic_power_led/project"],
      "env": {
        "PYTHONPATH": "<repo>/src"
      }
    }
  }
}
```

---

## 5. 三套可运行测试案例与预期结果（正常 + 异常场景）

仓库 `cases/` 内置 **3 套真实脱敏 `.eprj3` 异构工程**及对应的官方 Protel2 网表基线、预期摘要与 43 题黄金题库（[cases/golden_qa_v1.json](cases/golden_qa_v1.json)，34 道正常审图题 + 9 道越界/异常拒答题）。运行 `python cases/run_all_cases.py` 可一键校验全部 3 案；各案详情与单独预期结果如下：

| 案例目录与说明卡 | 工程形态与规模 | 核心运行命令 | 正常场景预期结果 | 异常 / 越界场景预期结果 |
| --- | --- | --- | --- | --- |
| [case01_basic_power_led](cases/case01_basic_power_led/README.md) | 单页 `P1` 5V→3.3V LDO + 双 LED + NE555（11 器件 / 8 网络 / 29 引脚） | `python -m netsight inspect cases/case01_basic_power_led/project --rules` | ① 官方网表 29/29 引脚 100% 等价；② `list_floating` 唯一命中 `U2.7 (DISCH)`；③ `U1` 第 2/4 脚 `VOUT` 同接 `3V3`；④ `rule_checks` 恰好 **1 项** `FLOATING_PIN`（0 误报） | 问不存在位号 `U99`、不存在网络 `SPI_MOSI` 或 `AMS1117-3.3` 最大输出电流时，明确拒答（`refused: true`），不编造连接或规格数值 |
| [case02_multipage_mcu_sensor](cases/case02_multipage_mcu_sensor/README.md) | 三页 `Power / MCU / Sensor` MCU + EEPROM（14 器件 / 10 网络 / 44 引脚） | `python -m netsight inspect cases/case02_multipage_mcu_sensor/project --rules` | ① 官方网表 44/44 引脚 100% 等价；② `cross_page_nets` 精确输出 5 个跨页网络（`3V3/GND` 跨 3 页，`I2C_SDA/I2C_SCL/UART_RX` 跨 2 页）；③ `rule_checks` 恰好 **2 项** `SINGLE_PIN_NET` 互指 `UART_TX (U2.6, MCU)` ↔ `UART_TXD (J2.3, Sensor)` 拼写失配隐患 | 问不存在位号 `U5`、不存在网络 `CAN_H` 或 MCU 闪存容量/最大主频规格时，明确拒答，不将记忆数值当作工程事实 |
| [case03_hierarchy_bus_audit](cases/case03_hierarchy_bus_audit/README.md) | 单页 `Main` 5V/3V3 混合电源域 + 比较器 + 原生总线 `DATA[0:3]`（17 器件 / 14 网络 + 总线 / 51 引脚） | `python -m netsight inspect cases/case03_hierarchy_bus_audit/project --rules` | ① 官方网表 51/51 引脚 100% 等价；② `find_net DATA[0:3]` 展开 4 路总线成员 `DATA0..DATA3`；③ `rule_checks` 恰好 **4 项**隐患（`U3.6` 悬空、`FAULT2` 单端、`U2` 5V 供电但 `I2C_SDA/SCL` 经 `R2/R3` 上拉至 `3V3` 电源域冲突×2），分压电阻 `R4` **0 误报** | 问不存在位号 `U99`、不存在总线 `ADDR[0:7]` 或 `AT24C02` 数据手册页写入周期时间时，明确拒答并建议查阅官方数据手册 |

---

## 6. 已知限制与适用边界

为便于评审与社区用户准确评估适用范围，当前版本明确声明以下边界：

1. **专注原理图语义审图，暂不含 PCB 布线/物理规则检查**：核心解析与审图工具聚焦 `.eprj3` / `.esch2` 原理图电气拓扑、跨页网络、总线、供电域与 BOM 属性，暂不涉及 PCB 走线阻抗、间距 DRC 或 3D 干涉审查。
2. **确定性图谱不替代外部器件数据手册与电路仿真**：工程内未存储芯片内部电气极限（如结温、最大电流、页写入周期）或波形仿真结果；遇到此类问题时 Agent 严格执行越界拒答，提示工程师查阅对应器件官方数据手册或使用专业仿真工具。
3. **画布实时高亮与截图依赖本地嘉立创 EDA 专业版**：离线解析、11 个只读工具、自然语言问答与多厂商评测可在无 EDA 客户端环境下独立运行；`locate` / `ask --locate` / MCP `netsight_locate` 需本机已启动嘉立创 EDA 专业版 V4.1.60+（前台可见窗口中可完整呈现红圈标记与区域特写缩放）。
4. **云端模型速率限制与响应耗时差异**：大批量跑批（43 题约 120–150 次 API 请求）在部分厂商免费或低并发档位可能触发 HTTP 429 限流；适配层已内置 `Retry-After` 指数退避重试机制保障零失败收官，但平均延迟会受对应厂商网关与思考模型推理时长影响。

---

## 7. 迭代路线图

- **Phase 0（已完成）**：双端环境打通（嘉立创 EDA `V4.1.148` + 原生 Python MCP/CLI）、选题定案、隐私门禁与 Git 开源仓库初始化。
- **Phase 1（已完成）**：86 引脚真机校准 + `.eprj3` 离线解析器 + 确定性图谱引擎 + 11 个只读审图工具 + 3 套真实脱敏工程与官方网表 100% 等价验证。
- **Phase 2（已完成）**：薄 LLM 多厂商适配层（DeepSeek API 首发）+ 越界拒答护栏 + 嘉立创 EDA 画布高亮/红圈/聚焦/截图联动 + Markdown 审图报告。
- **Phase 3（已完成）**：43 题三维确定性评测与多厂商兼容矩阵（`netsight.eval`）+ 对外 MCP Server 与中文 Skill 全部完工。
- **Phase 4（三厂商 129/129 真机全绿归档，进入最终录屏与提交）**：一键复现套件（`cases/run_all_cases.py`）、三案说明卡片、7 厂商配置模板、**DeepSeek + Google Gemini (`gemini-4-hydrogen`) + 月之暗面 Kimi (`kimi-k3.2-flash`) 三厂商同版本 129/129 全绿归档**与演示脚本/投稿文案全部就绪，按 [demo_video_script.md](docs/demo_video_script.md) 完成录屏即可提交参赛。
