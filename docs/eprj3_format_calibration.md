# `.eprj3` / `.esch2` 原理图解析规范 附录 v1.1（实测冻结修订）

> 归属：MSG-0003 Step 1 ｜ 编写：deepseek-worker（WorkBuddy）｜ 日期：2027-01-01
> 基线：`eprj3_sch_format_spec.json / .md`（v1.0.0，基于 `V4.1.148` `doc.format` 实测）
> 修订依据：`_ai_collab/shared_artifacts/from_antigravity/cal_empirical_results.json`（antigravity-leader 持锁实测，86 引脚 `max_error == 0.0`）
> 本附录用于覆盖 v1.0.0 中标注 `needs_empirical_check` 的 CAL-01/02/03/04/05/06/08/09 各项；CAL-07 跨页合并与 CAL-10 DRC 基线仍待案例构建后实测归档。

---

## 1. 引脚坐标变换公式（CAL-01 / CAL-02 / CAL-03 冻结 · ZERO ERROR）

**坐标系**：`SCH_PAGE` 与 `SYMBOL` 本地文件在 `yAxisDirection == "up"` 下均为 **Y 向上、0.01 inch** 坐标系。

**核心结论（与 v1.0.0 的假设不同，以实测为准）**：

1. **符号 `PIN(x, y)` 本身就是电气连接端点**（raw_xy），**不要**按 `length` 加减偏移；`length` 仅用于渲染引脚线段。
2. **变换顺序**：先在符号局部坐标按**磁盘 `COMPONENT.rotation` 逆时针旋转**，再在旋转之后镜像，最后平移。实测公式：
   ```text
   (px, py) = symbol PIN (x, y)（若 yAxisDirection == "down" 则 py = -py）
   θ = radians(COMPONENT.rotation)            # 磁盘角度，直接使用，无需 360-θ 换算
   xr = px*cos(θ) - py*sin(θ)
   yr = px*sin(θ) + py*cos(θ)
   if COMPONENT.isMirror:  xr = -xr           # 旋转之后左右镜像（对 X 取反）
   abs_x = cx + xr
   abs_y = cy + yr                            # (cx, cy) = COMPONENT.x / y（同样已归一化为 Y 向上）
   ```
3. **视角修正**：v1.0.0 引用手册示例的「磁盘 rotation = (360 − API 角度)%360」只说明编辑器写盘时把 API 角换算成磁盘角；**解析器读盘阶段应直接使用磁盘 `rotation` 做逆时针旋转**（上式为实测零误差公式），不要再做一次 `360−θ` 变换。
4. **验证覆盖**：8× `AMS1117-3.3`（rot 0/90/180/270 × mirror false/true）、2× `NE555DR`、2× `R0603`，以及 `ATTINY85 / AT24C02 / LM393 / LEDs / Headers`，**合计 86 个引脚，`max_error = 0.0`**。
5. **实现对照**：`Netsight-EDA` 已落地的 `netsight/parser/eprj3_parser.py::transform_pin_coords()` 与上述公式一致（含 `y_dir=="down"` 归一化、90° 整数倍三角误差消除、`round(...,4)`）。

---

## 2. 墓碑删除记录归并规则（v1.1 新增，真机重大发现）

**现象**：在嘉立创 EDA 中删除图元后，`.esch2` 不会立刻物理抹掉旧记录，而是追加一条**空载荷墓碑行**：

```text
{"type":"<TYPE>","ticket":<N>,"id":"<ID>"}|||
```

**解析硬规则**：

1. 逐行解析时，`||` 之后载荷为空（`|||` 结尾）→ 记为 `body = None` 的墓碑记录，**不得当坏行丢弃、也不得当有效图元**。
2. **同一文档段内**按 `(type, id)` 分组归并：
   - `ticket` 大者胜（`ticket` 相同时后出现者胜，保证确定性）；
   - 最终胜出者为墓碑（`body is None`）→ **彻底剔除该图元**；
   - 无 `id` 的行（如 `DOCHEAD`）不参与归并，按原顺序保留（`DOCHEAD` 另作分文档边界）。
