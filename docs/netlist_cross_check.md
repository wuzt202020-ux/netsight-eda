# CAL-07 官方 Protel2 网表 × 自研 `SchematicGraph` 交叉核对报告

> 结论：**3/3 案例 100% 电气等价** —— 器件位号集合、网络名集合、每个网络的引脚集合（位号 + 引脚号）与嘉立创 EDA 专业版 V4.1.148 官方导出的 Protel2 网表逐项完全一致，差异数 **0**。
> 可复跑只读核对脚本：`scripts/netlist_cross_check.py`。运行方式（在仓库根目录执行）：

```bash
PYTHONPATH=src python scripts/netlist_cross_check.py --cases cases
```

---

## 1. 核对方法

1. **官方基准**：解析 `cases/<case_id>/expected/official_netlist.net`（PROTEL NETLIST 2.0）：
   - `[...]` 组件块提取 `DESIGNATOR`（位号集合）；
   - `(...)` 网络块：首行为网络名，其后每行首 token 为 `<位号>-<引脚号>`（如 `U1-4`、`J2-3`），建立 `网络名 → {(位号, 引脚号)}` 映射；
   - 兼容官方导出文件的 `\r\r\n` 换行（夹带空行时忽略空行，不影响字段）。
2. **自研结果**：`parse_eprj3_project(cases/<case_id>/project)` → `SchematicGraph.from_project(...)`，取 `graph.nets[name].pins` 的 `(designator, pin_number)` 集合与 `graph.to_summary_dict()`。
3. **仓库基线**：读取 `cases/<case_id>/expected/expected_summary.json` 做第三方对照。
4. **判定维度**：
   - `components_exact_match`：官方网表位号集合 == 图谱器件位号集合；
   - `official_vs_graph_net_names_equal`：官方网络名集合 == 图谱网络名集合；
   - `exact_net_matches`：逐网络对比 `官方引脚集合 == 图谱引脚集合`；
   - `pins_matched / pins_union`：以 `(网络名, 位号, 引脚号)` 三元组计算精确率/召回率；
   - `graph_vs_expected_summary`：图谱输出与仓库 `expected_summary.json` 全字段一致。

---

## 2. 核对结果总览

| 案例 | 器件数（官方/图谱） | 网络数（官方/图谱/基线） | 官方引脚条目 | 图谱引脚条目 | 精确匹配网络 | 匹配引脚/并集 | 网络名一致率 | 网络成员精确率 | 引脚条目精确率 | 电气等价 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `case01_basic_power_led` | 11 / 11 ✅ | 8 / 8 / 8 ✅ | 29 | 29 | 8 / 8 | 29 / 29 | 100% | 100% | 100% | ✅ |
| `case02_multipage_mcu_sensor` | 14 / 14 ✅ | 10 / 10 / 10 ✅ | 44 | 44 | 10 / 10 | 44 / 44 | 100% | 100% | 100% | ✅ |
| `case03_hierarchy_bus_audit` | 17 / 17 ✅ | 14 / 14 / 14 ✅ | 51 | 51 | 14 / 14 | 51 / 51 | 100% | 100% | 100% | ✅ |
| **合计 / 最低值** | **42 / 42** | **32 / 32 / 32** | **124** | **124** | **32 / 32** | **124 / 124** | **100%** | **100%** | **100%** | **3/3 ✅** |

- 差异清单：`only_in_official_nets = []`、`only_in_graph_nets = []`、`net_differences = []`（三案均为空）。
- 图谱 vs 仓库 `expected_summary.json` 全部字段（`sheet_count`、`sheets`、`component_count`、`designators`、`net_count`、`nets`、`buses`、`floating_pins`）三案均 **逐项一致**。
- 结构化汇总：`all_equivalent: true`、`overall_net_pin_exact_rate: 1.0`、`overall_pin_entry_exact_rate: 1.0`。

---

## 3. 逐案核对明细

### 3.1 `case01_basic_power_led`（单页 / 11 器件 / 8 网络 / 29 个引脚连接点）

- 官方网表 8 个网络：`VIN`、`GND`、`3V3`、`LED1_A`、`TMR`、`U2_OUT`、`CTRL`、`LED2_A`；与图谱、基线集合完全一致。
- 典型多点核对：
  - `GND`（9 个引脚）：`J1-2, C1-2, U1-1(ADJ(GND)), C2-2, D1-2(K), U2-1(GND), C3-2, C4-2, D2-1(K)` —— 含 `AMS1117` 第 1 脚、红灯阴极、绿灯阴极（`KT-0603G` 第 1 脚=K），全部匹配；
  - `3V3`（6 个引脚）：`U1-2, U1-4`（AMS1117 两个 VOUT 引脚）、`C2-1, R1-1, U2-4(RESET), U2-8(VCC)` —— 验证四脚 AMS1117 的散热脚 `4` 与 `2` 同时接入 3V3；
  - `TMR`：`U2-2(TRIG), U2-6(THRES), C4-1`；`CTRL`：`U2-5(CONT), C3-1` —— 引脚名与图谱 `pin_name` 一致。
- 悬空引脚 `U2.7 (DISCH)` 未出现在官方网表任何网络中，与图谱 `floating_pins=["U2.7"]`、基线一致（网表只列已连接网络）。
- 无单端网络、无未命名默认网络（无 `$1N…` 类差异）。

