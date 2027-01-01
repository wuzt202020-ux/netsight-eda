"""多厂商兼容性评测矩阵：一键跑批多家模型并生成赛事评审标准的 JSON / Markdown 报告。"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from netsight import __version__ as NETSIGHT_VERSION
from netsight.agent.chat_adapter import redact_secrets
from netsight.agent.reviewer import PROMPT_TEMPLATE_VERSION

from .golden import attach_golden_evidence, load_golden
from .run_provider import (
    default_mock_provider,
    load_provider_configs,
    make_run_id,
    run_provider_suite,
    sanitize_argv,
    utc_now_iso,
)
from .scoring import SCORING_SPEC_VERSION, redact_obj

MATRIX_SCHEMA_VERSION = "1.0.0"


def detect_git_commit(start_paths: Sequence[str | Path]) -> str:
    """只读探测仓库提交号（git rev-parse），失败时返回环境变量或 unknown。"""
    for sp in start_paths:
        if not sp:
            continue
        p = Path(sp)
        if p.is_file():
            p = p.parent
        for cand in [p, *list(p.parents)[:6]]:
            if (cand / ".git").exists():
                try:
                    out = subprocess.run(
                        ["git", "-C", str(cand), "rev-parse", "--short", "HEAD"],
                        capture_output=True,
                        text=True,
                        timeout=8,
                        check=False,
                    )
                    commit = (out.stdout or "").strip()
                    if out.returncode == 0 and commit:
                        return commit
                except Exception:
                    pass
                break
    return (os.environ.get("NETSIGHT_GIT_COMMIT") or "unknown").strip()


def _pct(part: int | float, total: int | float) -> str:
    if not total:
        return "0%"
    return f"{int(round(100.0 * float(part) / float(total)))}%"


def _md_escape(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _failed_provider_entry(cfg: Any, run_dir: Path, display_prefix: str, run_command: str, error: str) -> dict[str, Any]:
    pid = getattr(cfg, "id", "unknown")
    provider_out = run_dir / "providers" / pid
    provider_out.mkdir(parents=True, exist_ok=True)
    reason = redact_secrets(str(error))
    summary = {
        "provider_id": pid,
        "vendor": getattr(cfg, "vendor", pid),
        "model": getattr(cfg, "model", "unknown"),
        "model_version": getattr(cfg, "model_version", ""),
        "model_version_reported": "",
        "adapter": getattr(cfg, "adapter", "openai_compat"),
        "base_url": getattr(cfg, "base_url", ""),
        "run_command": run_command,
        "status": "error",
        "verified_pass": False,
        "overall_score": 0.0,
        "answer_accuracy": 0.0,
        "refusal_accuracy": 0.0,
        "evidence_rate": 0.0,
        "tool_compliance": 0.0,
        "avg_latency_ms": 0,
        "latency_ms_p50": 0,
        "latency_ms_p95": 0,
        "total_tokens": 0,
        "tool_calls_total": 0,
        "valid_tool_calls_total": 0,
        "retries_total": 0,
        "cases": [],
        "log_path": f"{display_prefix}/providers/{pid}/per_question.jsonl",
        "raw_dir": f"{display_prefix}/providers/{pid}/raw",
        "report_path": f"{display_prefix}/compat_matrix.md",
        "failure_reason": reason,
    }
    (provider_out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (provider_out / "per_question.jsonl").write_text("", encoding="utf-8")
    (provider_out / "raw").mkdir(parents=True, exist_ok=True)
    return summary


def build_compat_markdown(matrix: Mapping[str, Any]) -> str:
    cases = list(matrix.get("cases") or [])
    providers = list(matrix.get("providers") or [])
    lines: list[str] = []
    lines.extend(
        [
            "# NetSight 图鉴 — 多模型兼容性评测矩阵",
            "",
            f"- **项目**：`{matrix.get('project')}` v{matrix.get('project_version')}",
            f"- **code_commit**：`{matrix.get('code_commit')}`",
            f"- **golden_version / sha256**：`{matrix.get('golden_version')}` / `{matrix.get('golden_sha256')}`",
            f"- **scoring_spec_version / prompt_template_version**：`{matrix.get('scoring_spec_version')}` / `{matrix.get('prompt_template_version')}`",
            f"- **生成时间**：{matrix.get('generated_at')}",
            f"- **运行模式**：`{matrix.get('mode', 'live')}`",
            f"- **运行命令**：`{matrix.get('run_command')}`",
            "",
            "## 1. 兼容矩阵汇总",
            "",
        ]
    )
    header = [
        "厂商",
        "模型名",
        "模型版本",
        "运行命令",
        *[f"{str(c.get('case_id', '')).split('_')[0]} 通过率" for c in cases],
        "拒答准确率",
        "证据引用率",
        "平均耗时(ms)",
        "日志路径",
        "验证通过",
    ]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| " + " | ".join(["---"] * len(header)) + " |")
    for p in providers:
        case_map = {c["case_id"]: c for c in (p.get("cases") or [])}
        row = [
            _md_escape(p.get("vendor", "")),
            f"`{_md_escape(p.get('model', ''))}`",
            f"`{_md_escape(p.get('model_version_reported') or p.get('model_version') or '')}`",
            f"`{_md_escape(p.get('run_command', ''))}`",
        ]
        for c in cases:
            cm = case_map.get(c["case_id"], {})
            row.append(
                f"{_pct(cm.get('questions_correct', 0), cm.get('questions_total', c.get('question_count', 0)))} "
                f"({cm.get('questions_correct', 0)}/{cm.get('questions_total', c.get('question_count', 0))})"
            )
        row.extend(
            [
                f"{_pct(p.get('refusal_correct', 0), p.get('refusal_total', 0))} "
                f"({p.get('refusal_correct', 0)}/{p.get('refusal_total', 0)})",
                f"{int(round(100.0 * float(p.get('evidence_rate', 0.0))))}%",
                str(int(p.get("avg_latency_ms", 0) or 0)),
                f"`{_md_escape(p.get('log_path', ''))}`",
                "✅" if p.get("verified_pass") else "❌",
            ]
        )
        lines.append("| " + " | ".join(row) + " |")

    lines.extend(["", "## 2. 分案指标明细", ""])
    lines.append("| 厂商 | 模型 | 案例 | 得分 | 通过率 | 可答准确率 | 拒答准确率 | 证据引用率 | 工具合规 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for p in providers:
        for cm in p.get("cases") or []:
            lines.append(
                "| "
                + " | ".join(
                    [
                        _md_escape(p.get("vendor", "")),
                        f"`{_md_escape(p.get('model', ''))}`",
                        f"`{_md_escape(cm.get('case_id', ''))}`",
                        f"{float(cm.get('score', 0.0)):.4f}",
                        f"{_pct(cm.get('questions_correct', 0), cm.get('questions_total', 0))} "
                        f"({cm.get('questions_correct', 0)}/{cm.get('questions_total', 0)})",
                        f"{_pct(cm.get('answerable_correct', 0), cm.get('answerable_total', 0))} "
                        f"({cm.get('answerable_correct', 0)}/{cm.get('answerable_total', 0)})",
                        f"{_pct(cm.get('refusal_correct', 0), cm.get('refusal_total', 0))} "
                        f"({cm.get('refusal_correct', 0)}/{cm.get('refusal_total', 0)})",
                        f"{int(round(100.0 * float(cm.get('evidence_rate', 0.0))))}%",
                        f"{float(cm.get('tool_compliance', 0.0)):.4f}",
                    ]
                )
                + " |"
            )

    summary = matrix.get("compat_summary") or {}
    failed = summary.get("failed_vendors") or []
    lines.extend(["", "## 3. 未通过厂商", ""])
    if failed:
        lines.append("| 厂商 | provider_id | 原因 |")
        lines.append("| --- | --- | --- |")
        for f in failed:
            lines.append(
                f"| {_md_escape(f.get('vendor', ''))} | `{_md_escape(f.get('provider_id', ''))}` | {_md_escape(f.get('failure_reason') or '')} |"
            )
    else:
        lines.append("无。")
    lines.extend(
        [
            "",
            "## 4. 兼容性加分厂商数",
            "",
            f"**兼容性加分厂商数 = {summary.get('verified_vendor_count', 0)}**"
            f"（通过厂商：{', '.join(summary.get('verified_vendors') or []) or '无'}）",
            "",
            f"> {summary.get('note', '')}",
            "",
        ]
    )
    return redact_secrets("\n".join(lines))


def run_compat_matrix(
    *,
    providers_file: str | Path | None,
    golden_path: str | Path,
    cases_dir: str | Path,
    out_root: str | Path,
    run_id: str = "",
    mock: bool = False,
    max_tool_rounds: int = 8,
    expected_golden_sha256: str | None = None,
    metadata_consistent: bool = True,
    display_prefix: str = "",
    run_command_override: str = "",
) -> dict[str, Any]:
    started = utc_now_iso()
    golden = load_golden(golden_path, expected_sha256=expected_golden_sha256 or None)
    evidence_stats = attach_golden_evidence(golden, cases_dir, strict=True)

    if providers_file:
        configs = load_provider_configs(providers_file)
    elif mock:
        configs = [default_mock_provider()]
    else:
        raise ValueError("非 --mock 模式必须提供 providers 文件（仅含 api_key_env 环境变量名，禁止明文密钥）")

    rid = run_id or make_run_id(golden.sha256)
    out_root_p = Path(out_root)
    run_dir = out_root_p / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    prefix = display_prefix.rstrip("/") if display_prefix else f"outputs/compat/{rid}"
    code_commit = detect_git_commit([cases_dir, golden_path, Path.cwd()])

    provider_entries: list[dict[str, Any]] = []
    for cfg in configs:
        run_cmd = (
            f"python -m netsight.eval.run_provider --provider {cfg.id} "
            f"--golden {sanitize_argv([str(golden_path)])[0]} --cases {sanitize_argv([str(cases_dir)])[0]} "
            f"--out {prefix}/providers/{cfg.id}" + (" --mock" if mock else "")
        )
        provider_out = run_dir / "providers" / cfg.id
        try:
            result = run_provider_suite(
                cfg,
                golden,
                cases_dir,
                provider_out,
                mock=mock,
                run_id=rid,
                max_tool_rounds=max_tool_rounds,
                run_command=run_cmd,
                metadata_consistent=metadata_consistent,
            )
            s = result["summary"]
            entry = {
                "provider_id": s["provider_id"],
                "vendor": s["vendor"],
                "model": s["model"],
                "model_version": s["model_version"],
                "model_version_reported": s.get("model_version_reported") or s["model_version"],
                "adapter": s["adapter"],
                "base_url": s["base_url"],
                "run_command": run_cmd,
                "status": s["status"],
                "verified_pass": s["verified_pass"],
                "overall_score": s["overall_score"],
                "answer_accuracy": s["answer_accuracy"],
                "refusal_accuracy": s["refusal_accuracy"],
                "evidence_rate": s["evidence_rate"],
                "tool_compliance": s["tool_compliance"],
                "refusal_total": s.get("refusal_total", 0),
                "refusal_correct": s.get("refusal_correct", 0),
                "questions_total": s.get("questions_total", 0),
                "questions_correct": s.get("questions_correct", 0),
                "avg_latency_ms": s["avg_latency_ms"],
                "latency_ms_p50": s["latency_ms_p50"],
                "latency_ms_p95": s["latency_ms_p95"],
                "total_tokens": s["total_tokens"],
                "tool_calls_total": s["tool_calls_total"],
                "retries_total": s["retries_total"],
                "cases": s["cases"],
                "gate_checks": s.get("gate_checks", {}),
                "failure_reasons": s.get("failure_reasons", []),
                "log_path": f"{prefix}/providers/{cfg.id}/per_question.jsonl",
                "raw_dir": f"{prefix}/providers/{cfg.id}/raw",
                "report_path": f"{prefix}/compat_matrix.md",
                "failure_reason": s.get("failure_reason"),
            }
            provider_entries.append(redact_obj(entry))
        except Exception as exc:  # 单厂商异常不拖垮整个矩阵
            provider_entries.append(
                _failed_provider_entry(cfg, run_dir, prefix, run_cmd, f"{type(exc).__name__}: {exc}")
            )

    verified = [p for p in provider_entries if p.get("verified_pass")]
    failed = [
        {
            "provider_id": p["provider_id"],
            "vendor": p["vendor"],
            "failure_reason": p.get("failure_reason") or "; ".join(p.get("failure_reasons") or []),
        }
        for p in provider_entries
        if not p.get("verified_pass")
    ]
    verified_vendors: list[str] = []
    for p in verified:
        v = str(p.get("vendor") or p.get("provider_id"))
        if v not in verified_vendors:
            verified_vendors.append(v)

    final_command = run_command_override or (
        "python -m netsight.eval.compat_matrix "
        + " ".join(
            sanitize_argv(
                [
                    "--providers",
                    str(providers_file or "<mock>"),
                    "--golden",
                    str(golden_path),
                    "--cases",
                    str(cases_dir),
                    "--out",
                    sanitize_argv([str(out_root)])[0],
                    *(["--mock"] if mock else []),
                ]
            )
        )
    )
    generated_at = utc_now_iso()
    matrix: dict[str, Any] = {
        "schema_version": MATRIX_SCHEMA_VERSION,
        "generated_at": generated_at,
        "project": "netsight-eda",
        "project_version": NETSIGHT_VERSION,
        "code_commit": code_commit,
        "golden_version": golden.version,
        "golden_sha256": golden.sha256,
        "scoring_spec_version": SCORING_SPEC_VERSION,
        "prompt_template_version": PROMPT_TEMPLATE_VERSION,
        "run_command": final_command,
        "run_id": rid,
        "mode": "mock" if mock else "live",
        "cases": [
            {"case_id": c.case_id, "title": c.title, "question_count": len(c.questions)}
            for c in golden.cases
        ],
        "providers": provider_entries,
        "compat_summary": {
            "verified_vendor_count": len(verified_vendors),
            "verified_vendors": verified_vendors,
            "failed_vendors": failed,
            "note": "仅统计同一 code_commit + 同一 golden_sha256 下 verified_pass=true 的厂商，每家厂商只计一次",
        },
    }
    manifest: dict[str, Any] = {
        "schema_version": MATRIX_SCHEMA_VERSION,
        "run_id": rid,
        "started_at": started,
        "finished_at": generated_at,
        "mode": "mock" if mock else "live",
        "project": "netsight-eda",
        "project_version": NETSIGHT_VERSION,
        "code_commit": code_commit,
        "python": platform.python_version(),
        "platform": sys.platform,
        "golden_version": golden.version,
        "golden_sha256": golden.sha256,
        "scoring_spec_version": SCORING_SPEC_VERSION,
        "prompt_template_version": PROMPT_TEMPLATE_VERSION,
        "run_command": final_command,
        "providers": [
            {"id": c.id, "vendor": c.vendor, "model": c.model, "model_version": c.model_version}
            for c in configs
        ],
        "evidence_precompute": evidence_stats,
        "metadata_consistent": bool(metadata_consistent),
    }

    matrix = redact_obj(matrix)
    manifest = redact_obj(manifest)
    md_text = build_compat_markdown(matrix)
    (run_dir / "compat_matrix.json").write_text(json.dumps(matrix, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run_dir / "compat_matrix.md").write_text(md_text, encoding="utf-8")
    (run_dir / "run_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"matrix": matrix, "manifest": manifest, "markdown": md_text, "run_dir": str(run_dir), "run_id": rid}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m netsight.eval.compat_matrix",
        description="NetSight 图鉴：多厂商兼容性评测矩阵（生成 compat_matrix.json/.md 与 run_manifest.json）",
    )
    parser.add_argument("--providers", default="", help="providers.json 路径（仅含 api_key_env，不写明文密钥）")
    parser.add_argument("--golden", default="cases/golden_qa_v1.json", help="统一题库 golden_qa_v1.json 路径")
    parser.add_argument("--cases", default="cases", help="案例根目录（含各 case 的 project/）")
    parser.add_argument("--out", default="outputs/compat", help="矩阵输出根目录")
    parser.add_argument("--run-id", default="", help="运行 ID（缺省按 UTC 时间戳 + 题库哈希生成）")
    parser.add_argument("--mock", action="store_true", help="使用确定性本地 Mock 适配器（无需 API Key）")
    parser.add_argument("--max-tool-rounds", type=int, default=8)
    parser.add_argument("--golden-sha256", default="", help="可选：校验题库 SHA-256")
    parser.add_argument("--display-prefix", default="", help="可选：报告内展示的相对路径前缀（默认 outputs/compat/<run_id>）")
    args = parser.parse_args(argv)

    try:
        raw_argv = list(sys.argv[1:] if argv is None else argv)
        result = run_compat_matrix(
            providers_file=args.providers or None,
            golden_path=args.golden,
            cases_dir=args.cases,
            out_root=args.out,
            run_id=args.run_id,
            mock=args.mock,
            max_tool_rounds=args.max_tool_rounds,
            expected_golden_sha256=args.golden_sha256 or None,
            display_prefix=args.display_prefix,
            run_command_override="python -m netsight.eval.compat_matrix " + " ".join(sanitize_argv(raw_argv)),
        )
        m = result["matrix"]
        print(
            json.dumps(
                {
                    "ok": True,
                    "run_id": result["run_id"],
                    "run_dir": sanitize_argv([result["run_dir"]])[0],
                    "mode": m["mode"],
                    "verified_vendor_count": m["compat_summary"]["verified_vendor_count"],
                    "verified_vendors": m["compat_summary"]["verified_vendors"],
                    "matrix_json": f"{sanitize_argv([args.out])[0]}/{result['run_id']}/compat_matrix.json",
                    "matrix_md": f"{sanitize_argv([args.out])[0]}/{result['run_id']}/compat_matrix.md",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": redact_secrets(str(exc))}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
