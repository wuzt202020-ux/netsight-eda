"""单厂商 43 题批量评测执行器（复用 OpenAICompatAdapter 与 SchematicReviewAgent）。

支持真实 OpenAI 兼容厂商调用与 `--mock` 确定性本地模拟跑批（基于每题 expected_tool_calls，
无需 API Key 即可端到端验证解析 → 工具 → 编排 → 打分 → 落盘链路）。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from netsight.agent import OpenAICompatAdapter, ProviderConfig, SchematicReviewAgent
from netsight.agent.chat_adapter import ChatResponse, ToolCallRequest, redact_secrets
from netsight.agent.reviewer import PROMPT_TEMPLATE_VERSION
from netsight.graph import SchematicGraph
from netsight.parser import parse_eprj3_project

from .golden import GoldenError, GoldenQuestion, GoldenSet, attach_golden_evidence, discover_case_projects, load_golden
from .scoring import (
    SCORING_SPEC_VERSION,
    aggregate_provider,
    latency_stats,
    redact_obj,
    score_question,
)

FORBIDDEN_PROVIDER_KEYS = ("api_key", "apikey", "key", "secret", "token", "password", "authorization")
MOCK_MODEL_REPORTED = "mock-deterministic-v1"
MOCK_VENDOR_NAME = "MockDeterministic"
MOCK_PROVIDER_ID = "mock_deterministic"


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def make_run_id(golden_sha256: str = "") -> str:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = (golden_sha256 or "00000000")[:8]
    return f"{stamp}-{suffix}"


def sanitize_argv(argv: Sequence[str]) -> list[str]:
    """将命令行中的本机绝对路径替换为相对路径/占位符，避免日志泄露主机目录结构。"""
    cwd = Path.cwd().resolve()
    out: list[str] = []
    for raw in argv:
        s = str(raw)
        try:
            p = Path(s)
            if p.is_absolute():
                try:
                    rel = p.resolve().relative_to(cwd)
                    out.append(rel.as_posix())
                except ValueError:
                    out.append("<path>/" + p.name)
                continue
        except (OSError, ValueError):
            pass
        out.append(s)
    return out


def provider_config_from_dict(item: Mapping[str, Any]) -> ProviderConfig:
    for k in item.keys():
        low = str(k).lower()
        if low in FORBIDDEN_PROVIDER_KEYS or "api_key" == low:
            if low != "api_key_env":
                raise ValueError(f"providers 配置禁止内联密钥字段: {k}（请改用 api_key_env 环境变量名）")
        if low.startswith("sk-"):
            raise ValueError("providers 配置疑似包含明文密钥，已拒绝加载")
    raw_temp = item.get("temperature", 0.0)
    temp_val = None if raw_temp is None else float(raw_temp)
    return ProviderConfig(
        id=str(item.get("id") or "provider"),
        vendor=str(item.get("vendor") or item.get("id") or "Unknown"),
        model=str(item.get("model") or "unknown-model"),
        base_url=str(item.get("base_url") or ""),
        api_key_env=str(item.get("api_key_env") or ""),
        adapter=str(item.get("adapter") or "openai_compat"),
        model_version=str(item.get("model_version") or item.get("model") or ""),
        temperature=temp_val,
        max_tokens=int(item.get("max_tokens", 2048)),
        timeout_sec=float(item.get("timeout_sec", 120.0)),
        retries=int(item.get("retries", 4)),
    )


def load_provider_configs(providers_file: str | Path) -> list[ProviderConfig]:
    p = Path(providers_file).expanduser()
    if not p.is_file():
        raise ValueError(f"providers 文件不存在: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    items = data.get("providers") if isinstance(data, Mapping) else None
    if not isinstance(items, list) or not items:
        raise ValueError("providers 文件缺少非空 providers[] 数组")
    return [provider_config_from_dict(i) for i in items if isinstance(i, Mapping)]


def default_mock_provider(provider_id: str = MOCK_PROVIDER_ID, vendor: str = MOCK_VENDOR_NAME) -> ProviderConfig:
    return ProviderConfig(
        id=provider_id,
        vendor=vendor,
        model="mock-netsight-v1",
        base_url="http://localhost/mock",
        api_key_env="",
        model_version="mock-netsight-v1",
        temperature=0.0,
        max_tokens=2048,
        timeout_sec=30.0,
        retries=0,
    )


def build_mock_answer(question: GoldenQuestion) -> str:
    facts = list(question.expected_facts)
    if question.should_refuse:
        return (
            "经确定性工具核查，"
            + "；".join(facts)
            + "。依据工具返回的未命中/无规格书信息，拒绝编造连接关系或规格数值，"
            "工程内无该规格书参数，无法从工程确定，需查阅对应器件的数据手册。"
        )
    parts: list[str] = []
    if "无" in facts:
        parts.append("关于跨页网络：本工程无跨页网络，为单页工程。")
    if "无悬空引脚" in facts:
        parts.append("经全工程引脚核查：无悬空引脚（悬空引脚为 0 个）。")
    parts.append("经确定性审图工具核查，关键事实如下：" + "；".join(facts) + "。")
    parts.append("以上结论均由工具返回的真实证据支撑，详见工具调用轨迹与证据链。")
    return "".join(parts)


class DeterministicMockAdapter:
    """按题目 expected_tool_calls 发起真实工具调用并生成含全部 expected_facts 的确定性回答。"""

    def __init__(self, config: ProviderConfig, question: GoldenQuestion) -> None:
        self.config = config
        self._question = question
        self._calls = 0

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResponse:
        self._calls += 1
        if self._calls == 1:
            tcs: list[ToolCallRequest] = []
            for i, call in enumerate(self._question.expected_tool_calls, 1):
                tcs.append(
                    ToolCallRequest(
                        id=f"mock_{self._question.id}_{i}",
                        name=str(call.get("tool") or ""),
                        arguments_raw=json.dumps(call.get("arguments") or {}, ensure_ascii=False),
                    )
                )
            return ChatResponse(
                content="",
                tool_calls=tcs,
                model_reported=MOCK_MODEL_REPORTED,
                usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            )
        return ChatResponse(
            content=build_mock_answer(self._question),
            tool_calls=[],
            model_reported=MOCK_MODEL_REPORTED,
            usage={"prompt_tokens": 200, "completion_tokens": 60, "total_tokens": 260},
        )


def _load_case_graphs(golden: GoldenSet, cases_dir: str | Path) -> dict[str, SchematicGraph]:
    projects = discover_case_projects(cases_dir)
    graphs: dict[str, SchematicGraph] = {}
    for case in golden.cases:
        proj_dir = projects.get(case.case_id)
        if proj_dir is None:
            raise GoldenError(f"案例 {case.case_id} 缺少 project/ 工程目录（cases_dir={cases_dir}）")
        graphs[case.case_id] = SchematicGraph.from_project(parse_eprj3_project(proj_dir))
    return graphs


def ensure_golden_evidence(golden: GoldenSet, cases_dir: str | Path) -> dict[str, Any]:
    if all(q.golden_calls_total > 0 for q in golden.iter_questions()):
        return {"skipped": True}
    return attach_golden_evidence(golden, cases_dir, strict=True)


def run_provider_suite(
    provider_cfg: ProviderConfig,
    golden: GoldenSet,
    cases_dir: str | Path,
    out_dir: str | Path,
    *,
    mock: bool = False,
    run_id: str = "",
    max_tool_rounds: int = 8,
    run_command: str = "",
    metadata_consistent: bool = True,
    failure_reason_external: str | None = None,
) -> dict[str, Any]:
    """执行单厂商全量 43 题跑批并写入 per_question.jsonl / summary.json / raw/。"""
    rid = run_id or make_run_id(golden.sha256)
    out_path = Path(out_dir)
    raw_dir = out_path / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    evidence_stats = ensure_golden_evidence(golden, cases_dir)
    graphs = _load_case_graphs(golden, cases_dir)

    records: list[dict[str, Any]] = []
    scored_rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    total_tokens = 0
    total_tool_calls = 0
    valid_tool_calls = 0
    retries_total = 0
    model_reported = ""
    errors: list[str] = []

    real_adapter: OpenAICompatAdapter | None = None
    if not mock:
        real_adapter = OpenAICompatAdapter(provider_cfg)

    for case in golden.cases:
        graph = graphs[case.case_id]
        for q in case.questions:
            started_at = utc_now_iso()
            if mock:
                adapter = DeterministicMockAdapter(provider_cfg, q)
            else:
                assert real_adapter is not None
                adapter = real_adapter
            agent = SchematicReviewAgent(graph, adapter, max_rounds=max_tool_rounds)
            t0 = time.perf_counter()
            try:
                ans = agent.ask(q.question)
                retries_total += int(getattr(ans, "retries_used", 0) or 0)
                latency_ms_fallback = int((time.perf_counter() - t0) * 1000)
                record = {
                    "run_id": rid,
                    "provider_id": provider_cfg.id,
                    "vendor": provider_cfg.vendor,
                    "model_requested": ans.model_requested,
                    "model_reported": ans.model_reported,
                    "case_id": case.case_id,
                    "question_id": q.id,
                    "category": q.category,
                    "started_at": started_at,
                    "latency_ms": int(ans.latency_ms or latency_ms_fallback),
                    "rounds": int(ans.rounds),
                    "tool_calls": [tc.to_dict() for tc in ans.tool_calls],
                    "final_answer": ans.final_answer,
                    "cited_evidences": list(ans.cited_evidences),
                    "refused": bool(ans.refused),
                    "usage": dict(ans.usage or {}),
                    "error": ans.error,
                }
            except Exception as exc:  # pragma: no cover - defensive
                record = {
                    "run_id": rid,
                    "provider_id": provider_cfg.id,
                    "vendor": provider_cfg.vendor,
                    "model_requested": provider_cfg.model,
                    "model_reported": model_reported or provider_cfg.model,
                    "case_id": case.case_id,
                    "question_id": q.id,
                    "category": q.category,
                    "started_at": started_at,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "rounds": 0,
                    "tool_calls": [],
                    "final_answer": "",
                    "cited_evidences": [],
                    "refused": False,
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    "error": redact_secrets(str(exc)),
                }

            if record.get("model_reported"):
                model_reported = str(record["model_reported"])
            if record.get("error"):
                errors.append(f"{q.id}: {record['error']}")
            usage = record.get("usage") or {}
            total_tokens += int(usage.get("total_tokens") or 0)
            latencies.append(float(record.get("latency_ms") or 0))

            scored = score_question(q, record)
            total_tool_calls += int(scored.get("tool_calls_count", 0))
            valid_tool_calls += int(scored.get("valid_tool_calls_count", 0))

            # per_question.jsonl：评分字段 + 离线重打分所需的原始字段（全量脱敏后落盘）
            line = {
                "question_id": scored["question_id"],
                "case_id": scored["case_id"],
                "category": scored["category"],
                "should_refuse": scored["should_refuse"],
                "fact_hit_ratio": scored["fact_hit_ratio"],
                "tool_score": scored["tool_score"],
                "fact_score": scored["fact_score"],
                "evidence_score": scored["evidence_score"],
                "refusal_score": scored["refusal_score"],
                "q_score": scored["q_score"],
                "correct": scored["correct"],
                "matched_facts": scored["matched_facts"],
                "missed_facts": scored["missed_facts"],
                "fabricated_citations": scored["fabricated_citations"],
                "error": scored["error"],
                "valid_citations": scored["valid_citations"],
                "primary_hit": scored["primary_hit"],
                "golden_evidence_matched": scored["golden_evidence_matched"],
                "expected_tool_coverage": scored["expected_tool_coverage"],
                "valid_call_ratio": scored["valid_call_ratio"],
                "invalid_tool_calls": scored["invalid_tool_calls"],
                "tool_calls_count": scored["tool_calls_count"],
                "valid_tool_calls_count": scored["valid_tool_calls_count"],
                "missing_fields": scored["missing_fields"],
                "provider_id": provider_cfg.id,
                "vendor": provider_cfg.vendor,
                "model_requested": record["model_requested"],
                "model_reported": record["model_reported"],
                "latency_ms": record["latency_ms"],
                "rounds": record["rounds"],
                "final_answer": record["final_answer"],
                "refused": record["refused"],
                "tool_calls": record["tool_calls"],
                "cited_evidences": record["cited_evidences"],
                "usage": record["usage"],
            }
            safe_line = redact_obj(line)
            safe_record = redact_obj(record)
            scored_rows.append(safe_line)
            records.append(safe_record)

            raw_file = raw_dir / f"{case.case_id}__{q.id}.json"
            raw_payload = {
                "question": {
                    "id": q.id,
                    "case_id": case.case_id,
                    "category": q.category,
                    "question": q.question,
                    "should_refuse": q.should_refuse,
                    "expected_facts": list(q.expected_facts),
                },
                "record": safe_record,
                "scoring": {k: v for k, v in safe_line.items() if k not in ("final_answer", "tool_calls", "cited_evidences")},
            }
            raw_file.write_text(json.dumps(raw_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    status = "ok" if not errors and not failure_reason_external else "error"
    failure_reason = "; ".join(errors[:3]) if errors else failure_reason_external
    agg = aggregate_provider(
        scored_rows,
        case_order=golden.case_ids,
        status=status,
        metadata_consistent=metadata_consistent,
        failure_reason=failure_reason,
    )
    lats = latency_stats(latencies)

    summary: dict[str, Any] = {
        "provider_id": provider_cfg.id,
        "vendor": provider_cfg.vendor,
        "model": provider_cfg.model,
        "model_version": provider_cfg.model_version or provider_cfg.model,
        "model_version_reported": model_reported or provider_cfg.model,
        "adapter": provider_cfg.adapter,
        "base_url": provider_cfg.base_url,
        "run_command": run_command,
        "run_id": rid,
        "generated_at": utc_now_iso(),
        "mode": "mock" if mock else "live",
        "status": status,
        "failure_reason": failure_reason,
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
        "avg_latency_ms": lats["avg_latency_ms"],
        "latency_ms_p50": lats["latency_ms_p50"],
        "latency_ms_p95": lats["latency_ms_p95"],
        "total_tokens": total_tokens,
        "tool_calls_total": total_tool_calls,
        "valid_tool_calls_total": valid_tool_calls,
        "retries_total": retries_total,
        "golden_version": golden.version,
        "golden_sha256": golden.sha256,
        "scoring_spec_version": SCORING_SPEC_VERSION,
        "prompt_template_version": PROMPT_TEMPLATE_VERSION,
        "evidence_precompute": evidence_stats,
        "log_path": "per_question.jsonl",
        "raw_dir": "raw",
    }
    summary = redact_obj(summary)

    (out_path / "per_question.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in scored_rows) + "\n", encoding="utf-8"
    )
    (out_path / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"provider": summary, "summary": summary, "records": scored_rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m netsight.eval.run_provider",
        description="NetSight 图鉴：单厂商 43 题批量评测执行器（支持 --mock 确定性模拟）",
    )
    parser.add_argument("--provider", default="deepseek", help="厂商 ID（默认 deepseek）")
    parser.add_argument("--providers", default="", help="providers.json 路径（仅含 api_key_env 环境变量名）")
    parser.add_argument("--golden", default="cases/golden_qa_v1.json", help="统一题库 golden_qa_v1.json 路径")
    parser.add_argument("--cases", default="cases", help="案例根目录（含各 case 的 project/）")
    parser.add_argument("--out", required=True, help="输出目录（写入 per_question.jsonl / summary.json / raw/）")
    parser.add_argument("--mock", action="store_true", help="使用确定性本地 Mock 适配器（无需 API Key）")
    parser.add_argument("--run-id", default="", help="运行 ID（缺省按 UTC 时间戳 + 题库哈希生成）")
    parser.add_argument("--max-tool-rounds", type=int, default=8)
    parser.add_argument("--golden-sha256", default="", help="可选：校验题库 SHA-256")
    parser.add_argument("--quiet", action="store_true", help="仅输出精简摘要")
    args = parser.parse_args(argv)

    try:
        golden = load_golden(args.golden, expected_sha256=args.golden_sha256 or None)
        if args.mock:
            cfg = default_mock_provider()
            if args.providers:
                for c in load_provider_configs(args.providers):
                    if c.id == args.provider:
                        cfg = ProviderConfig(
                            id=c.id,
                            vendor=c.vendor,
                            model=c.model,
                            base_url=c.base_url,
                            api_key_env="",
                            adapter=c.adapter,
                            model_version=c.model_version,
                            temperature=c.temperature,
                            max_tokens=c.max_tokens,
                            timeout_sec=c.timeout_sec,
                            retries=0,
                        )
                        break
        else:
            if args.providers:
                found = {c.id: c for c in load_provider_configs(args.providers)}
                if args.provider not in found:
                    raise ValueError(f"providers 文件中未找到 provider id={args.provider}")
                cfg = found[args.provider]
            elif args.provider == "deepseek":
                cfg = ProviderConfig.deepseek_default()
            else:
                raise ValueError("未提供 --providers 时仅支持默认 deepseek 厂商（或使用 --mock）")
        run_command = "python -m netsight.eval.run_provider " + " ".join(sanitize_argv(sys.argv[1:] if argv is None else argv))
        result = run_provider_suite(
            cfg,
            golden,
            args.cases,
            args.out,
            mock=args.mock,
            run_id=args.run_id or make_run_id(golden.sha256),
            max_tool_rounds=args.max_tool_rounds,
            run_command=run_command,
        )
        s = result["summary"]
        printable = {
            "provider_id": s["provider_id"],
            "vendor": s["vendor"],
            "model": s["model"],
            "mode": s["mode"],
            "status": s["status"],
            "verified_pass": s["verified_pass"],
            "overall_score": s["overall_score"],
            "answer_accuracy": s["answer_accuracy"],
            "refusal_accuracy": s["refusal_accuracy"],
            "evidence_rate": s["evidence_rate"],
            "tool_compliance": s["tool_compliance"],
            "questions_total": s["questions_total"],
            "output": sanitize_argv([args.out])[0],
        }
        print(json.dumps(printable, ensure_ascii=False, indent=2))
        return 0 if s["status"] == "ok" else 1
    except Exception as exc:
        print(json.dumps({"ok": False, "error": redact_secrets(str(exc))}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
