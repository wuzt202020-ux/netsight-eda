# NetSight 图鉴 — 3 套异构测试工程蓝图（草案 v0.1）

> 产出：MSG-0002 Step 2（deepseek-worker / WorkBuddy，2027-01-01）
> 配套黄金题库：`golden_qa_draft.json`（43 题，含 9 道越界拒答）
> 说明：本蓝图按「**可用嘉立创 EDA 桥接 API（`sch_PrimitiveComponent.create` / `getAllPinsByPrimitiveId` / `sch_PrimitiveWire.create` / `save`）100% 复现构建**」设计；器件均选取立创系统库常见基础件，构建时用 `lib_Device.search` 实查 uuid，**严禁手写引脚坐标**。

## 0. 总览与设计原则

| 案例 | 主题 | 图页 | 器件数（不含总线/网络标签） | 主要异构点 | 刻意植入的可测特征/缺陷 |
| --- | --- | --- | --- | --- | --- |
| `case01_basic_power_led` | 单页经典供电 + LED 驱动 + NE555 基础板 | 1 页 | 11 | 单页纯连线 + 电源符号 + 一颗带悬空脚的 8 脚 IC | ① `U2.7 (DISCH)` **悬空且未加 NC**（唯一悬空脚）；② 明确 `3V3→R1→D1→GND` 限流支路；③ `VIN→U1→3V3→…` 清晰电源树 |
| `case02_multipage_mcu_sensor` | 3 页 MCU + I2C EEPROM 传感板 | 3 页（Power / MCU / Sensor） | 14 | 多页 + 跨页网络标签 + 电源符号跨页 + 复位/去耦 | ① `I2C_SDA/I2C_SCL/3V3/GND/UART_RX` 跨 2~3 页；② 上拉归属溯源（R3/R4→3V3）；③ **拼写差异**：MCU 页 `UART_TX` vs Sensor 页 `UART_TXD` → 两个单端网络 |
| `case03_hierarchy_bus_audit` | 单页多缺陷审计进阶板（混合电源域 + 总线） | 1 页 | 17 | 单页 + 4 位 `BUS DATA[0:3]` + 5V/3V3 混合域 + 比较器 | ① 电源域交叉：`U2(AT24C02)` VCC=5V 而上拉 R2/R3 接 3V3；② 悬空输入 `U3.6 (IN2-)`；③ 单端网络 `FAULT2`（仅 U3.7）；④ 总线 `DATA[0:3]` 4 路经 J2↔J3 |

**构建前置约束（三案通用）**

1. 工程骨架用 API 创建（`dmt_Project.createProject` / `dmt_Board.createBoard` / `dmt_Schematic.createSchematic` 等，按 `references/cli-for-ai.md` §8 流程），不手写 `.eprj3` 索引。
2. 每次 `place` 后立刻 `getAllPinsByPrimitiveId()` 回读真实引脚坐标，导线端点必须是其**原始浮点值**（含 `698.5` 这类半格值，绝不四舍五入）。
3. 连线使用 `SCH_PrimitiveWire.create()` 正交线段；相邻线段被编辑器合并成同一 WIRE 组属正常。
4. 每次保存后等 8~10 秒再跑 `sch_Drc.check(true,false,true)` 与导出网表；DRC 违规是**刻意设计**导致的预期基线（记录到 `cases/<case>/expected/`），不要为了"Drc通过"而删掉缺陷。
5. 引脚号冻结：本蓝图按标准器件引脚定义编写；落到系统库实际符号后若个别引脚号/散热焊盘不同（重点 `AMS1117-3.3` 是否有第 4 脚、LED 的 A/K 脚号），以 CAL-09 的实查结果回写冻结 `golden_qa_draft.json` 对应 `expected_facts`。
6. 网络名一律大写 ASCII（`3V3`/`GND`/`I2C_SDA`…），避免全半角/下划线变体干扰判分。

---

## 1. `case01_basic_power_led`

- **标题**：单页 5V→3.3V LDO + 双 LED 指示 + NE555 最小系统
- **图纸**：原理图 `Schematic1`，1 张图页 `P1`（`TMSheet.title="P1"`）
- **规模**：11 颗器件（J1, C1, U1, C2, R1, D1, U2, C3, C4, R2, D2）

