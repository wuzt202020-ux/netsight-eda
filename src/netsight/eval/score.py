"""离线重打分入口：对已有 per_question.jsonl 按当前评分规则重新计算指标（不重新调用模型）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from netsight.agent.chat_adapter import redact_secrets

from .golden import GoldenError, attach_golden_evidence, discover_case_projects, load_golden
from .scoring import SCORING_SPEC_VERSION, rescore_records


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path).expanduser()
    if not p.is_file():
        raise GoldenError(f"per_question.jsonl 不存在: {p}")
    records: list[dict[str, Any]] = []
    for lineno, raw in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise GoldenError(f"per_question.jsonl 第 {lineno} 行 JSON 解析失败: {exc}") from None
        if isinstance(obj, dict):
            records.append(obj)
    return records


def rescore_file(
    *,
    golden_path: str | Path,
    per_question_path: str | Path,
    cases_dir: str | Path | None = None,
    expected_sha256: str | None = None,
    out_path: str | Path | None = None,
) -> dict[str, Any]:
    golden = load_golden(golden_path, expected_sha256=expected_sha256 or None)
    cdir = cases_dir
    if cdir is None:
        candidate = Path(golden_path).expanduser().parent
        if discover_case_projects(candidate):
            cdir = candidate
    if cdir is not None and discover_case_projects(cdir):
        attach_golden_evidence(golden, cdir, strict=False)
    records = load_jsonl(per_question_path)
    by_id = golden.questions_by_id()
    matched = [r for r in records if str(r.get("question_id") or "") in by_id]
    errors = [r for r in matched if r.get("error")]
    status = "ok" if matched and not errors and len(matched) == golden.total_questions else "partial"
    agg = rescore_records(
        by_id,
        matched,
        case_order=golden.case_ids,
        status=status,
        metadata_consistent=True,
        failure_reason="; ".join(str(r.get("error")) for r in errors[:3]) if errors else None,
    )
    first = matched[0] if matched else {}
    summary: dict[str, Any] = {
        "mode": "offline_rescore",
        "scoring_spec_version": SCORING_SPEC_VERSION,
        "golden_version": golden.version,
        "golden_sha256": golden.sha256,
        "provider_id": first.get("provider_id", ""),
        "vendor": first.get("vendor", ""),
        "model": first.get("model_requested", ""),
        "model_reported": first.get("model_reported", ""),
        "records_total": len(records),
        "records_scored": len(matched),
        "status": status,
        "overall_score": agg["overall_score"],
        "answer_accuracy": agg["answer_accuracy"],
        "refusal_accuracy": agg["refusal_accuracy"],
        "evidence_rate": agg["evidence_rate"],
        "tool_compliance": agg["tool_compliance"],
        "questions_total": agg["questions_total"],
        "questions_correct": agg["questions_correct"],
        "answerable_total": agg["answerable_total"],
        "answerable_correct": agg["answerable_correct"],
        "refusal_total": agg["refusal_total"],
        "refusal_correct": agg["refusal_correct"],
        "cases": agg["cases"],
        "verified_pass": agg["verified_pass"],
        "gate_checks": agg["gate_checks"],
        "failure_reasons": agg["failure_reasons"],
        "avg_latency_ms": agg["avg_latency_ms"],
        "latency_ms_p50": agg["latency_ms_p50"],
        "latency_ms_p95": agg["latency_ms_p95"],
    }
    if out_path:
        detailed = dict(summary)
        detailed["results"] = agg["results"]
        outp = Path(out_path).expanduser()
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(detailed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m netsight.eval.score",
        description="NetSight 图鉴：对已有 per_question.jsonl 进行离线重打分（不调用模型）",
    )
    parser.add_argument("--golden", default="cases/golden_qa_v1.json", help="统一题库 golden_qa_v1.json 路径")
    parser.add_argument("--per-question", required=True, help="已有 per_question.jsonl 路径")
    parser.add_argument("--cases", default="", help="可选：案例根目录（用于离线预计算 golden 证据键）")
    parser.add_argument("--out", default="", help="可选：输出详细重打分 JSON 路径")
    parser.add_argument("--golden-sha256", default="", help="可选：校验题库 SHA-256")
    args = parser.parse_args(argv)
    try:
        summary = rescore_file(
            golden_path=args.golden,
            per_question_path=args.per_question,
            cases_dir=args.cases or None,
            expected_sha256=args.golden_sha256 or None,
            out_path=args.out or None,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": redact_secrets(str(exc))}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
