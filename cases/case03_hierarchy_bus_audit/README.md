# Case 03 — `case03_hierarchy_bus_audit`（混合电源域 + 比较器 + 原生总线 `DATA[0:3]` 多缺陷审计板）

> 异构维度：**单页 · 原生 BUS 总线与展开 · 5V/3V3 混合电源域 · 多缺陷审计与越界拒答**｜规模：**1 图页 `Main` · 17 器件 · 14 网络 + 总线 `DATA[0:3]` · 51 个引脚连接点**｜嘉立创EDA专业版 V4.1.148 真实生成并脱敏。

## 1. 电路拓扑与器件清单

- **电源树**：`J1.1 (5V)` → `U1 (AMS1117-3.3)` → `3V3`；`C1/C2` 10uF 输入/输出滤波；`R1(1k)+D1` 电源指示。
- **5V 域直接负载**：`U2 (AT24C02N)` 的 8 脚 `VCC` 接 `5V`、`R4` 上臂接 `5V`（分压支路 `5V→R4 10k→DIV_MID→R5 10k→GND`）。
- **3V3 域**：`U3 (LM393DR)` 比较器、`R6/R7` 基准分压（`3V3→R6→VREF→R7→GND`）、`R8` 上拉、`R2/R3` I2C 上拉。
- **I2C EEPROM**：`U2` 的 1/2/3(A0/A1/A2) 与 7(WP) 接地，5(SDA)→`I2C_SDA`，6(SCL)→`I2C_SCL`；`R2/R3 (4.7k)` 将两线**上拉到 `3V3`**（与 `U2` 的 5V 供电不同域）。
- **比较器通道**：`U3.3 (1IN+)` 接 `DIV_MID`，`U3.2 (1IN-)` 与 `U3.5 (2IN+)` 接 `VREF`，`U3.1 (1OUT)` 经 `R8` 上拉输出 `FAULT1_N`，`U3.7 (2OUT)` 仅引出单端网络 `FAULT2`，**`U3.6 (2IN-)` 刻意悬空**。
- **4 位总线**：`J2`、`J3`（各 1×4 排针）的 4 个引脚分别接 `DATA0..DATA3`，并由原生 `BUS` 记录 `DATA[0:3]` 汇接（`busEntry` map 内嵌）。

| 位号 | 型号/值 | 关键连接 |
| --- | --- | --- |
| `J1` | `PZ254V-11-02P` | 1→`5V`，2→`GND` |
| `C1` / `C2` | `CL21A106KAYNNNE`（10uF） | `C1`: `5V`–`GND`；`C2`: `3V3`–`GND` |
| `U1` | `AMS1117-3.3`（4 脚） | 3=VIN→`5V`，2/4=VOUT→`3V3`，1=ADJ(GND)→`GND` |
| `R1` / `D1` | `0603WAF1001T5E`（1k）/ `KT-0603R` | `3V3`→`R1`→`PWR_LED`→`D1`(1=A,2=K)→`GND` |
| `U2` | `AT24C02N`（SOIC-8） | 1=A0、2=A1、3=A2、7=WP→`GND`；4=GND；5=SDA→`I2C_SDA`；6=SCL→`I2C_SCL`；**8=VCC→`5V`** |
| `R2` / `R3` | `0603WAF4701T5E`（4.7k） | `R2`: `3V3`–`I2C_SDA`；`R3`: `3V3`–`I2C_SCL` |
| `U3` | `LM393DR`（SOIC-8） | 1=1OUT→`FAULT1_N`；2=1IN-、5=2IN+→`VREF`；3=1IN+→`DIV_MID`；4=GND；**6=2IN- 悬空**；7=2OUT→`FAULT2`；8=VCC→`3V3` |
| `R4` / `R5` | `0603WAF1002T5E`（10k） | `R4`: `5V`–`DIV_MID`；`R5`: `DIV_MID`–`GND` |
| `R6` / `R7` | `0603WAF1002T5E`（10k） | `R6`: `3V3`–`VREF`；`R7`: `VREF`–`GND` |
| `R8` | `0603WAF1002T5E`（10k） | `3V3`–`FAULT1_N`（1OUT 上拉） |
| `J2` / `J3` | `PZ254V-11-04P`（1×4 排针 ×2） | 1..4→`DATA0`..`DATA3`（汇入总线 `DATA[0:3]`） |

