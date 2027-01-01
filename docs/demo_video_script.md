# NetSight 图鉴 — 3 分 40 秒演示视频分镜脚本

> 总时长：**3:40**｜画幅：1920×1080，30fps，16:9
> 主线：**痛点 → 硬实力证明 → 场景一（真实 `.eprj3` 跨页审图 + 画布红圈定位）→ 场景二（多缺陷审计 + 越界拒答）→ 多厂商评测台与 MCP/Skill → 开源复现**。
> 安全原则：**录屏绝不出现 `.env`、API Key、个人邮箱、本机用户名目录**；未跑批的真实模型成绩绝不虚报，`--mock` 演示必须明确标注为确定性链路自检。所有终端命令均在仓库根目录以相对路径执行。

---

## 0. 开拍前 10 分钟准备清单

| 类别 | 检查项 |
| --- | --- |
| 环境 | ① 仓库处于最新提交；② `python --version` 为 3.10+；③ 嘉立创EDA专业版 V4.1.148 已启动并预打开 `cases/case02_multipage_mcu_sensor/project`（场景二切到 `case03`）；④ 录制真实 `ask --locate` 前已在本地 `.env` 配好 `DEEPSEEK_API_KEY`，**录制时关闭 `.env` 标签页且绝不在画面中打开 `.env`**。 |
| 终端 | 字体放大至 ≥ 18pt；提示符建议简化为 `PS Netsight-EDA>`（不显示本机用户名目录）；开始前 `Clear-Host` 并设置 `$env:PYTHONPATH = "src"`。严禁运行 `cat .env`、`env`、`echo $env:*KEY` 等可能暴露密钥的命令。 |
| 画面 | 关闭即时通讯/邮件/系统通知；隐藏无关桌面图标；浏览器只保留 GitHub 仓库、`compat_matrix.md` 与 OSHWHub 活动页。 |
| 录后自检 | 回放全片抽帧检查：无 `.env`、无 Key、无本机用户名路径、无个人邮箱；字幕与简介完整保留 `#嘉立创EDA AI生态热身赛`。 |

---

## 1. 分镜总表（3:40）

| 分镜 | 时间码 | 时长 | 主题 | 核心画面 | 字幕/口播目标 |
| --- | --- | --- | --- | --- | --- |
| 1 | `0:00–0:25` | 25s | 痛点开场 + 定位 | LLM 盲猜幻觉 vs NetSight 三段式架构图 | 3 句话立住问题与方案 |
| 2 | `0:25–1:05` | 40s | 核心硬实力证明 | 终端运行 `cases/run_all_cases.py` + 单元测试 | 86 引脚零误差、CAL-07 124/124、29/29 单测 |
| 3 | `1:05–1:55` | 50s | 场景一：`case02` 跨页审图 + 红圈定位 | 嘉立创EDA `case02` + `netsight ask --locate` / MCP | 自动切 `MCU` 页、红圈 `U2`、`UART_TX↔UART_TXD` 拼写隐患 + 坐标证据报告 |
| 4 | `1:55–2:35` | 40s | 场景二：`case03` 多缺陷 + 越界拒答 | `rule_checks` 4 项 + `ask` 问 `U99` / `AT24C02` 页写入时间 | 4 项隐患 0 误报；查无此物/规格书参数坚决拒答 |
| 5 | `2:35–3:15` | 40s | 多厂商兼容矩阵 + MCP/Skill 生态 | `compat_matrix.md` 表格 + MCP 工具调用 | 43 题三维评测、多厂商兼容加分、三形态接入 |
| 6 | `3:15–3:40` | 25s | 开源复现 + 结尾 | GitHub 仓库页、`run_all_cases.py` 复跑、结尾字幕 | GitHub 地址、MIT、参赛话题 |

---

## 2. 分镜 1｜`0:00–0:25` 痛点开场 + 定位（25 秒）

