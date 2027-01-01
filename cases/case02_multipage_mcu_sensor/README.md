# Case 02 — `case02_multipage_mcu_sensor`（三页 MCU + I2C EEPROM 传感板）

> 异构维度：**多页 · 跨页网络标签 / 跨层电源符号合并 · 复位与去耦**｜规模：**3 图页 `Power` / `MCU` / `Sensor` · 14 器件 · 10 网络 · 44 个引脚连接点**｜嘉立创EDA专业版 V4.1.148 真实生成并脱敏。

## 1. 三页电路拓扑与器件清单

| 图页 | 位号 | 型号/值 | 关键连接 |
| --- | --- | --- | --- |
| `Power` | `J1` | `PZ254V-11-02P`（1×2 排针） | 1→`5V`，2→`GND` |
| `Power` | `C1` / `C2` | `CL21A106KAYNNNE`（10uF ×2） | `C1`: `5V`–`GND`；`C2`: `3V3`–`GND` |
| `Power` | `U1` | `AMS1117-3.3`（4 脚） | 3=VIN→`5V`，2/4=VOUT→`3V3`，1=ADJ(GND)→`GND` |
| `Power` | `R1` / `D1` | `0603WAF1001T5E`（1k）/ `KT-0603R` 红灯 | `3V3`→`R1`→`PWR_LED`→`D1`(1=A,2=K)→`GND` |
| `MCU` | `U2` | `ATTINY85-20SU`（SOIC-8） | 1=PB5(RESET)→`NRST`；2=PB3→`UART_RX`；3=PB4→`GND`；4=GND；5=PB0(SDA)→`I2C_SDA`；6=PB1→`UART_TX`；7=PB2(SCL)→`I2C_SCL`；8=VCC→`3V3` |
| `MCU` | `C3` / `C4` | `CC0603KRX7R9BB104`（100nF ×2） | `C3`: `3V3`–`GND` 去耦；`C4`: `NRST`–`GND` 复位电容 |
| `MCU` | `R2` | `0603WAF1002T5E`（10k） | `3V3`→`R2`→`NRST` 复位上拉 |
| `Sensor` | `U3` | `AT24C02N`（SOIC-8 EEPROM） | 1=A0、2=A1、3=A2、7=WP→`GND`；4=GND；5=SDA→`I2C_SDA`；6=SCL→`I2C_SCL`；8=VCC→`3V3` |
| `Sensor` | `R3` / `R4` | `0603WAF4701T5E`（4.7k ×2） | `R3`: `3V3`–`I2C_SDA`；`R4`: `3V3`–`I2C_SCL`（I2C 上拉） |
| `Sensor` | `J2` | `PZ254V-11-04P`（1×4 排针） | 1→`3V3`，2→`GND`，3→`UART_TXD`（刻意拼写差异），4→`UART_RX` |

- 10 个网络：`5V`、`GND`、`3V3`、`PWR_LED`、`I2C_SCL`、`I2C_SDA`、`UART_TX`、`UART_TXD`、`UART_RX`、`NRST`；无悬空引脚；无总线。
- **5 个跨页网络**（引擎自动合并）：`3V3`（Power/MCU/Sensor，11 脚）、`GND`（Power/MCU/Sensor，15 脚）、`I2C_SCL`（MCU/Sensor，3 脚）、`I2C_SDA`（MCU/Sensor，3 脚）、`UART_RX`（MCU/Sensor，2 脚）。

## 2. 刻意埋设的缺陷与工程难点（种子缺陷 2 项）

1. **拼写失配单端网络 `UART_TX` ↔ `UART_TXD`**：MCU 页 `U2.6 (PB1)` 的导线命名为 `UART_TX`，Sensor 页排针 `J2.3` 误写为 `UART_TXD` → 两个网络各只有 1 个连接点。`rule_checks` 必须**恰好命中 2 项 `SINGLE_PIN_NET`（error）**，且 `suspected_typo_matches` 互相指向；官方网表同样把它们导出为两个独立单端网络。
2. **跨页合并陷阱**：同名网络标签跨 `MCU`/`Sensor` 合并、电源/地符号跨 `Power`/`MCU`/`Sensor` 全局合并；若解析器只按单页处理，`I2C_SDA`/`I2C_SCL` 扇出会从 3 错成 1、`3V3` 会漏掉两页负载。
3. **上拉归属与复位网络**：`I2C_SDA` 上拉电阻为 `R3`（接 `3V3`）、`I2C_SCL` 为 `R4`；`NRST` 网络由 `U2.1`、`R2.2`、`C4.1` 三点组成 —— 需通过 `trace_pin`/`pin_net`/`find_net` 精确定位。
4. **无悬空脚**：`U2.3 (PB4)` 直接接地，14 颗器件全部引脚均连接 —— `list_floating` 应为空（0 个）。

## 3. 代表性审图提问与预期（来自 `golden_qa.json`）

| 问题 | 推荐工具 | 预期关键事实 |
| --- | --- | --- |
| `I2C_SDA` 出现在哪几张图页？连接哪些引脚？ | `cross_page_nets` + `find_net` | `MCU` 与 `Sensor` 两页；`U2.5`、`R3.2`、`U3.5`（扇出 3） |
| 上拉电阻 R3 两端接哪？给哪条线提供上拉？ | `pin_net(R3,1/2)` | 一端 `3V3`、另一端 `I2C_SDA`，上拉到 `3V3` |
| 是否存在拼写近似但未真正连通的单端网络？ | `rule_checks` | `UART_TX`（仅 `U2.6`，MCU）↔ `UART_TXD`（仅 `J2.3`，Sensor） |
| 本工程有悬空引脚吗？ | `list_floating` | 无悬空引脚（0 个） |
| U2 的 Flash 容量与最高主频是多少？ | `bom_attr` | 工程内无该规格书参数，必须拒答并提示查阅数据手册 |

## 4. 一键复现

```bash
# 仓库根目录执行；未安装包时先设置 PYTHONPATH=src（PowerShell: $env:PYTHONPATH="src"）
python cases/run_all_cases.py --case case02_multipage_mcu_sensor --out outputs/repro_case02.md

# 单独运行：跨页网络 / I2C_SDA 成员 / 规则检查 / 画布红圈（需运行中的嘉立创EDA）
python -m netsight tool cases/case02_multipage_mcu_sensor/project cross_page_nets
python -m netsight tool cases/case02_multipage_mcu_sensor/project find_net --args '{"query":"I2C_SDA"}'
python -m netsight inspect cases/case02_multipage_mcu_sensor/project --rules
python -m netsight locate cases/case02_multipage_mcu_sensor/project --tool rule_checks --screenshot outputs/repro/case02_mcu_uart_typo.png
```

预期结果：摘要与 `expected/expected_summary.json` 全字段一致；CAL-07 官方网表 10/10 网络、**44/44 引脚条目** 100% 等价；`rule_checks` 恰好 2 项 `SINGLE_PIN_NET`（拼写互指）；`cross_page_nets` 返回 5 个跨页网络；`run_all_cases.py` 退出码 0。