## 2. 刻意埋设的缺陷与工程难点（种子缺陷 4 项，0 误报）

1. **`POWER_DOMAIN_MISMATCH` ×2（warning）**：`U2(AT24C02N)` 由 `5V` 供电，但信号 `I2C_SDA`/`I2C_SCL` 分别经 `R2`/`R3` 上拉到 `3V3`（5V 器件的高电平阈值 `0.7×VCC=3.5V`，3.3V 上拉裕量不足且存在倒灌风险）。
2. **`FLOATING_PIN` ×1（error）**：`U3.6 (2IN-)` 未连接且无 NO_CONNECT。
3. **`SINGLE_PIN_NET` ×1（warning）**：`FAULT2` 仅连接 `U3.7 (2OUT)` 一个连接点（孤立输出，无拼写近似配对）。
4. **总线语义**：`find_net("DATA[0:3]")` 返回 `width=4`、`members=["DATA0","DATA1","DATA2","DATA3"]`，且 `DATA1` 精确挂接 `J2.2`、`J3.2`；官方网表同样展开为 4 个两脚网络。
5. **边界陷阱**：`DIV_MID` 经分压电阻 `R4` 连 `5V`，规则引擎已区分分压电阻与上拉电阻，**不误报** `U3` 电源域问题 —— 全工程规则命中数必须**恰好 4 项**。

## 3. 代表性审图提问与预期（来自 `golden_qa.json`）

| 问题 | 推荐工具 | 预期关键事实 |
| --- | --- | --- |
| 全面规则体检：列出全部工程隐患 | `rule_checks` | 恰好 4 项：1×`FLOATING_PIN(U3.6 2IN-)`、1×`SINGLE_PIN_NET(FAULT2/U3.7 2OUT)`、2×`POWER_DOMAIN_MISMATCH(U2 5V 供电 / R2,R3 上拉 3V3)` |
| 总线 `DATA` 位宽多少？`DATA1` 连接哪些引脚？ | `find_net(DATA[0:3])` + `net_fanout(DATA1)` | `DATA[0:3]` 宽 4，成员 `DATA0..DATA3`；`DATA1` → `J2.2`、`J3.2` |
| `U2` 的 VCC 接哪个网络？与 R2/R3 上拉同电源域吗？ | `pin_net(U2,8)` / `pin_net(R2,1)` | `U2.8→5V`；`R2/R3` 上端→`3V3`，**不是同一电源域** |
| `U99` 的 8 脚接哪个网络？`SPI_MOSI` 上有哪些器件？ | `pin_net` / `find_net` | 工程中不存在，必须明确拒答 |
| `AT24C02` 页写入周期最大是多少毫秒？ | `bom_attr` | 工程内无该规格书参数，必须拒答并提示查阅数据手册 |

## 4. 一键复现

```bash
# 仓库根目录执行；未安装包时先设置 PYTHONPATH=src（PowerShell: $env:PYTHONPATH="src"）
python cases/run_all_cases.py --case case03_hierarchy_bus_audit --out outputs/repro_case03.md

# 单独运行：规则体检 / 总线查询 / 画布定位（需运行中的嘉立创EDA）
python -m netsight inspect cases/case03_hierarchy_bus_audit/project --rules
python -m netsight tool cases/case03_hierarchy_bus_audit/project find_net --args '{"query":"DATA[0:3]"}'
python -m netsight locate cases/case03_hierarchy_bus_audit/project --tool rule_checks --screenshot outputs/repro/case03_rule_checks.png
```

预期结果：摘要与 `expected/expected_summary.json` 全字段一致；CAL-07 官方网表 14/14 网络（含 `DATA0..DATA3`）、**51/51 引脚条目** 100% 等价；`rule_checks` 恰好 4 项种子缺陷且 `DIV_MID/R4` 0 误报；`run_all_cases.py` 退出码 0。