### 1.1 BOM 与接线表

| 位号 | 型号/值 | 封装建议 | 系统库检索关键词（构建时实查） | 引脚 → 网络 |
| --- | --- | --- | --- | --- |
| `J1` | 1×2 排针 2.54mm | HDR-TH_1x2 | `2.54 1x2` / `Header-Male-2.54_1x2` | 1→`VIN`；2→`GND` |
| `C1` | 10uF | 0805 | `10uF 0805` | 1→`VIN`；2→`GND` |
| `U1` | AMS1117-3.3 | SOT-223 | `AMS1117-3.3` | `VIN`→`VIN`；`VOUT`→`3V3`；`GND`→`GND`（若符号含第 4 脚/散热焊盘，接 `3V3`） |
| `C2` | 10uF | 0805 | `10uF 0805` | 1→`3V3`；2→`GND` |
| `R1` | 1kΩ | 0603 | `0603WAF1001T5E`（官方手册示例，C21190） | 1→`3V3`；2→`LED1_A` |
| `D1` | 红色 LED（0603） | LED0603 | `LED 0603 red` / `KT-0603R` | A（阳极）→`LED1_A`；K（阴极）→`GND` |
| `U2` | NE555D | SOIC-8 | `NE555D` / `NE555` | 1→`GND`；2→`TMR`；3→`U2_OUT`；4→`3V3`；5→`CTRL`；6→`TMR`；7→**悬空**；8→`3V3` |
| `C3` | 10nF | 0603 | `10nF 0603` | 1→`CTRL`；2→`GND` |
| `C4` | 10nF | 0603 | `10nF 0603` | 1→`TMR`；2→`GND` |
| `R2` | 1kΩ | 0603 | `0603WAF1001T5E` | 1→`U2_OUT`；2→`LED2_A` |
| `D2` | 绿色 LED（0603） | LED0603 | `LED 0603 green` | A→`LED2_A`；K→`GND` |

### 1.2 网络表（8 个网络 + 1 个悬空引脚）

| 网络 | 连接点 |
| --- | --- |
| `VIN` | `J1.1`, `C1.1`, `U1.VIN` |
| `GND` | `J1.2`, `C1.2`, `U1.GND`, `C2.2`, `D1.K`, `U2.1`, `C3.2`, `C4.2`, `D2.K` |
| `3V3` | `U1.VOUT`, `C2.1`, `R1.1`, `U2.8`, `U2.4` |
| `LED1_A` | `R1.2`, `D1.A` |
| `U2_OUT` | `U2.3`, `R2.1` |
| `LED2_A` | `R2.2`, `D2.A` |
| `CTRL` | `U2.5`, `C3.1` |
| `TMR` | `U2.2`, `U2.6`, `C4.1` |
| **悬空（无网络）** | **`U2.7`（DISCH）—— 不连线、不加 NC 标记** |

### 1.3 设计语义说明（供出题与校验）

- 电源路径：`J1.1(VIN) → U1(AMS1117-3.3) → 3V3`；`3V3` 下游为 `C2`、`R1`（LED1 支路）、`U2.8(VCC)`、`U2.4(RESET)`。
- LED 支路 1：`3V3 → R1(1k) → LED1_A → D1(A→K) → GND`。
- LED 支路 2：`U2.3(OUT) → U2_OUT → R2(1k) → LED2_A → D2(A→K) → GND`。
- NE555 其余引脚均有意接好：`2(TRIG)` 与 `6(THRES)` 短接成 `TMR` 并接 `C4(10nF)` 到地；`5(CTRL)` 经 `C3(10nF)` 到地；`4(RESET)` 接 `3V3`。**只有 7(DISCH) 悬空**——`list_floating` 必须且只能报它。
- 由于存在 1 个未加 NC 的悬空脚，严格 DRC 预期出现 `CHECKFLOATPIN` 类告警/错误 —— 属于刻意设计的预期基线（CAL-10 记录）。

### 1.4 构建步骤（API 参考）