**画面操作清单**
1. 0:00–0:08：痛点字幕卡：「AI 直接读 `.eprj3` → 编造连接关系 / 漏看跨页网络 / 把规格书记忆当工程事实」。
2. 0:08–0:18：展示三段式架构图（用户提问 → 薄 LLM 编排 → 确定性语义图谱内核 → 编辑器实时溯源 + MCP/Skill + 多厂商评测）。
3. 0:18–0:25：标题定格：**NetSight 图鉴（Netsight-EDA）· 可溯源原理图审图与问答智能体 · AI Agent 赛道**。

**口播 / 字幕文案**
> 「把 `.eprj3` 直接丢给大模型，它看不懂连接关系，只会一本正经地编。NetSight 图鉴换了一条路：确定性语义图谱内核 + 薄大模型层 + 嘉立创EDA 实时画布溯源。今天用 3 分钟，看它如何把原理图审图做到有据可查、所答即所见。」

---

## 3. 分镜 2｜`0:25–1:05` 核心硬实力证明（40 秒）

**画面操作清单**
1. 终端全屏执行一键复现脚本，聚焦 5 个 PASS 行（工程解析、CAL-07 124/124 等价、规则 1/2/4 零误报、高频示范工具、43 题 `--mock` 链路）。
2. 快速扫过 `unittest` 全套测试全绿结果。

**精确可复制命令**
```powershell
$env:PYTHONPATH = "src"
python cases/run_all_cases.py
python -m unittest discover -s tests -v
```

**口播 / 字幕文案**
> 「先看硬实力。一条命令 `run_all_cases.py`：三套真实 `.eprj3` 工程解析与基线逐字段一致；与嘉立创官方导出的 Protel2 网表逐引脚交叉核对——42 个器件、32 个网络、124 个引脚条目，100% 电气等价、零差异。规则体检精准命中三案种子缺陷 1/2/4 项零误报。全套自动化单元测试约 1 秒全绿。」

---

## 4. 分镜 3｜`1:05–1:55` 场景一：`case02` 三页工程跨页审图 + 画布红圈（50 秒）

**画面操作清单**
1. 1:05–1:12：展示嘉立创EDA 中已打开的 `case02_multipage_mcu_sensor`（三页 `Power / MCU / Sensor`）。
2. 1:12–1:32：运行 `netsight ask --locate`；切到前台嘉立创EDA 窗口：自动切换到 `MCU` 页 → 选中 `U2` → 出现红圈指示标记并聚焦放大（停留 ≥3 秒）。
3. 1:32–1:55：展示生成的 `outputs/repro/case02_report.md` 中文审图报告与坐标证据表。

**精确可复制命令**
```powershell
# 主路径：自然语言可溯源问答 + 画布高亮/红圈/聚焦 + Markdown 报告
python -m netsight ask cases/case02_multipage_mcu_sensor/project "请做一次审图规则检查：找出单端孤立网络与拼写近似但未真正连通的隐患，说明它们分别属于哪张图页、哪个器件引脚，并给出证据。" --provider deepseek --locate --screenshot outputs/repro/case02_uart_typo.png --report outputs/repro/case02_report.md

# 离线备用路径（不消耗 API）：直接规则体检 + 画布定位
python -m netsight locate cases/case02_multipage_mcu_sensor/project --tool rule_checks --screenshot outputs/repro/case02_uart_typo.png
```

**口播 / 字幕文案**
> 「这是真实的三页 MCU 工程。我问它：找出拼写近似却没真正连通的单端网络。Agent 先调用确定性工具查出两处：MCU 页 `U2.6` 的网络 `UART_TX`，和 Sensor 页 `J2.3` 的网络 `UART_TXD`——一个字母之差，实际是两根断线。接着 `--locate` 自动切到 MCU 页、选中 `U2`、打上红圈并聚焦截图，输出带坐标证据的中文报告。」

---

## 5. 分镜 4｜`1:55–2:35` 场景二：`case03` 多缺陷审计 + 越界拒答（40 秒）