### 3.2 `case02_multipage_mcu_sensor`（3 页 / 14 器件 / 10 网络 / 44 个引脚连接点）

- 官方网表 10 个网络：`5V`、`GND`、`3V3`、`PWR_LED`、`I2C_SCL`、`UART_TX`、`I2C_SDA`、`UART_RX`、`NRST`、`UART_TXD`；与图谱跨页合并结果完全一致。
- 跨页合并验证：
  - `3V3` 11 个引脚跨 3 页：`U1-2, U1-4, C2-1, R1-1, U2-8, C3-1, R2-1, U3-8, R3-1, R4-1, J2-1` —— 官方网表与图谱均把 `Power / MCU / Sensor` 三页同名电源合并为单一网络；
  - `GND` 15 个引脚跨 3 页（含 `U2-3 (PB4)` 与 `J2-2`、`U3-1/2/3/7`）；
  - `I2C_SDA`：`U2-5(PB0), U3-5(SDA), R3-2`（MCU + Sensor 两页）；`I2C_SCL`：`U2-7(PB2), U3-6(SCL), R4-2`（两页）；`UART_RX`：`U2-2(PB3), J2-4`（两页）。
- 刻意的拼写失配缺陷如实保留：`UART_TX` 仅 `U2-6(PB1)` 一个引脚、`UART_TXD` 仅 `J2-3` 一个引脚；官方网表同样将二者列为两个独立单端网络 —— 官方导出与自研图谱对"未真正连通"的判断 100% 一致。
- 本工程无悬空引脚，与基线 `floating_pins=[]` 一致。

### 3.3 `case03_hierarchy_bus_audit`（单页 / 17 器件 / 14 网络 + 总线 / 51 个引脚连接点）

- 官方网表 14 个网络：`5V`、`GND`、`3V3`、`PWR_LED`、`I2C_SDA`、`I2C_SCL`、`FAULT1_N`、`VREF`、`DIV_MID`、`FAULT2`、`DATA0`、`DATA1`、`DATA2`、`DATA3`；与图谱（含总线成员网络 `DATA0..DATA3`）完全一致。
- 总线 `DATA[0:3]`：官方网表按成员网络展开为 4 个两引脚网络（`DATA0: J2-1,J3-1`、`DATA1: J2-2,J3-2`、`DATA2: J2-3,J3-3`、`DATA3: J2-4,J3-4`），与图谱 `BusInfo(DATA[0:3] → DATA0..DATA3)` 展开后的网络成员逐项一致。
- 种子缺陷相关网络核对：
  - `FAULT2`：仅 `U3-7(2OUT)` 一个引脚（单端网络，两端一致）；
  - `VREF`：`U3-2(1IN-), U3-5(2IN+), R6-2, R7-1`；`DIV_MID`：`U3-3(1IN+), R4-2, R5-1`；
  - `I2C_SDA`：`U2-5(SDA), R2-2`；`I2C_SCL`：`U2-6(SCL), R3-2`（上拉接 3V3 的 `R2-1/R3-1` 位于 `3V3` 网络）；
  - `5V`：`J1-1, C1-1, U1-3, U2-8(VCC), R4-1` —— 验证 `AT24C02N` 的 `8` 脚确实位于 5V 电源域（电源域交叉种子缺陷）。
- 悬空引脚 `U3.6 (2IN-)` 不在任何官方网表中，与基线 `floating_pins=["U3.6"]` 一致。

---

## 4. 命名差异说明

| 项目 | 说明 |
| --- | --- |
| 默认网络名（`$1N…`） | 三案所有网络均由显式网络名（`ATTR NET` / 电源符号 `Name`）驱动，未出现自动默认网名，官方网表与图谱零命名差异 |
| 图页前缀 | 官方 Protel2 网表为全局网络名（不带图页前缀）；图谱跨页合并后同名同全局，单页内网名亦一致 |
| 总线 | 官方网表不保留 `DATA[0:3]` 总线结构，仅导出成员网络 `DATA0..DATA3`；图谱同时保留总线语义（`buses=["DATA[0:3]"]`）并展开成员，与官方一致 |
| 未连接引脚 / NC | 网表只列已连接网络，悬空脚 `U2.7`、`U3.6` 不出现；图谱单独在 `floating_pins` 报告，二者互补且与基线一致 |
| 引脚名 | 官方网表每行附带的引脚名与图谱 `pin_name` 实测值一致（等价判定以 `(位号, 引脚号)` 为准） |
| 换行格式 | 官方导出文件为 `\r\r\n` 双回车换行、含空行；只读核对脚本已兼容 |

---

## 5. 结论与复现

1. **CAL-07 冻结**：跨页网络合并、总线展开、电源/地符号全局合并规则与嘉立创 EDA V4.1.148 官方网表引擎完全对齐（3 案 42 器件 / 32 网络 / 124/124 引脚条目零差异）。
2. 评委克隆仓库后，可直接在任意包含 `expected/official_netlist.net` 的案例集上运行 `PYTHONPATH=src python scripts/netlist_cross_check.py --cases cases` 复现本报告结论。
