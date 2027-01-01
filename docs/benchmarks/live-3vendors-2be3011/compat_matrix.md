# NetSight 图鉴 — 多模型兼容性评测矩阵

- **项目**：`netsight-eda` v0.1.0
- **code_commit**：`2be3011`
- **golden_version / sha256**：`1.0.0` / `cf0461f4be326bb17c8407b07388bff73de19403542c2f9c055ac01a4d359baf`
- **scoring_spec_version / prompt_template_version**：`1.1.1` / `1.1.0`
- **生成时间**：2027-01-01T12:38:21Z
- **运行模式**：`live`
- **运行命令**：`python -m netsight.eval.compat_matrix --providers providers.3vendors.example.json --golden cases/golden_qa_v1.json --cases cases --out outputs/compat --run-id live-3vendors-2be3011 --display-prefix docs/benchmarks/live-3vendors-2be3011`

## 1. 兼容矩阵汇总

| 厂商 | 模型名 | 模型版本 | 运行命令 | case01 通过率 | case02 通过率 | case03 通过率 | 拒答准确率 | 证据引用率 | 平均耗时(ms) | 日志路径 | 验证通过 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek | `deepseek-chat` | `deepseek-flash` | `python -m netsight.eval.run_provider --provider deepseek --golden cases/golden_qa_v1.json --cases cases --out docs/benchmarks/live-3vendors-2be3011/providers/deepseek` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 4123 | `docs/benchmarks/live-3vendors-2be3011/providers/deepseek/per_question.jsonl` | ✅ |
| Google Gemini | `gemini-4-hydrogen` | `gemini-4-hydrogen` | `python -m netsight.eval.run_provider --provider gemini --golden cases/golden_qa_v1.json --cases cases --out docs/benchmarks/live-3vendors-2be3011/providers/gemini` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 7195 | `docs/benchmarks/live-3vendors-2be3011/providers/gemini/per_question.jsonl` | ✅ |
| 月之暗面 Kimi | `kimi-k3.2-flash` | `kimi-k3.2-flash` | `python -m netsight.eval.run_provider --provider moonshot --golden cases/golden_qa_v1.json --cases cases --out docs/benchmarks/live-3vendors-2be3011/providers/moonshot` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 22552 | `docs/benchmarks/live-3vendors-2be3011/providers/moonshot/per_question.jsonl` | ✅ |

## 2. 分案指标明细

| 厂商 | 模型 | 案例 | 得分 | 通过率 | 可答准确率 | 拒答准确率 | 证据引用率 | 工具合规 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek | `deepseek-chat` | `case01_basic_power_led` | 0.9876 | 100% (14/14) | 100% (11/11) | 100% (3/3) | 100% | 0.9250 |
| DeepSeek | `deepseek-chat` | `case02_multipage_mcu_sensor` | 0.9808 | 100% (14/14) | 100% (11/11) | 100% (3/3) | 100% | 0.9167 |
| DeepSeek | `deepseek-chat` | `case03_hierarchy_bus_audit` | 0.9816 | 100% (15/15) | 100% (12/12) | 100% (3/3) | 100% | 0.9144 |
| Google Gemini | `gemini-4-hydrogen` | `case01_basic_power_led` | 0.9959 | 100% (14/14) | 100% (11/11) | 100% (3/3) | 100% | 0.9750 |
| Google Gemini | `gemini-4-hydrogen` | `case02_multipage_mcu_sensor` | 0.9784 | 100% (14/14) | 100% (11/11) | 100% (3/3) | 100% | 0.9500 |
| Google Gemini | `gemini-4-hydrogen` | `case03_hierarchy_bus_audit` | 0.9974 | 100% (15/15) | 100% (12/12) | 100% (3/3) | 100% | 0.9844 |
| 月之暗面 Kimi | `kimi-k3.2-flash` | `case01_basic_power_led` | 0.9876 | 100% (14/14) | 100% (11/11) | 100% (3/3) | 100% | 0.9250 |
| 月之暗面 Kimi | `kimi-k3.2-flash` | `case02_multipage_mcu_sensor` | 0.9735 | 100% (14/14) | 100% (11/11) | 100% (3/3) | 100% | 0.8833 |
| 月之暗面 Kimi | `kimi-k3.2-flash` | `case03_hierarchy_bus_audit` | 0.9936 | 100% (15/15) | 100% (12/12) | 100% (3/3) | 100% | 0.9611 |

## 3. 未通过厂商

无。

## 4. 兼容性加分厂商数

**兼容性加分厂商数 = 3**（通过厂商：DeepSeek, Google Gemini, 月之暗面 Kimi）

> 仅统计同一 code_commit + 同一 golden_sha256 下 verified_pass=true 的厂商，每家厂商只计一次