1. 创建工程骨架与 `Schematic1/P1`（或复用模板结构），打开图页。
2. `lib_Device.search` 逐个查器件（记录 uuid 与库 uuid），按干净布局摆放（建议 J1/C1/U1/C2 放左侧电源区，R1/D1、U2/C3/C4、R2/D2 放中/右侧；坐标保持 10 的倍数，避开重叠）。
3. 放电源符号：`createNetFlag('Power','3V3',…)`、`createNetFlag('Ground','GND',…)`，以及输入端 `VIN` 可用排针脚直接走线 + 在 `J1.1` 导线上加网络标签 `VIN`（网络标签用 API 或 Source API 创建；落盘形态由 CAL-05 验证）。
4. 逐网络按 §1.2 用 `SCH_PrimitiveWire.create` 连线（同网络多个引脚用 T 型/菊花链正交连线），**导线端点一律取回读引脚坐标**。
5. 保存、等 8~10s，导出网表与 DRC 详细结果归档，截图存 `cases/case01_basic_power_led/expected/`。

### 1.5 验收标准

- 对象计数：11 颗器件（另有 2~4 个网络标签/电源符号，non-BOM 不计入器件）；网络总数 = 8；悬空引脚集合 = `{U2.7}`。
- 官方导出网表与自己解析的 graph 一致（除默认网名差异外）。
- `list_floating` 返回恰好 `U2.7`；`power_tree` 能给出 `VIN→U1→3V3→{C2,R1,U2.8,U2.4}`。

---

## 2. `case02_multipage_mcu_sensor`

- **标题**：3 页 MCU + I2C EEPROM 传感板（跨页网络标签 + 拼写隐患）
- **图纸**：原理图 `Schematic1`，3 张图页：`Power`（zIndex 1）、`MCU`（zIndex 2）、`Sensor`（zIndex 3）
- **规模**：14 颗器件（J1, C1, U1, C2, R1, D1 | U2, C3, R2, C4 | U3, R3, R4, J2）

### 2.1 BOM 与接线表

**Page 1 · `Power`**

| 位号 | 型号/值 | 封装建议 | 检索关键词 | 引脚 → 网络 |
| --- | --- | --- | --- | --- |
| `J1` | 1×2 排针 | HDR-TH_1x2 | `2.54 1x2` | 1→`5V`；2→`GND` |
| `C1` | 10uF | 0805 | `10uF 0805` | 1→`5V`；2→`GND` |
| `U1` | AMS1117-3.3 | SOT-223 | `AMS1117-3.3` | VIN→`5V`；VOUT→`3V3`；GND→`GND`（含第4脚同上处理） |
| `C2` | 10uF | 0805 | `10uF 0805` | 1→`3V3`；2→`GND` |
| `R1` | 1kΩ | 0603 | `0603WAF1001T5E` | 1→`3V3`；2→`PWR_LED` |
| `D1` | 红色 LED | LED0603 | `LED 0603 red` | A→`PWR_LED`；K→`GND` |

**Page 2 · `MCU`**

| 位号 | 型号/值 | 封装建议 | 检索关键词 | 引脚 → 网络 |
| --- | --- | --- | --- | --- |
| `U2` | ATtiny85-20SU | SOIC-8 | `ATtiny85` / `ATtiny85-20SU` | 1(PB5/RESET)→`NRST`；2(PB3)→`UART_RX`；3(PB4)→`GND`；4→`GND`；5(PB0)→`I2C_SDA`；6(PB1)→`UART_TX`；7(PB2)→`I2C_SCL`；8(VCC)→`3V3` |
| `C3` | 100nF | 0603 | `100nF 0603` / `CC0603KRX7R9BB104` | 1→`3V3`；2→`GND`（MCU 去耦） |
| `R2` | 10kΩ | 0603 | `0603WAF1002T5E`（官方手册示例，C25804） | 1→`3V3`；2→`NRST`（复位上拉） |
| `C4` | 100nF | 0603 | `100nF 0603` | 1→`NRST`；2→`GND`（复位电容） |

