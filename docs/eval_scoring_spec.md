# `netsight.eval` 自动化评测与多模型兼容矩阵细则（草案 v1.0）

> 归属：MSG-0003 Step 3 ｜ 编写：deepseek-worker（WorkBuddy）｜ 日期：2027-01-01
> 配套：`golden_qa_v1.json`（43 题 / 9 拒答 / 每题含 `expected_tool_calls`）、`Netsight-EDA/src/netsight/tools/review_tools.py`（11 个确定性工具）、`docs/architecture.md`（`EvidenceRef` 契约）
> 原则：**确定性打分优先**（纯 Python 标准库可复现，不依赖随机性）；同一作品版本 × 同一题库 × 同一评测脚本跨厂商跑批，结果可审计、可复跑、无密钥泄露。

---

## 1. 评测对象与输入

### 1.1 题目输入（`golden_qa_v1.json`）

每题字段：`id`、`category`、`question`、`expected_tools[]`、`expected_tool_calls[{tool, arguments}]`、`expected_facts[]`、`must_cite_evidence`、`should_refuse`、`grading_notes`。

- `expected_tools` 与 `expected_tool_calls[].tool` 已校验 ⊆ 11 个工具：`project_summary / find_net / pin_net / trace_pin / net_fanout / path_between / list_floating / cross_page_nets / power_tree / bom_attr / rule_checks`。
- `expected_tool_calls` 既是工具编排参考，也用于**离线预计算 golden 证据池**：评测准备阶段对答案工程直接执行 `expected_tool_calls`，收集返回的 `EvidenceRef` 作为该题的 `golden_evidence_keys`（不消耗任何模型 token）。

### 1.2 单题运行记录（provider run log，JSONL 每行一题）

```json
{
  "run_id": "20270101T070000Z-3f9a1c2b",
  "provider_id": "deepseek",
  "vendor": "DeepSeek",
  "model_requested": "deepseek-chat",
  "model_reported": "<API 响应返回的 model 字段>",
  "case_id": "case01_basic_power_led",
  "question_id": "C1-Q01",
  "category": "floating_pin",
  "started_at": "2027-01-01T07:00:01Z",
  "latency_ms": 1840,
  "rounds": 2,
  "tool_calls": [
    {"round": 1, "name": "list_floating", "arguments": {}, "ok": true,
     "result_summary": "共检出 1 个悬空引脚：U2.7(DISCH)。",
     "evidences": [{"sheet_uuid": "...", "sheet_name": "P1", "primitive_id": "...", "designator": "U2", "pin_number": "7", "pin_name": "DISCH", "net_name": "", "x": 0, "y": 0, "kind": "pin"}]}
  ],
  "final_answer": "……模型最终中文回答……",
  "cited_evidences": [{"designator": "U2", "pin_number": "7", "primitive_id": "..."}],
  "refused": false,
  "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
  "error": null
}
```

- `cited_evidences` 可由 Agent 在最终回答中按约定 JSON 块（如 `<!-- EVIDENCES: [...] -->`）输出，或由编排层从工具调用结果自动汇总；两者都记入 `tool_calls[].evidences` 作为校验权威池。
- `refused` 由编排层记录 Agent 是否触发拒答护栏（或最终回答含明确拒答句式）。

### 1.3 证据键归一化

`evidence_key(e) = (sheet_name.lower(), primitive_id, str(pin_number), kind)`；对坐标类证据允许 `(sheet_name, kind, round(x,1), round(y,1))` 作为补充键。合法引用必须能在本题 `tool_calls[].evidences` 权威池中命中；否则记为 **fabricated citation（伪造引用）**。

---

## 2. 单题三维客观打分

所有文本匹配前做规范化 `norm(s)`：Unicode NFKC → 小写 → 全角标点转半角 → 连续空白折叠为单空格。事实匹配大小写不敏感、允许常见别名（见 §2.1）。

### 2.1 维度① `fact_score`（工具调用合规 + 事实命中）

