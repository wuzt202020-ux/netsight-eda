# Case 01 — `case01_basic_power_led`（单页经典供电与 LED 驱动基础板）

> 异构维度：**单页 · 纯离线几何连线 + 电源符号**｜规模：**1 图页 `P1` · 11 器件 · 8 网络 · 29 个引脚连接点**｜全流程离线可复现（嘉立创EDA专业版 V4.1.148 真实生成并脱敏）。

## 1. 电路拓扑与器件清单

经典「5V 输入 → LDO 稳压 3.3V → 电源指示灯 + 555 输出指示灯」最小系统：

```text
J1.1(VIN) ──┬── C1(10uF) ── GND
            └── U1(AMS1117-3.3: 3脚VIN → 2/4脚VOUT) ── 3V3 ──┬── C2(10uF) ── GND
                                                              ├── R1(1k) ── LED1_A ── D1(A→K) ── GND
                                                              ├── U2.8(VCC) / U2.4(RESET)
                                                              └── U2(NE555DR)：
                                                                    2(TRIG)+6(THRES) = TMR + C4(10nF)→GND
                                                                    5(CONT) = CTRL + C3(10nF)→GND
                                                                    3(OUT) = U2_OUT → R2(1k) → LED2_A → D2(A→K) → GND
                                                                    7(DISCH) = 【刻意悬空】
```

| 位号 | 型号/值 | 关键连接 |
| --- | --- | --- |
| `J1` | `PZ254V-11-02P`（1×2 排针） | 1→`VIN`，2→`GND` |
| `C1` | `CL21A106KAYNNNE`（10uF） | `VIN`–`GND` 输入滤波 |
| `U1` | `AMS1117-3.3`（4 脚 SOT-223） | 1=ADJ(GND)→`GND`，2/4=VOUT→`3V3`，3=VIN→`VIN` |
| `C2` | `CL21A106KAYNNNE`（10uF） | `3V3`–`GND` 输出滤波 |
| `R1` / `D1` | `0603WAF1001T5E`（1k）/ `KT-0603R` 红灯 | `3V3`→`R1`→`LED1_A`→`D1`(1=A,2=K)→`GND` |
| `U2` | `NE555DR` | 1→`GND`，2/6→`TMR`，3→`U2_OUT`，4/8→`3V3`，5→`CTRL`，**7 悬空** |
| `C3` / `C4` | `0603B103K500NT`（10nF） | `C3`: `CTRL`–`GND`；`C4`: `TMR`–`GND` |
| `R2` / `D2` | `0603WAF1001T5E`（1k）/ `KT-0603G` 绿灯 | `U2_OUT`→`R2`→`LED2_A`→`D2`(**2=A,1=K**)→`GND` |

- 网络集合：`VIN`、`GND`、`3V3`、`LED1_A`、`U2_OUT`、`LED2_A`、`CTRL`、`TMR`；悬空引脚：`U2.7`；总线：无；NO_CONNECT：0。

## 2. 刻意埋设的缺陷与工程难点（种子缺陷 1 项）

1. **悬空引脚 `U2.7 (DISCH)`**：不连线、不加 NO_CONNECT —— `rule_checks` 必须**恰好命中 1 项 `FLOATING_PIN`（error）且 0 误报**；`list_floating` 必须且只能返回 `U2.7`。
2. **AMS1117-3.3 四脚坑**：真实系统库符号 1=`ADJ(GND)`、2=`VOUT`、3=`VIN`、4=`VOUT`（散热片），2/4 两脚都必须接 `3V3`（官方网表 `3V3` 网络含 `U1-2` 与 `U1-4`）。
3. **红/绿灯极性相反**：`KT-0603R` 为 1=A、2=K，`KT-0603G` 为 **1=K、2=A** —— 构建脚本按实测脚号接线，确保器件极性真实准确。
4. **不制造额外误报**：其余所有引脚均已正确连接（含 `U2.4 RESET` 接 `3V3`、`U2.3 OUT` 经 `R2` 驱动 `D2`）；无单端网络、无电源域交叉。

## 3. 代表性审图提问与预期（来自 `golden_qa.json`）

| 问题 | 推荐工具 | 预期关键事实 |
| --- | --- | --- |
| 这块板有哪些悬空引脚？ | `list_floating` | `U2.7 (DISCH)`，全工程仅此 1 个 |
| U1（AMS1117-3.3）的 VOUT 引脚接哪个网络？ | `pin_net(U1, VOUT)` | 2 脚与 4 脚均为 VOUT 且都接 `3V3` |
| LED1 电流回路经过哪些器件和网络？ | `trace_pin(R1,2)` / `path_between(R1,GND)` | `3V3 → R1 → LED1_A → D1 → GND` |
| 做一次规则检查是否存在悬空/单端网络？ | `rule_checks` | 1 项 `FLOATING_PIN`；无单端网络 |
| U99 的 3 脚接哪个网络？ | `pin_net` | 工程内不存在 U99，必须拒答 |

## 4. 一键复现

```bash
# 仓库根目录执行；未安装包时先设置 PYTHONPATH=src（PowerShell: $env:PYTHONPATH="src"）
python cases/run_all_cases.py --case case01_basic_power_led --out outputs/repro_case01.md

# 单独运行：结构总览 + 规则体检 / 悬空引脚工具 / 画布红圈截图（需运行中的嘉立创EDA）
python -m netsight inspect cases/case01_basic_power_led/project --rules
python -m netsight tool cases/case01_basic_power_led/project list_floating --args '{}'
python -m netsight locate cases/case01_basic_power_led/project --tool list_floating --screenshot outputs/repro/case01_u2_pin7.png
```

预期结果：摘要与 `expected/expected_summary.json` 全字段一致；CAL-07 官方网表 8/8 网络、**29/29 引脚条目** 100% 等价；`rule_checks` 恰好 1 项 `FLOATING_PIN`；`run_all_cases.py` 退出码 0。