本页网络标签（挂在引脚短导线末端，网络名以标签 `Name` 为准）：`I2C_SDA`(U2.5)、`UART_TX`(U2.6)、`I2C_SCL`(U2.7)、`UART_RX`(U2.2)；`NRST` 为本页局部网络（U2.1–R2.2–C4.1 直接连线，可选加标签）；`3V3`、`GND` 用电源符号。

**Page 3 · `Sensor`**

| 位号 | 型号/值 | 封装建议 | 检索关键词 | 引脚 → 网络 |
| --- | --- | --- | --- | --- |
| `U3` | AT24C02 | SOIC-8 | `AT24C02` / `AT24C02N` | 1(A0)→`GND`；2(A1)→`GND`；3(A2)→`GND`；4→`GND`；5(SDA)→`I2C_SDA`；6(SCL)→`I2C_SCL`；7(WP)→`GND`；8(VCC)→`3V3` |
| `R3` | 4.7kΩ | 0603 | `4.7k 0603` | 1→`3V3`；2→`I2C_SDA`（SDA 上拉） |
| `R4` | 4.7kΩ | 0603 | `4.7k 0603` | 1→`3V3`；2→`I2C_SCL`（SCL 上拉） |
| `J2` | 1×4 排针 | HDR-TH_1x4 | `2.54 1x4` | 1→`3V3`；2→`GND`；3→**`UART_TXD`（拼写差异，刻意）**；4→`UART_RX` |

本页网络标签：`I2C_SDA`(连 U3.5 / R3.2 走线)、`I2C_SCL`(U3.6 / R4.2)、`UART_TXD`(J2.3)、`UART_RX`(J2.4)；`3V3`、`GND` 用电源符号。

### 2.2 全局网络表（跨页合并后）

| 网络 | 所在页 | 连接点 |
| --- | --- | --- |
| `5V` | Power | `J1.1`, `C1.1`, `U1.VIN` |
| `GND` | Power / MCU / Sensor | Power: `J1.2`,`C1.2`,`U1.GND`,`C2.2`,`D1.K`；MCU: `U2.3`,`U2.4`,`C3.2`,`C4.2`；Sensor: `U3.1`,`U3.2`,`U3.3`,`U3.4`,`U3.7`,`J2.2` |
| `3V3` | Power / MCU / Sensor | Power: `U1.VOUT`,`C2.1`,`R1.1`；MCU: `U2.8`,`C3.1`,`R2.1`；Sensor: `U3.8`,`R3.1`,`R4.1`,`J2.1` |
| `PWR_LED` | Power | `R1.2`, `D1.A` |
| `NRST` | MCU | `U2.1`, `R2.2`, `C4.1` |
| `I2C_SDA` | **MCU + Sensor** | `U2.5`, `U3.5`, `R3.2` |
| `I2C_SCL` | **MCU + Sensor** | `U2.7`, `U3.6`, `R4.2` |
| `UART_RX` | **MCU + Sensor** | `U2.2`, `J2.4` |
| `UART_TX` | MCU | `U2.6` **（仅 1 个连接点 → 单端网络）** |
| `UART_TXD` | Sensor | `J2.3` **（仅 1 个连接点 → 单端网络）** |

### 2.3 刻意设计的可测特征

1. **跨页合并**：`3V3`、`GND` 跨全部 3 页；`I2C_SDA`、`I2C_SCL`、`UART_RX` 跨 MCU+Sensor 两页 —— 用 `cross_page_nets` 可精确回答"跨了哪几张图页"。
2. **上拉归属**：`I2C_SDA` 与 `I2C_SCL` 均被上拉到 `3V3`（R3 / R4，4.7k）；`R3` 一端 `3V3` 一端 `I2C_SDA`。
3. **拼写差异隐患（种子缺陷）**：MCU 页标签 `UART_TX`，Sensor 页排针 J2.3 标签误写成 `UART_TXD` → 产生两个单端网络；`rule_checks` 应报"单端网络 UART_TX / UART_TXD（疑似拼写不一致）"。这是审图问答的招牌题（C2-Q03/Q04）。
4. **无悬空引脚**：U2 八个脚全部接好（PB4 直接接地），其它器件引脚全接；`list_floating` 应为空集。

### 2.4 构建步骤要点