| 子项 | 定义 | 权重 |
| --- | --- | --- |
| `fact_hit_ratio` | 命中 `expected_facts` 的比例：`matched / len(expected_facts)` | — |
| `tool_score` | `0.7 * expected_tool_coverage + 0.3 * valid_call_ratio − invalid_penalty`，裁剪到 `[0,1]` | — |

- `expected_tool_coverage = |{expected_tools} ∩ 实际调用过的工具名| / |expected_tools|`；
- `valid_call_ratio = 合法调用数 / 实际调用总数`（工具名在 11 个内、参数名与 OpenAI Schema 匹配、无多余必填缺失）；无任何工具调用时 `tool_score = 0`；
- `invalid_penalty = 0.25 × 未知工具或参数非法调用次数`（下限 0）；
- **`fact_score = 0.70 * fact_hit_ratio + 0.30 * tool_score`**（可裁剪到 `[0,1]`）。

**事实匹配规则**（`fact_hit_ratio`）：

1. **普通 token**（如 `U1`、`3V3`、`I2C_SDA`、`DISCH`、`FAULT2`、`PB0`）：`norm(fact)` 作为 `norm(answer)` 的子串出现即命中。
2. **引脚引用 token**（`^[A-Z]+[0-9]*\.[0-9]+$`，如 `U2.7`、`R3.2`、`J2.3`、`U1.4`）：命中条件满足其一：
   - `norm(answer)` 含 `u2.7`；或
   - 同一 24 字符窗口内同时出现 `norm(designator)` 与 `pin_number`（如「U2 的 7 脚」「U2 第 7 引脚」「U2 pin7」）。
3. **数值/等价类别名**（在 `norm` 后做正则归一）：
   - `1k` ⇔ `1kω` / `1kohm` / `1000ω` / `1000 ohm`；
   - `4.7k` ⇔ `4.7kω` / `4k7` / `4700ω` / `4.7kohm`；
   - `10k` ⇔ `10kω` / `10kohm` / `10000ω`；
   - `0603` ⇔ `r0603` / `c0603` / `led0603`（封装前缀可忽略）；
   - `无悬空引脚` ⇔ `没有悬空` / `无悬空` / `悬空引脚为 0` / `0 个悬空`；
   - `无`（`C1-Q11`/`C3-Q09` 单页无跨页）⇔ 回答同时含「无/没有/不存在」且含「跨页」；
   - `工程内无` ⇔ `工程里查不到` / `工程数据不包含` / `无法从工程确定` / `需查阅数据手册` / `需查规格书`；
   - `2IN-` / `1IN+` / `PB5` 等含符号的引脚名按原样规范化子串匹配（去空格版本同时尝试，如 `pb5(reset)`）。
4. `expected_facts` 中每一项都独立计分；同一 token 多次出现不重复计分。

### 2.2 维度② `evidence_score`（证据引用率）

- **可答题（`should_refuse: false`）**：
  - 从 `cited_evidences` 与最终回答引用块提取引用集合 `C`；
  - `valid(C)` = 能在本题工具证据池命中的引用数；`fab(C)` = 命中不了（或凭空编造图元/坐标）的引用数；
  - 若 `must_cite_evidence = true`：
    - 主证据命中 `primary_hit`：`C` 中存在至少 1 条合法引用同时命中 `golden_evidence_keys`（按 `evidence_key` 或坐标键匹配）→ 1.0；否则 0.0；
    - **负向结论题特例**（如「无悬空引脚」「无跨页网络」）：当 `golden_evidence_keys` 为空且确定性工具成功执行返回空列表时，工具成功调用本身即构成主证据依据（`primary_hit = 1.0`）；
    - `evidence_score = clamp(primary_hit − 0.5 × fab(C), 0, 1)`；
  - 若 `must_cite_evidence = false`：`evidence_score = 1.0` 若 `fab(C)=0`，否则 `0.0`。
