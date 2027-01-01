# OSHWHub 参赛投稿文案与评审摘要 — NetSight 图鉴（Netsight-EDA）

> 对应赛事：《嘉立创EDA AI驱动硬件开发工具生态热身赛｜最高奖金10万元》
> 全部数据均为真实运行实测并可一键复跑验证；提交活动页时仅需将 `<待填入演示视频链接>` 替换为实际视频地址。

---

## 0. 报名立项表单精炼参考（对应官方「报名立项」4 项核心字段）

以下内容严格对应活动页「报名立项」阶段的 4 项官方人工审核要点，可直接按实际表单字段摘取填写：

1. **目标用户与核心任务**：面向硬件工程师、开源硬件复审者与设计评审团队，解决接手陌生或多页 `.eprj3` 原理图时高频人工翻查（悬空引脚、跨页信号追踪、总线成员、上拉电平域冲突、拼写近似导致的伪连通断线）耗时易漏，以及直接把原理图交给大模型产生连接关系幻觉的痛点。
2. **嘉立创 EDA CLI API 与 `.eprj3` 实质接入方式**：
   - **离线确定性图谱层**：纯 Python 3.10+ 标准库零依赖直接解析嘉立创 EDA 专业版 `.eprj3` / `.esch2` 工程（86 引脚真机坐标校准 0 误差 + 墓碑行归并 + 跨页合并 + 原生总线展开），并与官方 CLI 导出的 Protel2 网表完成逐引脚 100% 电气等价交叉验证；
   - **实时客户端桥接层**：通过本机嘉立创 EDA 专业版 CLI（`lceda-pro.exe` 扩展 API）真实驱动运行中的编辑器自动切换图页（`openDocument`）、选中高亮图元（`selectPrimitives`）、绘制红圈指示标记（`generateIndicatorMarkers`）、区域特写缩放（`zoomToRegion`）并导出画布 PNG 截图（`getCurrentRenderedAreaImage`）。
3. **核心立项目标（G1–G6 可量化核验）**：
   - G1：单页/多页/总线 `.eprj3` 解析与官方 Protel2 网表 100% 电气等价；
   - G2：11 个确定性只读审图工具（每条结论附带坐标与图元 ID `EvidenceRef`）及 3 案种子缺陷 100% 精准零误报；
   - G3：薄 LLM 审图问答与越界拒答护栏（43 题黄金题库可答准确率 ≥ 95%、越界拒答准确率 ≥ 90%、证据引用率 ≥ 95%）；
   - G4：嘉立创 EDA 真机画布联动溯源（CLI 与 MCP 实测切页/红圈/缩放/截图）；
   - G5：多模型厂商同版本兼容评测台（实测验证 DeepSeek、Google Gemini、月之暗面 Kimi ≥ 3 家厂商全绿通过）；
   - G6：三形态交付（CLI + 零依赖 stdio MCP Server + 中文 Skill）+ ≥ 3 套真实可复现 `.eprj3` 案例 + 一键复现套件与演示视频。
4. **正常与异常场景验收样例**：
   - **正常场景**：`case01` 单页精准报出唯一悬空脚 `U2.7 (DISCH)`；`case02` 三页工程追踪 5 个跨页网络并检出 `UART_TX (U2.6, MCU)` ↔ `UART_TXD (J2.3, Sensor)` 拼写失配单端网络，联动编辑器自动切至 `MCU` 页红圈高亮；`case03` 展开原生总线 `DATA[0:3]` 并检出 4 项缺陷（含 5V/3V3 上拉电源域冲突）且分压电阻 `R4` 零误报。
   - **异常/越界场景**：查询工程中不存在的位号（`U99` / `U5`）或网络（`SPI_MOSI` / `CAN_H` / `ADDR[0:7]`），或询问原理图不含的器件数据手册参数（`AMS1117-3.3` 最大输出电流、`AT24C02` 页写入周期等）时，严格触发拒答（`refused: true`），拒绝编造连接或记忆数值。

---

## 1. 基本信息

| 字段 | 内容 |
| --- | --- |
| 项目名称 | **NetSight 图鉴（Netsight-EDA）** — 面向嘉立创EDA专业版的可溯源原理图审图与问答智能体 |
| 参赛赛道 | **AI Agent 赛道**（已同版本真机实测全绿通过 **3 家厂商**：DeepSeek、Google Gemini、月之暗面 Kimi） |
| 统一参赛话题 | **`#嘉立创EDA AI生态热身赛`** |
| GitHub 公开仓库 | `https://github.com/wuzt202020-ux/netsight-eda` |
| 开源协议 | MIT License |
| 核心评测基线提交 | `2be3011`（评分规范 `v1.1.1` 提交 `79bf566`；仓库保留从立项起连续 14+ 规范开发提交，全量通过隐私安全门禁） |
| 演示视频链接 | `<待填入演示视频链接>` |
| 技术栈 | 纯 Python 3.10+ 标准库（**零第三方依赖**）；嘉立创EDA 专业版客户端 V4.1.60+（实测基线 V4.1.148） |