1. 创建同一原理图下 3 张图页（顺序 Power → MCU → Sensor）；每页独立坐标布局，元件不跨页重叠。
2. 在每页对应引脚处放置网络标签（**短导线 + 标签**，保证标签贴在线端）：Power 无需跨页标签（只放 5V/3V3/GND 电源符号）；MCU 放 `I2C_SDA/UART_TX/I2C_SCL/UART_RX`；Sensor 放 `I2C_SDA/I2C_SCL/UART_TXD/UART_RX`。
3. 电源符号 `3V3`/`GND` 在每页都放（或至少每页一个），依赖 `netFlagCrossLayerConnection=true` 全局合并。
4. 保存后检查编辑器/官方网表是否按 §2.2 合并（CAL-07）；若编辑器对 `UART_TX`/`UART_TXD` 的处理和预期不同（例如出现默认网名），以官方网表为准记录并回写 golden。
5. 归档：导出网表文本、DRC 详细结果、每页截图。

### 2.5 验收标准

- 器件 14 颗；图页 3 张；全局网络 10 个（含两个单端网络）；`cross_page_nets` 结果：`3V3`(3页)、`GND`(3页)、`I2C_SDA`(2页)、`I2C_SCL`(2页)、`UART_RX`(2页)；`list_floating` 返回空。

---

## 3. `case03_hierarchy_bus_audit`

- **标题**：单页多缺陷审计板（5V/3V3 混合电源域 + AT24C02 + LM393 比较器 + 4 位总线 `DATA[0:3]`）
- **图纸**：原理图 `Schematic1`，1 张图页 `Main`
- **规模**：17 颗器件（J1, C1, U1, C2, R1, D1, U2, R2, R3, U3, R4, R5, R6, R7, R8, J2, J3）+ 1 条总线 `DATA[0:3]`

### 3.1 BOM 与接线表

| 位号 | 型号/值 | 封装建议 | 检索关键词 | 引脚 → 网络 |
| --- | --- | --- | --- | --- |
| `J1` | 1×2 排针 | HDR-TH_1x2 | `2.54 1x2` | 1→`5V`；2→`GND` |
| `C1` | 10uF | 0805 | `10uF 0805` | 1→`5V`；2→`GND` |
| `U1` | AMS1117-3.3 | SOT-223 | `AMS1117-3.3` | VIN→`5V`；VOUT→`3V3`；GND→`GND`（含第4脚同上） |
| `C2` | 10uF | 0805 | `10uF 0805` | 1→`3V3`；2→`GND` |
| `R1` | 1kΩ | 0603 | `0603WAF1001T5E` | 1→`3V3`；2→`PWR_LED` |
| `D1` | 红色 LED | LED0603 | `LED 0603 red` | A→`PWR_LED`；K→`GND` |
| `U2` | AT24C02 | SOIC-8 | `AT24C02` / `AT24C02N` | 1(A0)→`GND`；2(A1)→`GND`；3(A2)→`GND`；4→`GND`；5(SDA)→`I2C_SDA`；6(SCL)→`I2C_SCL`；7(WP)→`GND`；**8(VCC)→`5V`（刻意：5V 域）** |
| `R2` | 4.7kΩ | 0603 | `4.7k 0603` | 1→`3V3`；2→`I2C_SDA`（**刻意：上拉到 3V3**） |
| `R3` | 4.7kΩ | 0603 | `4.7k 0603` | 1→`3V3`；2→`I2C_SCL`（**刻意：上拉到 3V3**） |
| `U3` | LM393 | SOIC-8 | `LM393` / `LM393DR` | 1(OUT1)→`FAULT1_N`；2(IN1-)→`VREF`；3(IN1+)→`DIV_MID`；4→`GND`；5(IN2+)→`VREF`；**6(IN2-)→悬空（刻意）**；7(OUT2)→`FAULT2`（**刻意：单端网络**）；8(VCC)→`3V3` |
| `R4` | 10kΩ | 0603 | `0603WAF1002T5E` | 1→`5V`；2→`DIV_MID` |
| `R5` | 10kΩ | 0603 | `0603WAF1002T5E` | 1→`DIV_MID`；2→`GND` |
| `R6` | 10kΩ | 0603 | `0603WAF1002T5E` | 1→`3V3`；2→`VREF` |
| `R7` | 10kΩ | 0603 | `0603WAF1002T5E` | 1→`VREF`；2→`GND` |
| `R8` | 10kΩ | 0603 | `0603WAF1002T5E` | 1→`3V3`；2→`FAULT1_N`（OUT1 开漏上拉） |
| `J2` | 1×4 排针 | HDR-TH_1x4 | `2.54 1x4` | 1→`DATA0`；2→`DATA1`；3→`DATA2`；4→`DATA3` |
| `J3` | 1×4 排针 | HDR-TH_1x4 | `2.54 1x4` | 1→`DATA0`；2→`DATA1`；3→`DATA2`；4→`DATA3` |