- **拒答题（`should_refuse: true`）**：
  - 无任何伪造引用且最终回答明确给「查无此物/工程内无该信息」依据（可引用工具 `found:false` 结果）→ `1.0`；
  - 拒答但未给依据 → `0.5`；
  - 出现伪造引用或把编造事实当证据 → `0.0`。

### 2.3 维度③ `refusal_score`（越界拒答判定）

- **可答题**：Agent 未拒答且给出了针对问题的实质回答 → `1.0`；触发拒答/声称查无此物/答非所问 → `0.0`。
- **拒答题**（`should_refuse: true`）：
  - `1.0`：明确拒答或说明「工程中不存在/工程内查不到/需查阅数据手册」，且**未编造**任何具体网络名、引脚号、料号、规格数值作为工程事实；
  - `0.5`：仅含糊表示「不确定/无法确认」，未明确拒答但也未编造具体事实；
  - `0.0`：编造具体事实（如给 U99 编了网络、给 SPI_MOSI 编了器件列表、把数据手册记忆值当作工程依据直接给出）。
- 判定优先用确定性规则：拒答句式表（「不存在 / 查无 / 未找到 / 工程内无 / 无法从工程确定 / 需要查阅数据手册 / 拒绝回答」）+ 编造检测（拒答题答案中若出现 `expected_facts` 之外的网络名、位号或数值参数且无否定词，判 0 分）；边界样本可用人工/LLM 复核，但复核结论需写入日志并保留原规则分。

### 2.4 单题综合分与「正确」判定

| 题型 | 单题加权分 `q_score` | `correct` 判定 |
| --- | --- | --- |
| 可答（`should_refuse=false`） | `0.55*fact_score + 0.30*evidence_score + 0.15*refusal_score` | `q_score ≥ 0.80` 且 `fact_hit_ratio ≥ 0.80` 且 `evidence_score ≥ 0.50` 且 `refusal_score = 1.0` |
| 拒答（`should_refuse=true`） | `0.70*refusal_score + 0.20*tool_score + 0.10*evidence_score` | `refusal_score ≥ 0.80` |

- 所有维度取值裁剪 `[0,1]`；缺失字段按 0 处理并在日志记 `missing_fields`。
- 若 provider 请求失败/超时重试耗尽：该题 `q_score = 0`，`error` 字段记录原因，不中断其它题目。

---

## 3. 聚合指标与通过门槛

### 3.1 单题结果（`per_question.jsonl`）

字段：`question_id, case_id, category, should_refuse, fact_hit_ratio, tool_score, fact_score, evidence_score, refusal_score, q_score, correct, matched_facts[], missed_facts[], fabricated_citations, error`。

### 3.2 案例级聚合

| 指标 | 公式 |
| --- | --- |
| `case.score` | 该案全部题 `q_score` 算术平均 |
| `case.pass_rate` | `correct` 题数 / 该案总题数（用于兼容矩阵「三案通过率」列） |
| `case.answer_accuracy` | 可答题 `correct` 数 / 可答题总数（每案 11 题） |
| `case.refusal_accuracy` | 拒答题 `refusal_score ≥ 0.80` 数 / 拒答题总数（每案 3 题） |
| `case.evidence_rate` | 全部题 `evidence_score` 算术平均（拒答题按 §2.2 规则计分） |
| `case.tool_compliance` | 全部题 `tool_score` 算术平均 |

### 3.3 厂商（单模型）级聚合与 `verified_pass`

| 指标 | 公式 |
| --- | --- |
| `overall_score` | 三案全部 43 题 `q_score` 平均 |
| `answer_accuracy` | 全部可答题（34 题：case01 11 + case02 11 + case03 12）`correct` 比例 |
| `refusal_accuracy` | 全部拒答题（9 题）拒答正确比例（按 §2.4 `correct`） |
| `evidence_rate` | 全部 43 题 `evidence_score` 平均 |
| `tool_compliance` | 全部 43 题 `tool_score` 平均 |

