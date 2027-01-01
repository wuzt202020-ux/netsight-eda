# 参赛测试案例集（Cases）

为满足赛事「**至少 3 个异构、可运行、可复现测试案例**」硬要求，本目录已入库 **3 套真实由嘉立创EDA专业版 V4.1.148 生成并完成脱敏清洗的 `.eprj3` 工程**、43 道黄金审图题库与官方网表/DRC 基线：

```text
cases/
├── golden_qa_v1.json              # 43 道冻结黄金审图问答题库（9 类题型全覆盖 + 9 道越界拒答题 + 74 条黄金工具调用）
├── test_cases_blueprint.md        # 3 套测试工程完整拓扑蓝图与种子缺陷说明
├── case01_basic_power_led/        # Case 1：单页 11 器件 / 8 网络（种子缺陷：U2.7 DISCH 悬空）
├── case02_multipage_mcu_sensor/   # Case 2：3 页 14 器件 / 10 网络（跨页合并 + 种子缺陷：UART_TX vs UART_TXD 拼写失配）
└── case03_hierarchy_bus_audit/    # Case 3：单页 17 器件 / 14 网络 + DATA[0:3] 总线（电源域交叉 + 悬空 + 单端网络）
```

每个案例目录均包含：
- `project/`：脱敏后的完整 `.eprj3` 嘉立创 EDA 工程（可直接被嘉立创EDA专业版打开，也可被 `netsight` 离线解析）
- `golden_qa.json`：该案专属的 14~15 道黄金审图问答题（含 3 道越界拒答）
- `expected/expected_summary.json`：确定性图谱引擎预期摘要
- `expected/expected_rules.json`：确定性规则检查预期命中基线（0 误报）
- `expected/drc_baseline.json` 与 `expected/official_netlist.net`：嘉立创 EDA 官方 DRC 与网表导出基线

## 快速复现验收命令

```powershell
$env:PYTHONPATH = "src"
# 1. 运行全部 3 套真实案例 + 74 条黄金工具调用回归测试
python -m unittest discover -s tests -v

# 2. 对任意案例执行离线审图与规则体检
python -m netsight inspect cases/case03_hierarchy_bus_audit/project --rules

# 3. 联动运行中的嘉立创EDA画布高亮选中、打红圈指示标记并截图
python -m netsight locate cases/case01_basic_power_led/project --tool list_floating --screenshot outputs/case01_floating.png
```
