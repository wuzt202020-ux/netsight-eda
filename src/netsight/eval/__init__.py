"""NetSight 图鉴自动评测与多厂商兼容矩阵模块（纯 Python 标准库）。

模块组成：
- `golden`：加载/校验 golden_qa_v1.json 与 SHA-256，离线预计算每题 golden 证据键；
- `scoring`：确定性三维打分（fact / evidence / refusal）与案例级、厂商级聚合；
- `run_provider`：单厂商 43 题跑批（复用 OpenAICompatAdapter + SchematicReviewAgent，支持 --mock）；
- `compat_matrix`：多厂商矩阵调度，输出 compat_matrix.json/.md 与 run_manifest.json；
- `score`：对已有 per_question.jsonl 离线重打分。
"""

from .golden import (
    GoldenCase,
    GoldenError,
    GoldenQuestion,
    GoldenSet,
    attach_golden_evidence,
    discover_case_projects,
    load_case_goldens,
    load_golden,
    sha256_file,
    validate_golden,
)
from .scoring import (
    SCORING_SPEC_VERSION,
    VALID_TOOL_NAMES,
    aggregate_case,
    aggregate_provider,
    match_expected_facts,
    match_fact,
    norm,
    redact_obj,
    score_question,
)

__all__ = [
    "GoldenCase",
    "GoldenError",
    "GoldenQuestion",
    "GoldenSet",
    "SCORING_SPEC_VERSION",
    "VALID_TOOL_NAMES",
    "aggregate_case",
    "aggregate_provider",
    "attach_golden_evidence",
    "discover_case_projects",
    "load_case_goldens",
    "load_golden",
    "match_expected_facts",
    "match_fact",
    "norm",
    "redact_obj",
    "score_question",
    "sha256_file",
    "validate_golden",
]