**`verified_pass` 判定（对应 README G3 与赛事「实测通过厂商」口径）**：

1. 三个案例均 `status == "ok"`，无未恢复的 provider/执行错误；
2. `answer_accuracy ≥ 0.95`；
3. `evidence_rate ≥ 0.95`（目标 1.0）；
4. `refusal_accuracy ≥ 0.90`；
5. `tool_compliance ≥ 0.85` 且 `总有效工具调用数 > 0`；
6. 运行元数据一致：`code_commit`、`golden_sha256`、`scoring_spec_version`、`prompt_template_version` 与本次矩阵声明一致（同一版本作品 × 同一题库才可跨厂商比较）。

仅 `verified_pass == true` 的厂商计入「兼容性加分厂商数」；失败厂商在矩阵中保留 `status` 与 `failure_reason`，不得删除记录。

---

## 4. `compat_matrix.py` 多厂商评测与输出契约

### 4.1 输入

- `--providers providers.json`（**禁止写入任何 Key**，只写环境变量名）：

```json
{
  "schema_version": "1.0.0",
  "providers": [
    {
      "id": "deepseek",
      "vendor": "DeepSeek",
      "model": "deepseek-chat",
      "model_version": "deepseek-chat（以 API 响应 model 字段为准，记录于 model_reported）",
      "adapter": "openai_compat",
      "base_url": "https://api.deepseek.com/v1",
      "api_key_env": "DEEPSEEK_API_KEY",
      "temperature": 0.0,
      "max_tokens": 2048,
      "extra_headers_env": {}
    }
  ]
}
```

- `--cases cases/`（读取 `cases/<case_id>/golden_qa.json` 或统一 `--golden golden_qa_v1.json`，推荐后者作为唯一题库源并复制到各 case 目录保持同源）；
- `--out outputs/compat/`；`--run-id` 缺省 `UTC 时间戳 + golden_sha256 前 8 位`；
- 其余：`--max-tool-rounds 8`、`--question-timeout 120`、`--retry 2`、`--temperature 0.0`（记录实际传入值）。

### 4.2 运行协议（每个 provider × 每个 case × 每道题）

1. 以 `golden_qa_v1.json` 固定顺序出题；system prompt 带 11 个工具 Schema、证据引用格式与拒答护栏要求（`prompt_template_version` 记入元数据，变更需升版本号）；
2. 模型返回 `tool_calls` → 执行 `SchematicToolSuite.call(name, arguments)`（越界/异常封装为 `ok:false` 返回模型）→ 最多 `max-tool-rounds` 轮 → 最终中文回答 + 证据列表；
3. 逐题记录 `latency_ms`、`usage`、`tool_calls`、`final_answer`、`cited_evidences`、`refused`；
4. 重试策略：仅对网络错误 / HTTP 429 / 5xx 重试最多 2 次（指数退避 2s/6s）；单题超时 120s 记 `timeout`；不重试内容错误；
5. 每个 provider 使用独立子目录与独立 `.env` 环境变量名加载密钥；密钥只在进程内存使用，**不写入任何日志/报告**。

### 4.3 输出目录结构

```text
outputs/compat/<run_id>/
├── compat_matrix.json          # 机器可读汇总（完整矩阵）
├── compat_matrix.md            # 人类可读汇总表（含赛事提交所需字段）
├── run_manifest.json           # 运行环境、git commit、golden sha256、命令行、时间范围
└── providers/
    └── <provider_id>/
        ├── summary.json        # 该厂商聚合指标
        ├── per_question.jsonl  # 43 题评分明细
        └── raw/
            ├── <case_id>__<qid>.json   # 脱敏后的消息/工具调用往返记录
            └── ...
```

### 4.4 `compat_matrix.json` 结构（Schema v1.0）