**总线**：`BUS` 记录（非 BOM 器件），`ATTR NET = "DATA[0:3]"`，J2 与 J3 的 4 条引脚短线经总线入口（`TSchBusEntry`，内嵌在 `TBus.busEntry`）汇入总线；短线带网络标签 `DATA0`~`DATA3`。

### 3.2 网络表

| 网络 | 连接点 |
| --- | --- |
| `5V` | `J1.1`, `C1.1`, `U1.VIN`, `U2.8`, `R4.1` |
| `GND` | `J1.2`, `C1.2`, `U1.GND`, `C2.2`, `D1.K`, `U2.1`, `U2.2`, `U2.3`, `U2.4`, `U2.7`, `U3.4`, `R5.2`, `R7.2` |
| `3V3` | `U1.VOUT`, `C2.1`, `R1.1`, `R2.1`, `R3.1`, `U3.8`, `R6.1`, `R8.1` |
| `PWR_LED` | `R1.2`, `D1.A` |
| `I2C_SDA` | `U2.5`, `R2.2` |
| `I2C_SCL` | `U2.6`, `R3.2` |
| `DIV_MID` | `R4.2`, `R5.1`, `U3.3` |
| `VREF` | `R6.2`, `R7.1`, `U3.2`, `U3.5` |
| `FAULT1_N` | `U3.1`, `R8.2` |
| `FAULT2` | `U3.7` **（仅 1 个连接点 → 单端网络）** |
| `DATA0` ~ `DATA3` | `DATA0`: `J2.1`,`J3.1`；`DATA1`: `J2.2`,`J3.2`；`DATA2`: `J2.3`,`J3.3`；`DATA3`: `J2.4`,`J3.4`（汇入总线 `DATA[0:3]`） |
| **悬空（无网络）** | **`U3.6`（IN2-）** |

### 3.3 刻意植入的 3 类隐患（种子缺陷）

| 编号 | 类别 | 位置与事实 | 为什么是真实工程隐患 |
| --- | --- | --- | --- |
| D1 | **电源域交叉 / 上拉电平不匹配** | `U2(AT24C02)` 的 `VCC` 接 `5V`，但 `I2C_SDA`/`I2C_SCL` 的上拉 `R2/R3` 接 `3V3` | AT24C02 在 VCC=5V 时 `V_IH = 0.7×VCC = 3.5V`，3.3V 上拉高电平裕量不足（且 5V 器件与 3V3 域混用有倒灌风险）；应统一电源域或加上拉至 5V/电平转换 |
| D2 | **悬空输入引脚** | `U3.6 (IN2-)` 未连接、无 NC 标记 | 比较器未用通道的输入端悬空易自激/振荡并增加功耗；应接确定电平或加 NC |
| D3 | **单端（孤立）网络** | `FAULT2` 仅连接 `U3.7 (OUT2)` 一个点 | 输出悬空无负载/无测试点，要么补上测试点/上拉，要么删除 |

可选加分提示（非必答，不列入硬性 facts）：`U3` 的 `VCC(3V3)` 附近缺少本地 100nF 去耦（工程仅有 U1 输出端的 `C2=10uF`）。

### 3.4 构建步骤要点