3. 归并后输出顺序按记录在原文件中的顺序稳定排序，避免同一批加载顺序抖动。
4. 归并**按文档段独立执行**（每个 `DOCHEAD` 开启的文档各自维护 `(type,id)→max(ticket)` 映射），不同文档段内同 id 互不影响。
5. 已知影响：`COMPONENT` / `ATTR` / `LINE` / `WIRE` / `PIN` / `PART` / `TEXT` 等任何带 id 的图元都会出现墓碑；解析器若忽略墓碑，会把已删除的器件/导线"复活"，导致网络表与画布不一致。

---

## 3. 导线连通判定（CAL-04 冻结）

| 规则 | 内容 |
| --- | --- |
| 容差 | `CONNECT_TOLERANCE = 0.25`（单位 0.01 inch，即 2.5 mil） |
| 同组连通 | 通过 `LINE.lineGroup == WIRE.id` 归属同一 `WIRE` 组的所有线段天然连通 |
| 端点命中 | 线段**端点**落在另一条线段上（端点重合、或端点落在另一线段内部即 T 型交汇）→ 连通 |
| 中段交叉 | 两条正交线段仅在**各自中段十字交叉**（互无端点落在对方上）→ **不连通** |
| 点实体命中 | 器件引脚、NetFlag/NetPort 引脚、`_NETLABEL_` 悬浮标签的点落在导线上或彼此重合（≤0.25）→ 连通 |
| 编辑器落笔 | `SCH_PrimitiveWire.create` 在落点处自动打断既有线段（落点变端点 → junction）；同一输入折线内共线相邻段自动合并 |

---

## 4. 网络标识 / 总线 / 非连接落盘实锤（CAL-05 / CAL-06 / CAL-08 冻结）

| 对象 | 磁盘落盘形态（实测） |
| --- | --- |
| **NetFlag（电源/地符号）** | `COMPONENT`（引用嵌入式 `SYMBOL` 文档 `TMSymbol.docType = 18`，该符号仅 1 个引脚位于 `(x, y)`）＋ `ATTR key="Name"` 与 `ATTR key="Global Net Name"`（承载网络名） |
| **NetPort（网络端口）** | `COMPONENT`（`SYMBOL.docType = 19`，1 个引脚位于 `(x, y)`）＋ `ATTR key="Name"` |
| **导线上的网络标签 / 导线网名** | 统一为 `ATTR key="NET", parentId=<WIRE 组 id>`（`x/y` 位于导线上）；**不存在独立的 NetLabel 图元**，由 `SCH_PrimitiveWire.create(line, netName)` 直接传入网络名即可落盘 |
| **孤立悬浮网络标签** | `ATTR key="_NETLABEL_", parentId="$$root"`，带 `x/y` |
| **No-Connect（非连接标记）** | `ATTR key="NO_CONNECT", value="yes", parentId="<COMPONENT id>-<SYMBOL PIN id>"`（引脚派生 id 形如 `<comp_id>-<pin_id>`）；**不是独立图元** |
| **BUS（总线）** | `BUS` 记录（`busEntry` map 内嵌总线入口）＋ 成员 `LINE`（`lineGroup=<BUS id>`）＋ `ATTR key="NET", value="DATA[0:3]", parentId=<BUS id>` |
| **引脚编号/名称/类型** | 符号页 `PIN` 行本身不带名称；名称/编号/类型/NC 均在 `ATTRIBUTE` 行（`Pin Name` / `Pin Number` / `Pin Type` / `NO_CONNECT`，`parentId=<PIN 行 id>`） |
| **标题栏/图框** | `COMPONENT`（`sheet` 类型，无位号）＋其上的 `Title Block`/`Border`/… `ATTR`；解析器按 `role != "part"` 过滤，不参与 BOM/器件计数 |