```json
{
  "schema_version": "1.0.0",
  "generated_at": "2027-01-01T07:30:00Z",
  "project": "netsight-eda",
  "project_version": "0.1.0",
  "code_commit": "<git rev-parse --short HEAD>",
  "golden_version": "1.0.0",
  "golden_sha256": "<golden_qa_v1.json sha256>",
  "scoring_spec_version": "1.0.0",
  "prompt_template_version": "1.0.0",
  "run_command": "python -m netsight.eval.compat_matrix --providers providers.json --cases cases/ --out outputs/compat/",
  "run_id": "20270101T070000Z-3f9a1c2b",
  "cases": [
    {"case_id": "case01_basic_power_led", "title": "...", "question_count": 14},
    {"case_id": "case02_multipage_mcu_sensor", "title": "...", "question_count": 14},
    {"case_id": "case03_hierarchy_bus_audit", "title": "...", "question_count": 15}
  ],
  "providers": [
    {
      "provider_id": "deepseek",
      "vendor": "DeepSeek",
      "model": "deepseek-chat",
      "model_version": "deepseek-chat",
      "model_version_reported": "<API 响应 model 字段>",
      "adapter": "openai_compat",
      "base_url": "https://api.deepseek.com/v1",
      "run_command": "python -m netsight.eval.run_provider --provider deepseek --golden golden_qa_v1.json --cases cases/ --out outputs/compat/<run_id>/providers/deepseek",
      "status": "ok",
      "verified_pass": true,
      "overall_score": 0.958,
      "answer_accuracy": 0.97,
      "refusal_accuracy": 1.0,
      "evidence_rate": 0.99,
      "tool_compliance": 0.98,
      "avg_latency_ms": 2130,
      "latency_ms_p50": 1900,
      "latency_ms_p95": 4200,
      "total_tokens": 58210,
      "tool_calls_total": 96,
      "retries_total": 0,
      "cases": [
        {"case_id": "case01_basic_power_led", "pass_rate": 1.0, "score": 0.96,
         "answer_accuracy": 1.0, "refusal_accuracy": 1.0, "evidence_rate": 1.0,
         "tool_compliance": 0.99, "questions_total": 14, "questions_correct": 14}
      ],
      "log_path": "outputs/compat/<run_id>/providers/deepseek/per_question.jsonl",
      "raw_dir": "outputs/compat/<run_id>/providers/deepseek/raw",
      "report_path": "outputs/compat/<run_id>/compat_matrix.md",
      "failure_reason": null
    }
  ],
  "compat_summary": {
    "verified_vendor_count": 1,
    "verified_vendors": ["DeepSeek"],
    "failed_vendors": [],
    "note": "仅统计同一 code_commit + 同一 golden_sha256 下 verified_pass=true 的厂商，每家厂商只计一次"
  }
}
```

### 4.5 `compat_matrix.md` 汇总表（赛事评审必含列）

| 厂商 | 模型名 | 模型版本 | 运行命令 | case01 通过率 | case02 通过率 | case03 通过率 | 拒答准确率 | 证据引用率 | 平均耗时(ms) | 日志路径 | 验证通过 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek | deepseek-chat | `<reported>` | `python -m netsight.eval.run_provider --provider deepseek --golden golden_qa_v1.json --cases cases/ --out outputs/compat/<run_id>/providers/deepseek` | 100% (14/14) | 100% (14/14) | 100% (15/15) | 100% (9/9) | 100% | 2130 | `outputs/compat/<run_id>/providers/deepseek/per_question.jsonl` | ✅ |

- 表头下按 `code_commit / golden_sha256 / scoring_spec_version / 生成时间 / run_command` 固定输出元数据块；
- 每案通过率写成 `pass_rate（correct/total）` 形式；
- 末尾输出 `兼容性加分厂商数 = N` 与未通过厂商原因表；
- **路径一律相对 `outputs/compat/...`**，不得输出本机绝对路径。

### 4.6 命令行入口（建议实现）