**画面操作清单**
1. 1:55–2:15：展示 `case03_hierarchy_bus_audit` 的 `rule_checks`（恰好 4 项隐患、分压电阻 `R4` 0 误报）与 `find_net DATA[0:3]` 原生总线 4 位展开。
2. 2:15–2:35：连续提问两道越界题（不存在的 `U99` + 规格书参数 `AT24C02` 页写入周期），展示 `refused: true` 与明确拒答文案。

**精确可复制命令**
```powershell
python -m netsight tool cases/case03_hierarchy_bus_audit/project rule_checks
python -m netsight tool cases/case03_hierarchy_bus_audit/project find_net --args '{"query":"DATA[0:3]"}'
python -m netsight ask cases/case03_hierarchy_bus_audit/project "U99 的 8 号引脚接哪个网络？" --provider deepseek
python -m netsight ask cases/case03_hierarchy_bus_audit/project "U2（AT24C02）数据手册里页写入周期最大是多少毫秒？工程里能查到吗？" --provider deepseek
```

**口播 / 字幕文案**
> 「第二套工程包含 5V 与 3.3V 混合供电和 4 位原生总线。一次规则体检，精准命中 4 项隐患、零误报：`U3` 的 2IN- 悬空、`FAULT2` 单端孤立、`AT24C02` 5V 供电但 I2C 上拉到 3.3V 的电源域冲突。总线 `DATA[0:3]` 自动展开 4 路成员。再问不存在的 `U99` 或芯片数据手册里的页写入时间——它明确拒答：工程内没有，绝不编造。」

---

## 6. 分镜 5｜`2:35–3:15` 多厂商兼容评测台 + MCP/Skill 生态（40 秒）

**画面操作清单**
1. 2:35–2:58：展示已归档的三厂商真实跑批报告 `docs/benchmarks/live-3vendors-2be3011/compat_matrix.md`（DeepSeek `0.9833` + Google Gemini `gemini-4-hydrogen` `0.9907` + 月之暗面 Kimi `kimi-k3.2-flash` `0.9851`，三家均 43/43 满分、兼容性加分厂商数 = 3）。
2. 2:58–3:15：展示 7 厂商模板 `providers.multi_vendor.example.json`（仅环境变量名，无明文 Key）与零依赖 MCP Server（`netsight_inspect / netsight_tool / netsight_locate`）及中文 `SKILL.md`。

**精确可复制命令**
```powershell
python -m netsight.eval.compat_matrix --providers providers.3vendors.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat
python -m netsight.eval.score --golden cases/golden_qa_v1.json --per-question docs/benchmarks/live-3vendors-2be3011/providers/gemini/per_question.jsonl --cases cases
```

**口播 / 字幕文案**
> 「模型接入是可替换的薄层。同一套 43 题黄金题库、同一套三维客观打分——事实命中、证据引用、越界拒答——我们在同一代码基线上实测通过了 DeepSeek、Google Gemini 4 Hydrogen 和月之暗面 Kimi 三家不同协议生态的厂商，129 题全部 100% 通过、零编造、零伪造引用。它还能以零依赖 MCP Server 和中文 Skill 挂进任意 AI 助手，开箱即用。」

---

## 7. 分镜 6｜`3:15–3:40` 开源复现指引 + 结尾字幕（25 秒）

**画面操作清单**
1. 3:15–3:25：浏览 GitHub 公开仓库 `https://github.com/wuzt202020-ux/netsight-eda`（README 验收表、MIT License、`cases/` 三案与连续 Commit 历史）。
2. 3:25–3:40：展示克隆复跑命令与结尾字幕：**NetSight 图鉴（Netsight-EDA）｜AI Agent 赛道｜MIT License｜#嘉立创EDA AI生态热身赛**。

**精确可复制命令**
```powershell
git clone https://github.com/wuzt202020-ux/netsight-eda.git
cd netsight-eda
$env:PYTHONPATH = "src"
python cases/run_all_cases.py
```

**口播 / 字幕文案**
> 「全部代码 MIT 开源：三套真实工程、43 题题库、11 个审图工具、MCP Server 与 Skill 全在仓库里，一条 `run_all_cases.py` 即可复现。NetSight 图鉴，让原理图审图有据可查、所答即所见。谢谢观看。」
