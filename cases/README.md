# 参赛测试案例规划（Cases）

为满足赛事「**至少 3 个异构、可运行、可复现测试案例**」硬要求，本目录按统一规范存放测试工程、黄金审图问答集与预期输出：

```text
cases/
├── case01_basic_power_led/        # Case 1：单页经典供电/LED驱动基础电路（含故意设计的悬空引脚与明确限流路径）
├── case02_multipage_mcu_sensor/   # Case 2：多页 MCU + 外设传感板（跨页网络标签、多电源域、I2C上拉、复位网络）
└── case03_hierarchy_bus_audit/    # Case 3：层次端口 / 总线 + 隐性设计缺陷与越界拒答进阶案例
```

每个案例目录在交付时均包含：
- `project/`：完整 `.eprj3` 嘉立创 EDA 工程（或一键确定性构建脚本）
- `golden_qa.json`：≥10 道标准审图问答题（含标准答案断言与越界拒答题）
- `expected_summary.json`：确定性图谱引擎预期输出的网表/器件/悬空摘要
- `run_case.ps1` / `run_case.py`：一键复现脚本与参考运行日志