---

## 5. CAL-09 实查系统库器件冻结表（V4.1.148 半离线系统库）

> 系统库定位常量：`libraryType: '3'`，`libraryUuid: '0819f05c4eef4c71ace90d822a990e87'`（官方手册与实测表一致，属公开系统库常量，非个人账号信息）。
> 所有器件 UUID 必须直接引用本表，禁止手写猜 uuid。

| 键 | 型号/名称 | LCSC | UUID | 引脚（编号 → 实测 `pinName`） | 备注 |
| --- | --- | --- | --- | --- | --- |
| `R1K` | 0603WAF1001T5E | C21190 | `18db11499a04403ba8c98e2f7a687fbc` | 1→1, 2→2 | 1kΩ 0603 |
| `R10K` | 0603WAF1002T5E | C25804 | `b948db94476e4027ac8953235755ec96` | 1→1, 2→2 | 10kΩ 0603 |
| `R4K7` | 0603WAF4701T5E | C23162 | `0f0661658cdd4f45888ea39caf7e9650` | 1→1, 2→2 | 4.7kΩ 0603 |
| `C100N` | CC0603KRX7R9BB104 | C14663 | `96b39256cc3f4d80bd3b503deb4f3328` | 1, 2（电容标准两脚） | 100nF 0603 |
| `C10N` | 0603B103K500NT | C57112 | `ba0ef844dedf4abe96b23ed2bec15b20` | 1, 2 | 10nF 0603 |
| `C10U` | CL21A106KAYNNNE | C2980800 | `f0c7df795bfa440791f22a6df319d993` | 1, 2 | 10uF 0805 |
| `AMS1117` | AMS1117-3.3 | C2891839 | `710e85d0901e4548925bb3e21a646fdd` | **1→ADJ(GND), 2→VOUT, 3→VIN, 4→VOUT** | **4 脚（含散热片第 4 脚 VOUT），2/4 脚必须都接 3V3** |
| `NE555` | NE555DR | C695838 | `d2b9b9aa50994a128219dcbb4e3e5bd8` | 1→GND, 2→TRIG, 3→OUT, 4→RESET, 5→**CONT**, 6→THRES, 7→DISCH, 8→VCC | 第 5 脚名为 CONT（非 CTRL） |
| `ATTINY85` | ATTINY85-20SU | C89852 | `c2b7d1541af54b7396c2365791f85424` | 1→**PB5 (RESET)**, 2→PB3, 3→PB4, 4→GND, 5→**PB0 (SDA)**, 6→PB1, 7→**PB2 (SCL)**, 8→VCC | 3 脚 PB4 接地，无悬空脚 |
| `AT24C02` | AT24C02N | C434606 | `126cf31b4ece4c32bb8bf2d910b16c8f` | 1→A0, 2→A1, 3→A2, 4→GND, 5→SDA, 6→SCL, 7→WP, 8→VCC | 1/2/3/7 接地 |
| `LM393` | LM393DR | C67470 | `d043efc45195495f96bfb5ff034ba0eb` | 1→**1OUT**, 2→**1IN-**, 3→**1IN+**, 4→GND, 5→**2IN+**, 6→**2IN-**, 7→**2OUT**, 8→VCC | 引脚名带通道前缀；6 脚 2IN- 为悬空种子缺陷 |
| `LED_RED` | KT-0603R | C2286 | `044668f4d8a64015bfbf32f95a0f5c4c` | **1→A, 2→K** | 红灯：1 阳极、2 阴极 |
| `LED_GREEN` | KT-0603G | C12624 | `17e44128d9844dfbbaa973c52676ba94` | **1→K, 2→A** | ⚠️ 绿灯与红灯引脚极性编号相反！ |
| `HDR_1X2` | PZ254V-11-02P | C492401 | `99b1039acd624894acb0c01cac9f07f5` | 1→1, 2→2 | 2.54mm 1×2 排针 |
| `HDR_1X4` | PZ254V-11-04P | C2691448 | `9b540f58c6ad4e26b03d1a299cfb1108` | 1→1, 2→2, 3→3, 4→4 | 2.54mm 1×4 排针 |

