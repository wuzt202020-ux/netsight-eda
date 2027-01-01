# NetSight 图鉴（Netsight-EDA）

> **#嘉立创EDA AI生态热身赛** ｜ **AI Agent 赛道**
>
> 面向 **嘉立创EDA 专业版（`.eprj3` + 本地桥接 CLI/MCP）** 的**可溯源原理图审图与问答智能体**：绝不让大模型盲猜电路连接，以确定性语义图谱引擎为内核，结合画布高亮/指示标记联动定位与多模型厂商兼容性评测矩阵，让原理图审图「有据可查、所答即所见、可一键复现」。

---

## 1. 核心痛点与设计理念

工程师接手陌生原理图、复用开源板卡或开展设计评审时，大量高频问题仍需人肉逐页翻查：
- 「哪些芯片引脚处于悬空状态？是否存在单端网络？」
- 「`R5` 限流/上拉电阻两端分别连向哪个网络？上拉到 `3V3` 还是 `5V`？」
- 「`I2C_SDA` 跨越了哪几张图页？沿途挂接了哪些器件与封装？」
- 「这条供电路径从输入端经过哪些器件流向地？」

直接把原始 `.eprj3` 文本丢给大模型往往产生**连接关系幻觉**；而传统 DRC/ERC 只能检查电气语法，无法回答设计意图问题。

**NetSight 图鉴采用「确定性内核 + 薄大模型层 + 编辑器实时溯源」三段式架构**：

```text
用户自然语言审图问题
        │
        ▼
[ 薄 LLM 编排层 (ChatAdapter · 支持多厂商 OpenAI 兼容协议) ]
   │  1) 意图拆解 → 结构化工具调用计划
   │  2) 仅基于工具返回的确定性证据生成中文结论（查无此物强制拒答）
   ▼
[ 确定性语义图谱引擎 (netsight-core · 纯 Python 标准库) ]
   ├── 离线解析 .eprj3 / .esch2（器件、引脚坐标、导线、跨页网络标签、电源标识、总线、层次端口）
   ├── 构建「器件 ↔ 引脚 ↔ 网络 ↔ 图页」确定性图谱
   └── 10+ 只读审图工具（每条返回严格附带 {图页, 位号, 引脚, 网络, 图元ID, 坐标} 证据）
        │
        ▼（可选实时联动）
[ 嘉立创 EDA 专业版桥接层 (lceda-pro CLI / MCP) ]
   └── 自动切换图页 → doSelectPrimitives 选中 → generateIndicatorMarkers 打指示标记
       → zoomToSelectedPrimitives 聚焦缩放 → getCurrentRenderedAreaImage 截图嵌入报告
```

---

## 2. 项目目标验收表（持续更新）

| 序号 | 验收维度 | 量化指标 / 验收标准 | 当前状态 |
| --- | --- | --- | --- |
| G1 | `.eprj3` 原理图确定性解析 | 支持单页、多页跨页网络标签、电源标识、总线/层次端口解析，不依赖 Node.js | 🚧 规划中（Phase 1） |
| G2 | 确定性只读审图工具集 | 提供 `find_net`、`pin_net`、`trace_pin`、`list_floating`、`path_between`、`net_fanout`、`cross_page_nets`、`power_tree`、`bom_attr`、`rule_checks` 等工具并附坐标证据 | 🚧 规划中（Phase 1） |
| G3 | 审图问答正确率与防幻觉 | 在 3 套异构测试工程 × ≥30 道黄金题集上：答案正确率 ≥95%，证据定位率 100%，越界问题拒答率 ≥90% | 🚧 规划中（Phase 2） |
| G4 | 嘉立创 EDA 画布联动溯源 | 命中对象可在运行中的嘉立创EDA专业版（V4.1.60+）中自动选定、打指示标记、缩放并导出截图报告 | 🚧 规划中（Phase 2） |
| G5 | 多模型厂商兼容性评测台 | 同一版本代码 × 同一套测试集支持一键跨厂商跑批，输出含模型名/版本/命令/预期/实测结果的兼容矩阵（首发 DeepSeek API，支持扩展多家厂商） | 🚧 规划中（Phase 3） |
| G6 | 一键复现与开源交付 | ≥3 个异构可运行测试案例、完整运行日志、中文文档与端到端演示视频 | 🚧 持续推进 |

---

## 3. 目录结构

```text
Netsight-EDA/
├── README.md                 # 项目总览与目标验收表
├── LICENSE                   # MIT 开源协议
├── pyproject.toml            # Python 包配置（要求 Python >= 3.10）
├── .env.example              # 模型 API 配置模板（切勿提交真实 .env）
├── docs/
│   └── architecture.md       # 系统架构与核心模块接口契约
├── src/netsight/             # 核心源码包
│   ├── cli.py                # 命令行入口
│   ├── parser/               # （Phase 1）.eprj3 / .esch2 离线解析器
│   ├── graph/                # （Phase 1）器件-引脚-网络确定性图谱引擎
│   ├── tools/                # （Phase 1）只读审图工具与规则检查
│   ├── bridge/               # （Phase 2）嘉立创EDA客户端定位、指示标记与截图联动
│   ├── agent/                # （Phase 2）多厂商 ChatAdapter 与可溯源问答编排
│   └── eval/                 # （Phase 3）Golden Q&A 评分器与多模型兼容评测矩阵
├── cases/                    # 至少 3 个异构可复现测试工程与黄金题库
└── tests/                    # 自动化单元测试与回归测试
```

---

## 4. 快速开始（当前骨架验证）

要求：**Python 3.10+**（核心引擎采用 Python 标准库，零重度第三方依赖），可选配合 **嘉立创EDA 专业版客户端 V4.1.60+**。

```powershell
# 1. 运行命令行骨架自检
$env:PYTHONPATH = "src"
python -m netsight info

# 2. 运行冒烟单元测试
python -m unittest discover -s tests -v
```

---

## 5. 迭代路线图

- **Phase 0（已完成）**：双端环境打通（嘉立创 EDA `V4.1.148` + 原生 Python MCP/CLI）、选题定案、Git 开源仓库初始化。
- **Phase 1（进行中）**：`.eprj3` 原理图解析器 + 确定性图谱引擎 + 只读审图工具集 + 3 套异构测试工程构建。
- **Phase 2**：薄 LLM 工具编排（DeepSeek API 首发）+ 嘉立创 EDA 画布指示标记与截图联动 + 审图报告导出。
- **Phase 3**：Golden Q&A 自动评测 + 多模型厂商兼容性跑批矩阵 + Agent Skill / MCP 形态封装 + 演示视频与最终交付。