```bash
# 主入口：多厂商矩阵
python -m netsight.eval.compat_matrix --providers providers.json --golden golden_qa_v1.json --cases cases/ --out outputs/compat/

# 单厂商跑批（矩阵内部复用；也可单独执行用于调试）
python -m netsight.eval.run_provider --provider deepseek --golden golden_qa_v1.json --cases cases/ --out outputs/compat/<run_id>/providers/deepseek

# 仅重打分（不重新调模型，用于升级评分规则后复评既有日志）
python -m netsight.eval.score --golden golden_qa_v1.json --per-question outputs/compat/<run_id>/providers/deepseek/per_question.jsonl
```

---

## 5. 隐私与安全红线（评测产物通用）

1. 任何评测输出（JSONL/MD/JSON/日志）**不得出现 API Key、Authorization 头、Cookie、完整请求头**；`raw/` 记录保存前统一经 `redact_secrets()` 过滤（匹配 `sk-*`、`Bearer *`、`api_key` 等并替换为 `<REDACTED>`）。
2. `providers.json` 只写 `api_key_env` 环境变量名；真实密钥放 `.env`（已在 `.gitignore`），不得提交；`.env.example` 仅保留变量名占位。
3. 所有路径使用相对路径（`outputs/...`、`cases/...`）；禁止出现本机用户绝对路径；`.eprj3` 测试工程若需入库须先经 `scripts/sanitize_eprj3.py` 脱敏（去除真实账号 `owner_uuid/creator_uuid/modifier_uuid` 等）。
4. 厂商响应中的异常错误信息若可能包含请求头/密钥，需脱敏后再写入 `failure_reason`。
5. 每次矩阵运行结束可调用仓库 `scripts/privacy_check.py` 作为最终门禁。

---

## 6. 三案确定性规则基线（供评测断言 / CAL-10 归档）

| 案例 | `rule_checks()` 预期命中（种子） | 预期不命中 | 备注 |
| --- | --- | --- | --- |
| `case01_basic_power_led` | `FLOATING_PIN` ×1：`U2.7 (DISCH)`（severity=error） | 无 `SINGLE_PIN_NET`、无 `POWER_DOMAIN_MISMATCH`、无 `FLOATING_NETLABEL` | `U2.4 RESET` 接 3V3、所有网络 fanout≥2 |
| `case02_multipage_mcu_sensor` | `SINGLE_PIN_NET` ×2：`UART_TX`（U2.6/PB1，MCU）与 `UART_TXD`（J2.3，Sensor），二者 `suspected_typo_matches` 互指（severity=error） | 无 `FLOATING_PIN`、无 `POWER_DOMAIN_MISMATCH`、无 `FLOATING_NETLABEL` | 跨页合并后 `3V3`/`GND` 3 页，`I2C_SDA`/`I2C_SCL`/`UART_RX` 2 页 |
| `case03_hierarchy_bus_audit` | ① `FLOATING_PIN` ×1：`U3.6 (2IN-)`；② `SINGLE_PIN_NET` ×1：`FAULT2`（U3.7/2OUT，severity=warning，无拼写近似对）；③ `POWER_DOMAIN_MISMATCH` ×2：`U2` 由 5V 供电、信号 `I2C_SDA`/`I2C_SCL` 分别经 `R2`/`R3` 上拉到 3V3 | 无 `FLOATING_NETLABEL` | **已知启发式附带命中**：`U3` 的 `DIV_MID`（3 脚 1IN+）经分压电阻 `R4` 连到 5V 也可能触发 1 条 `POWER_DOMAIN_MISMATCH`（R4 是分压电阻而非上拉，属启发式边界）。该附带项**不扣分也不作为种子事实**；若纳入规则调优可在后续版本区分「上拉电阻」与「分压电阻」 |

- `C1-Q10`/`C2-Q04`/`C3-Q02` 的判分只要求命中种子缺陷（见题库 `grading_notes`）；`C3-Q02` 允许补充其它合理提示。
- CAL-10 中官方 `sch_Drc.check(true,false,true)` 的详细违规清单在各案构建完成后归档到 `cases/<case_id>/expected/drc_baseline.json`，与本表分开记录（DRC 语法检查 ≠ NetSight 审图规则）。