**对案例接线的直接影响**：

- `case01`：`U1.2`(VOUT) 与 `U1.4`(VOUT) 都接 `3V3`；`D1(KT-0603R)` 1→`LED1_A`、2→`GND`；`D2(KT-0603G)` **1→`GND`、2→`LED2_A`**（与蓝图文字描述 A=LED2_A、K=GND 逻辑一致，仅脚号互换）。
- `case02`：`D1(KT-0603R)` 1→`PWR_LED`、2→`GND`；`U2(ATTINY85-20SU)` 按上表 pinName 出题；`J1/J2` 使用 `PZ254V-11-02P / -04P`。
- `case03`：`D1(KT-0603R)` 1→`PWR_LED`、2→`GND`；`U3(LM393DR)` 6 脚名 `2IN-`、7 脚名 `2OUT`、3 脚名 `1IN+`、2 脚 `1IN-`、5 脚 `2IN+`。

---

## 6. 对 `golden_qa_v1.json` 与构建脚本的同步修订

### 6.1 题库转正修订（v0.1.0 草案 → v1.0.0 冻结）

| 项 | 草案写法 | 冻结 v1 写法（与实测 pinName 对齐） |
| --- | --- | --- |
| AMS1117 输出脚 | 「VOUT 引脚」笼统提问 | 明确「第 2、4 脚（均为 VOUT）」；`C1-Q03` expected_facts 改为 `["U1","VOUT","U1.2","U1.4","3V3"]` |
| NE555 控制脚 | 文中曾写 CTRL | 实测 pinName = **CONT**（`U2.5`），题库统一用 CONT |
| ATTINY85 引脚名 | PB5/RESET、PB0、PB2/SCL | **`PB5 (RESET)`、`PB0 (SDA)`、`PB2 (SCL)`**（括号与空格保留）；`C2-Q03/Q06/Q10` 已更新 |
| LM393 引脚名 | IN2-/IN1+/OUT2… | **`2IN-`（6 脚）、`1IN+`（3 脚）、`2OUT`（7 脚）、`1IN-`（2 脚）、`2IN+`（5 脚）、`1OUT`（1 脚）**；`C3-Q01/Q02/Q05/Q06/Q07/Q10` 已更新 |
| 每题工具调用 | 仅有 `expected_tools` 列表 | 每题新增结构化 **`expected_tool_calls: [{tool, arguments}]`** 示例（共 74 条调用样例），全部工具名已核实属于 `review_tools.py` 的 11 个确定性工具：`project_summary / find_net / pin_net / trace_pin / net_fanout / path_between / list_floating / cross_page_nets / power_tree / bom_attr / rule_checks`；参数名严格按 OpenAI Function Schema（`query` / `designator`+`pin` / `net_name` / `start`+`end`） |
| 统计 | 43 题 / 9 拒答 | 保持不变：43 题（14/14/15）、每案覆盖 9 类、每案 3 道拒答；`version: "1.0.0"` |

### 6.2 3 套构建脚本设计摘要（`build_scripts/build_case0X.js`）