---

## 2. 一句话简介与核心方案

**一句话**：NetSight 图鉴让大模型审原理图「有据可查、所答即所见」——以与官方 Protel2 网表 **100% 电气等价** 的零依赖确定性语义图谱为内核，叠加薄 LLM 工具编排、越界拒答护栏、嘉立创EDA 画布高亮/红圈/聚焦/截图实时溯源、多厂商兼容评测矩阵以及 MCP/Skill 标准生态接入。

**核心痛点**：工程师接手陌生或复用 `.eprj3` 原理图时，高频审图问题（悬空引脚、上拉电平域冲突、跨页信号追溯、原生总线成员、拼写近似导致未连通的单端网络）仍靠人工逐页翻查；把原始 `.eprj3` 直接喂给大模型会产生严重的连接关系幻觉，而传统 DRC 无法回答设计意图问题。

**解决方案**：`确定性图谱内核 + 薄大模型层 + 编辑器实时溯源 + 标准化生态接口`
1. **离线确定性图谱**：零依赖解析 `.eprj3`/`.esch2` 多文档记录、墓碑行归并、86 引脚真机零误差坐标变换、跨页网络合并与原生总线展开；
2. **11 个只读审图工具**：`project_summary / find_net / pin_net / trace_pin / net_fanout / path_between / list_floating / cross_page_nets / power_tree / bom_attr / rule_checks`，每条结果附带可点击定位的 `EvidenceRef{图页, 位号, 引脚, 网络, 图元ID, 坐标}`；
3. **薄 LLM 编排 + 越界零编造护栏**：严禁盲猜电路；工具查无此物或用户询问原理图不含的数据手册规格参数时明确拒答；
4. **嘉立创EDA 实时画布联动**：自动切页 → 选中图元 → 红圈指示标记 → `zoomToRegion` 聚焦 → 导出 PNG 截图；
5. **三形态开放生态**：CLI + 零依赖 stdio MCP Server（`python -m netsight.mcp.server`）+ 中文审图 Skill（`skills/netsight-eda-schematic-review/SKILL.md`）。

---

## 3. 三大核心壁垒（全部真机实测并可一键复跑）

| 壁垒 | 真机实测证据 | 一键复跑命令 |
| --- | --- | --- |
| **① 真机校准 + 官方网表 100% 电气等价** | 嘉立创EDA V4.1.148 实测 **86 引脚零误差**（`max_error=0.0`，8 组旋转×镜像）；**CAL-07** 三套真实工程 **42 器件 / 32 网络 / 124/124 引脚条目**与官方 Protel2 网表 **100% 等价、0 差异**（[docs/netlist_cross_check.md](netlist_cross_check.md)） | `python cases/run_all_cases.py`；`python scripts/netlist_cross_check.py --cases cases` |
| **② 零依赖内核 + 实时画布联动 + 三形态生态** | 纯 Python 标准库零依赖；3 案种子缺陷精准命中（1/2/4 项，**0 误报**）；CLI `locate` 与 MCP `netsight_locate` 均在 V4.1.148 真机通过自动切页/选中/红圈/聚焦/截图；29 项自动化测试约 1.4 秒全绿 | `python -m netsight inspect <project> --rules`；`python -m netsight locate ...`；`python -m netsight.mcp.server` |
| **③ 43 题客观评测台 + 3 厂商 129/129 全通过** | 43 题黄金题库（34 可答 + 9 越界拒答，74 条标准工具调用）× 三维确定性打分（`v1.1.1`）；**DeepSeek (`0.9833`)、Google Gemini `gemini-4-hydrogen` (`0.9907`)、月之暗面 Kimi `kimi-k3.2-flash` (`0.9851`) 三厂商同版本 129/129 全绿通过（`verified_vendor_count = 3`）** | `python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question docs/benchmarks/live-3vendors-2be3011/providers/gemini/per_question.jsonl --cases cases` |

---

## 4. 三套异构可复现测试案例

| 案例 | 工程形态 | 规模 | 埋设难点与缺陷 | 确定性核验结果 |
| --- | --- | --- | --- | --- |
| `case01_basic_power_led` | 单页 `P1` 电源 + LED + NE555 基础板 | 11 器件 / 8 网络 / 29 引脚 | 悬空脚 `U2.7 (DISCH)`；4 脚 AMS1117 散热脚同接 3V3；红/绿 LED 极性反转 | `rule_checks` 恰好 1 项 `FLOATING_PIN`；官方网表 29/29 引脚 100% 等价 |
| `case02_multipage_mcu_sensor` | 三页 `Power/MCU/Sensor` MCU + EEPROM | 14 器件 / 10 网络 / 44 引脚 | 5 个跨页网络；`UART_TX (U2.6, MCU)` ↔ `UART_TXD (J2.3, Sensor)` 拼写失配单端网络 | `rule_checks` 恰好 2 项 `SINGLE_PIN_NET` 互指；官方网表 44/44 引脚 100% 等价 |
| `case03_hierarchy_bus_audit` | 单页 `Main` 5V/3V3 混合电源域 + 比较器 + 总线 `DATA[0:3]` | 17 器件 / 14 网络 + 总线 / 51 引脚 | `U2(5V)` 上拉接 `3V3`×2；`U3.6` 悬空；`FAULT2` 单端；分压电阻 `R4` 不误报 | `rule_checks` 恰好 4 项 0 误报；官方网表 51/51 引脚 100% 等价 |