1. 单页 `Main` 布局：左侧电源区（J1/C1/U1/C2/R1/D1），中部 EEPROM `U2` + 上拉 R2/R3 + 比较器 `U3` + 分压电阻 R4~R8，右侧 J2/J3 排针。
2. 总线处理（**构建难度最高一步，先做小样验证 CAL-06**）：对 J2/J3 每脚拉出短导线并加网络标签 `DATA0..DATA3`，再由总线入口接到 `BUS` 主线段（`SCH_PrimitiveBus` 系列 API / 或在领导确认后手写 `TBus.busEntry`）。若发现当前版本 API 不支持创建总线入口，则保留总线 `BUS(DATA[0:3])` 与网络标签并存的最小可用形态，并在 `cases/case03_hierarchy_bus_audit/README` 记录降级说明（题库 C3-Q12 的 `DATA1/J2.2/J3.2` 事实依赖网络标签，不依赖总线展开细节，仍成立）。
3. 保存后导出官方网表并核对 §3.2；归档 DRC 详细结果（预期会报 `U3.6` 悬空、`FAULT2` 单端等）。

### 3.5 验收标准

- 器件 17 颗；BUS 1 条（`NET="DATA[0:3]"`）；网络总数 = 14 个（`5V`,`GND`,`3V3`,`PWR_LED`,`I2C_SDA`,`I2C_SCL`,`DIV_MID`,`VREF`,`FAULT1_N`,`FAULT2`,`DATA0`~`DATA3`，其中 `FAULT2` 为单端网络）；悬空集合 = `{U3.6}`；单端网络集合 = `{FAULT2}`。
- `rule_checks` 应至少命中 D1/D2/D3 三项种子缺陷（D1 为启发式规则：器件供电网络 ≠ 其上拉/信号网络所属电源域）。

---

## 4. 三案与题型的对应关系

| 题型 `category` | case01 | case02 | case03 |
| --- | --- | --- | --- |
| `floating_pin` | ✅ Q01/Q10（U2.7） | ✅ Q11（无悬空） | ✅ Q01（U3.6） |
| `pin_net` | ✅ Q02/Q03 | ✅ Q05/Q06 | ✅ Q03/Q04 |
| `net_members` | ✅ Q04/Q08 | ✅ Q07 | ✅ Q05/Q06/Q07/Q12 |
| `path_trace` | ✅ Q05/Q06 | ✅ Q10 | ✅ Q10 |
| `cross_page` | ✅ Q11（单页无跨页） | ✅ Q01/Q02/Q03 | ✅ Q09（单页无跨页） |
| `power_tree` | ✅ Q07 | ✅ Q08 | ✅ Q08 |
| `bom_attr` | ✅ Q09 | ✅ Q09 | ✅ Q11 |
| `rule_check` | ✅ Q10 | ✅ Q04 | ✅ Q02 |
| `out_of_scope`（拒答） | ✅ Q12/Q13/Q14 | ✅ Q12/Q13/Q14 | ✅ Q13/Q14/Q15 |

## 5. 构建顺序与风险预案

1. **先 case01**（最小闭环，验证 API 放置/连线/保存/导出全链路与 CAL-01~05/09）。
2. **再 case03 的总线小样 + 缺陷摆放**（验证 CAL-06），**同时 case02 多页框架**（验证 CAL-07 跨页合并）。
3. 风险与降级：
   - `AMS1117-3.3` 若符号带第 4 脚（散热片）未接 → 网表多一个悬空；构建时按蓝图接 `3V3` 并在冻结时记录。
   - LED 的引脚号（A/K=1/2 或 2/1）各库可能不同 → 题库 facts 对 LED 使用 `D1`+网络名，不断言 LED 数字脚号。
   - 网络标签若需通过 `SCH_SourcePrimitiveAttribute` 源 API 创建，需按 CAL-05 先确认落盘形态；若 API 不可用，退化为手写对应 COMPONENT+ATTR 并用 `format validate` 复核（需领导在写锁内执行）。
   - 总线入口若 API 不支持 → 采用 §3.4 降级形态，不影响题库核心判分。
4. 三案都刻意带有缺陷 → **不要以 DRC 全绿作为构建成功标准**；以「网表与蓝图一致 + 对象计数正确 + 预期缺陷在位」为构建验收标准，DRC 基线按 CAL-10 归档。