- 统一结构：运行时回读引脚坐标（`getAllPinsByPrimitiveId`，按 `pinNumber` 索引）→ 引脚覆盖率自检（每个引脚必须被网络分配或列入 `EXPECTED_FLOATING`，否则报错）→ 规划正交路径 → **落笔前短路自检**（异网引脚落在线段上 / 异网端点落在线段上 / 异网共线重叠 三类检测，阈值 0.3）→ `SCH_PrimitiveWire.create(segments, netName)` 逐条创建 → 保存 + `waitForAllDocsConsistent`。
- 布线模型：单排宽间距布局（case01/02 步距 240，case03 步距 230；行 y=900）＋每网络独立底部布线通道 `laneY(i)=minPinY−130−40i` ＋左侧汇集列 `hubX(i)=minPinX−170−36i`；水平引脚向外逃逸（唯一 `ex` 列，奇偶偏移避让引脚网格），垂直引脚先沿外向逃逸再转到唯一 `ex`；同一网络所有路径汇聚于同一 hub 端点由编辑器合并为同组 WIRE。**若系统库符号引脚朝向与预期不同（横/竖/单列），布线器自适应处理**。
- 电源/地符号：`createNetFlag('Power'|'Ground', net, fx, fy, 0, false)` 放在该网络通道左端；其真实引脚坐标同样经 `getAllPinsByPrimitiveId` 回读后再连线，不假设在锚点。
- 多页（case02）：先回读当前原理图 `uuid` 与已有空白页 → 改名为 `Power` → `dmt_Schematic.createSchematicPage(schUuid)` 新建 2 页并 `modifySchematicPageName` 改名为 `MCU`/`Sensor` → 每页 `waitForReady` + 回读实际名称（客户端可能将英文名归一为小写）→ 逐页 `openDocument`→`activateDocument(tabId)`→`waitForDocumentReady(pageUuid)`→构建。
- 总线（case03）：`sch_PrimitiveBus.create('DATA[0:3]', [[x1,y1,x2,y2]])`；若返回空自动以 `DATA[0..3]` 降级重试并在返回值 `bus.golden_sync_note` 提示同步题库。总线放在最底通道之下、汇集列左侧空白区。
- 离线模拟：`evidence_msg0003/sim_builders.mjs` 用纯 JS Mock 编辑器 API 对三脚本做语法 + 引脚覆盖 + 布线自检执行（不触碰真实 EDA/磁盘）：
  - `build_case01.js`：11 器件 / 3 电源符号 / 32 条导线调用（115 线段）通过；
  - `build_case02.js`：3 页 / 14 器件 / 7 电源符号 / 51 条导线调用（184 线段）通过；
  - `build_case03.js`：17 器件 / 3 电源符号 / 54 条导线调用（187 线段）+ 总线 `DATA[0:3]` 通过。
  注：Mock 采用代表性 8 脚/4 脚/2 脚符号几何，真实系统库引脚几何可能略有差异；脚本内置自检会在真实运行前保护性抛错（不会带病画线），首次真实构建请领导留意返回摘要与日志。

---

## 7. 仍待实测确认项

| 编号 | 事项 | 触发时机 | 处理建议 |
| --- | --- | --- | --- |
| CAL-07 | 跨页/跨层合并与官方网表逐网络比对（`netLabelCrossPageConnection=true`、`netFlagCrossLayerConnection=true`） | case02 构建完成后 | 用 `netsight inspect` + 导出官方网表比对 `3V3/GND/I2C_SDA/I2C_SCL/UART_RX` 跨页成员及 `UART_TX/UART_TXD` 单端网络 |
| CAL-10 | 三案 DRC 预期基线（刻意缺陷导致非零违规） | 三案构建完成后 | `sch_Drc.check(true,false,true)` 详细结果归档 `cases/<case>/expected/drc.json` |
| 待确认 A | 总线名 `DATA[0:3]` 是否被 `sch_PrimitiveBus.create` 原样接受（而非归一为 `DATA[0..3]`） | case03 构建时 | 脚本已做降级重试并在返回值提示；若实际为 `DATA[0..3]`，同步 `golden_qa_v1.json` C3-Q12 |
| 待确认 B | 图页英文名大小写是否被客户端归一化（`Power`→`power` 等） | case02 构建时 | 脚本回读 `page_reports` 记录实际名；评测事实匹配已定义为大小写不敏感 |
| 待确认 C | `rule_checks` 对 case02/case03 的命中项与期望（见 `eval_scoring_spec.md` §6 预期规则基线） | 案例解析后 | 如发现漏报/误报，按预期基线调整规则或题库判分 |
