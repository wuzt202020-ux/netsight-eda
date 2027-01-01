# NetSight 图鉴 — 多模型兼容性评测矩阵

- **项目**：`netsight-eda` v0.1.0
- **code_commit**：`c3b59cf`
- **golden_version / sha256**：`1.0.0` / `cf0461f4be326bb17c8407b07388bff73de19403542c2f9c055ac01a4d359baf`
- **scoring_spec_version / prompt_template_version**：`1.1.0` / `1.1.0`
- **生成时间**：2027-01-01T11:41:55Z
- **运行模式**：`live`
- **运行命令**：`python -m netsight.eval.compat_matrix --providers providers.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat --run-id live-deepseek-c3b59cf --display-prefix docs/benchmarks/live-deepseek-c3b59cf`

## 1. 兼容矩阵汇总

| 厂商 | 模型名 | 模型版本 | 运行命令 | case01 通过率 | case02 通过率 | case03 通过率 | 拒答准确率 | 证据引用率 | 平均耗时(ms) | 日志路径 | 验证通过 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek | `deepseek-chat` | `deepseek-flash` | `python -m netsight.eval.run_provider --provider deepseek --golden cases/golden_qa_v1.json --cases cases --out docs/benchmarks/live-deepseek-c3b59cf/providers/deepseek` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 3993 | `docs/benchmarks/live-deepseek-c3b59cf/providers/deepseek/per_question.jsonl` | ✅ |

## 2. 分案指标明细

| 厂商 | 模型 | 案例 | 得分 | 通过率 | 可答准确率 | 拒答准确率 | 证据引用率 | 工具合规 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek | `deepseek-chat` | `case01_basic_power_led` | 0.9959 | 100% (14/14) | 100% (11/11) | 100% (3/3) | 100% | 0.9750 |
| DeepSeek | `deepseek-chat` | `case02_multipage_mcu_sensor` | 0.9796 | 100% (14/14) | 100% (11/11) | 100% (3/3) | 100% | 0.9333 |
| DeepSeek | `deepseek-chat` | `case03_hierarchy_bus_audit` | 0.9790 | 100% (15/15) | 100% (12/12) | 100% (3/3) | 100% | 0.9144 |

## 3. 未通过厂商

无。

## 4. 兼容性加分厂商数

**兼容性加分厂商数 = 1**（通过厂商：DeepSeek）

> 仅统计同一 code_commit + 同一 golden_sha256 下 verified_pass=true 的厂商，每家厂商只计一次