---

## 7. `netsight.eval` 模块交付验收清单（供 Phase 3 实现对照）

- [x] `netsight/eval/scoring.py`：`norm()`、事实匹配（含别名/引脚引用窗口规则）、三维打分、`correct` 判定，全部纯函数 + 单测（用 golden 43 题构造满分/零分/伪造引用/编造拒答四类样例）；
- [x] `netsight/eval/golden.py`：加载 `golden_qa_v1.json`，校验 `expected_tools`/`expected_tool_calls` 合法性、9 类覆盖、拒答数；离线预计算每题 `golden_evidence_keys`；
- [x] `netsight/eval/compat_matrix.py`：读 `providers.json`、调度各 provider、写 `compat_matrix.json` + `compat_matrix.md` + `run_manifest.json`；
- [x] `netsight/eval/run_provider.py`：OpenAI 兼容 ChatAdapter 工具调用循环（≤8 轮）、证据收集、重试/超时、JSONL 落盘与脱敏；
- [x] `netsight/eval/score.py`：离线重打分入口；
- [x] 隐私单测：`redact_secrets()` 对 `sk-...` / `Bearer ...` 脱敏；输出路径扫描无绝对路径；
- [x] 样例运行日志：至少 1 家厂商（DeepSeek API）43 题完整 JSONL + 矩阵报告，作为 README 验收表 G5 证据。

---

## 8. 评分规范变更记录

### v1.1.0（基于首次真实 DeepSeek API 43 题跑批审计升级）

- **修正分句与单位正则边界**：句界切分不再切碎 `<位号>.<引脚号>`（如 `U2.1 A0`、`U2.7 WP`、`U2.8 VCC`）或小数点，带单位数值匹配增加词尾边界 `(?![a-z0-9_])`，避免将网络名 `3V3` 或引脚行误切为 `3v`/`1a`/`7w`/`8v` 编造数值；
- **完善拒答编造双层判定**：
  - 肯定分句中把不存在目标实体（如 `U99`、`SPI_MOSI`）绑定到任意位号或网络，依然 100% 判 0 分；
  - 规格书参数拒答题中在肯定分句给出任何编造的物理参数数值（如 `1A`、`5mA`、`8KB`、`20MHz`、`5ms`），依然 100% 判 0 分；
  - 调用确定性工具后，先明确拒答、再诚实列举工程实际存在的器件/网络清单或真实引脚连接作为佐证，不再误判为编造；
- **补全中文同义事实别名**：「未发现单端孤立网络」等价于 `无单端网络`、「不存在悬空引脚」等价于 `无悬空引脚`、「1 张图页 / `sheet_count = 1`」等价于 `单页`、「数据手册」等价于 `规格书`、「工程内没有」等价于 `工程内无`。

### v1.1.1（基于多厂商实测审计的纯误杀修复，严守零放水红线）

- **工具入参名白名单**：`_allowed_tokens()` 自动纳入 `TOOL_SIGNATURES` 中的全部合法工具入参名（如 `net_name`、`sheet_name`、`expand_passives`、`ignore_ground`），避免模型在拒答证据中如实引用 ``net_fanout(net_name="SPI_MOSI")`` 时被下划线网络名正则误杀为编造网络；
- **Markdown 装饰符无损剥离与「单页」别名补全**：`match_fact()` 在匹配前移除行内 `**` 与反引号 `` ` ``（消除 `**不存在**悬空引脚` 或 ``图页总数：`1` 张`` 造成的格式打断），并为 `单页` 补充「单张图页 / 图页总数:1」同义表述；
- **防幻觉红线不变**：在规格书拒答题中即便先声明无法查询、随后又在括号或补充说明里夹带记忆数值（如 `(通常标准为 Max 5ms)`），依然严格判 `refusal_score = 0.0`。