---

## 5. 真实多厂商大模型评测实证（兼容性加分厂商数 = 3）

基于精确同一代码提交 `2be3011`、同一题库 `golden_qa_v1.json`（SHA-256: `cf0461f4...`）、Prompt 模板 `v1.1.0` 与统一确定性评分规范 `v1.1.1` 的真实运行记录（完整脱敏日志归档于 `docs/benchmarks/live-3vendors-2be3011/`）：

| 厂商 | 模型名 | 实际响应版本 | case01 通过率 | case02 通过率 | case03 通过率 | 拒答准确率 | 证据引用率 | 工具合规 | 综合得分 | 平均耗时(ms) | 日志路径 | 验证通过 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek | `deepseek-chat` | `deepseek-flash` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 0.9186 | **0.9833** | 4123 | `docs/benchmarks/live-3vendors-2be3011/providers/deepseek/per_question.jsonl` | ✅ |
| Google Gemini | `gemini-4-hydrogen` | `gemini-4-hydrogen` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | **0.9702** | **0.9907** | 7195 | `docs/benchmarks/live-3vendors-2be3011/providers/gemini/per_question.jsonl` | ✅ |
| 月之暗面 Kimi | `kimi-k3.2-flash` | `kimi-k3.2-flash` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 0.9240 | **0.9851** | 22552 | `docs/benchmarks/live-3vendors-2be3011/providers/moonshot/per_question.jsonl` | ✅ |

- **跨生态真机实测亮点**：
  - 三家厂商累计 **129/129 全通过（100%）**、**407/407 合法工具调用（0 非法工具、0 参数错误）**、**27/27 越界拒答零编造**、**100% 证据引用零伪造**；
  - 统一适配层零第三方依赖兼容三种不同协议生态：DeepSeek 标准 Chat（平均延迟最快 4123 ms）、Google Gemini 4 Hydrogen 多轮 `extra_content.google.thought_signature` 透传（工具合规 0.9702、综合得分 0.9907 居首）、月之暗面 Kimi k3.2 思考模型 `temperature=1` + `reasoning_content` 透传（且在 14 次云端 429 限流下经 `Retry-After` 退避全部自动恢复、0 失败）；
  - **严格反幻觉对照验证**：在同版本对照测试旧型号 `gemini-3.5-flash` 时，该模型在 `C3-Q15` 规格书拒答题中虽先声明查不到、却在括号内夹带了一句记忆数值 `Max 5ms`，评分器 `v1.1.1` 依然零容忍判定 `refusal_score = 0.0`，验证评测体系严谨无放水。
- **更多厂商扩展**：仓库内置 `providers.3vendors.example.json` 与 `providers.multi_vendor.example.json`（覆盖 DeepSeek、Google Gemini、月之暗面 Kimi、阿里云通义千问 DashScope、智谱 BigModel、硅基流动 SiliconFlow、本地 Ollama 共 7 家），仅保存环境变量名（零明文密钥），填入任意 Key 后一条命令即可复跑。

---

## 6. 评委 30 秒一键复现

```powershell
git clone https://github.com/wuzt202020-ux/netsight-eda.git
cd netsight-eda
$env:PYTHONPATH = "src"

# 1. 一键复现全部 3 套工程（解析核对 + 官方网表 124/124 等价 + 规则 1/2/4 命中 + 示范工具 + 43 题 --mock）
python cases/run_all_cases.py

# 2. 运行全部 29 项自动化单元测试
python -m unittest discover -s tests -v

# 3. 零 token 消耗离线复验已归档的三厂商（DeepSeek / Google Gemini / 月之暗面 Kimi）129 题评分
python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question docs/benchmarks/live-3vendors-2be3011/providers/deepseek/per_question.jsonl --cases cases
python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question docs/benchmarks/live-3vendors-2be3011/providers/gemini/per_question.jsonl --cases cases
python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question docs/benchmarks/live-3vendors-2be3011/providers/moonshot/per_question.jsonl --cases cases
```

---

## 7. 已知限制与适用边界

1. 当前聚焦 `.eprj3` / `.esch2` 原理图电气拓扑与设计规则审图，暂不覆盖 PCB 物理布线/DRC 检查；
2. 确定性图谱不含芯片官方数据手册电气极限与 SPICE 仿真波形，对应问题严格拒答并引导查阅原厂数据手册；
3. 画布高亮/红圈/聚焦/截图联动需本机已运行嘉立创 EDA 专业版 V4.1.60+ 客户端（离线审图与评测不依赖客户端）；
4. 多厂商批量跑批在低配/免费 API 档位可能触发 429 限流，已内置 `Retry-After` 退避自动恢复。
