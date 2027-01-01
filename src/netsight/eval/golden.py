"""Golden Q&A 题库加载、校验与离线证据预计算。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .scoring import REQUIRED_CATEGORIES, VALID_TOOL_NAMES, evidence_coord_key_from_dict, evidence_key_from_dict


class GoldenError(ValueError):
    """题库或案例目录不合法。"""


@dataclass
class GoldenQuestion:
    id: str
    case_id: str
    category: str
    question: str
    expected_tools: list[str]
    expected_tool_calls: list[dict[str, Any]]
    expected_facts: list[str]
    must_cite_evidence: bool
    should_refuse: bool
    grading_notes: str
    golden_evidence: list[dict[str, Any]] = field(default_factory=list)
    golden_evidence_keys: list[list[str]] = field(default_factory=list)
    golden_coord_keys: list[list[Any]] = field(default_factory=list)
    golden_calls_ok: int = 0
    golden_calls_total: int = 0
    case_known_entities: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "question": self.question,
            "expected_tools": list(self.expected_tools),
            "expected_tool_calls": [dict(c) for c in self.expected_tool_calls],
            "expected_facts": list(self.expected_facts),
            "must_cite_evidence": self.must_cite_evidence,
            "should_refuse": self.should_refuse,
            "grading_notes": self.grading_notes,
        }

    @classmethod
    def from_dict(cls, case_id: str, raw: Mapping[str, Any]) -> "GoldenQuestion":
        return cls(
            id=str(raw.get("id") or ""),
            case_id=case_id,
            category=str(raw.get("category") or ""),
            question=str(raw.get("question") or ""),
            expected_tools=[str(t) for t in (raw.get("expected_tools") or [])],
            expected_tool_calls=[dict(c) for c in (raw.get("expected_tool_calls") or []) if isinstance(c, Mapping)],
            expected_facts=[str(f) for f in (raw.get("expected_facts") or [])],
            must_cite_evidence=bool(raw.get("must_cite_evidence", True)),
            should_refuse=bool(raw.get("should_refuse", False)),
            grading_notes=str(raw.get("grading_notes") or ""),
        )


@dataclass
class GoldenCase:
    case_id: str
    title: str
    questions: list[GoldenQuestion] = field(default_factory=list)


@dataclass
class GoldenSet:
    version: str
    sha256: str
    source_path: str
    cases: list[GoldenCase] = field(default_factory=list)

    def iter_questions(self):
        for case in self.cases:
            for q in case.questions:
                yield q

    @property
    def case_ids(self) -> list[str]:
        return [c.case_id for c in self.cases]

    @property
    def total_questions(self) -> int:
        return sum(len(c.questions) for c in self.cases)

    def questions_by_id(self) -> dict[str, GoldenQuestion]:
        return {q.id: q for q in self.iter_questions()}

    def get_case(self, case_id: str) -> GoldenCase | None:
        for c in self.cases:
            if c.case_id == case_id:
                return c
        return None


# ---------------------------------------------------------------------------
# 读取与校验
# ---------------------------------------------------------------------------
def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_cases_raw(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, Mapping):
        raise GoldenError("题库 JSON 顶层必须为对象")
    if isinstance(payload.get("cases"), list):
        raw_cases = payload["cases"]
    elif isinstance(payload.get("case"), Mapping):
        raw_cases = [payload["case"]]
    else:
        raise GoldenError("题库 JSON 缺少 cases[] 或 case 对象")
    out: list[dict[str, Any]] = []
    for item in raw_cases:
        if not isinstance(item, Mapping):
            raise GoldenError("cases[] 的元素必须为对象")
        out.append(dict(item))
    return out


def validate_golden(payload: Any, *, require_full_set: bool = True) -> list[str]:
    """返回全部校验错误列表（空列表表示合法）。"""
    errors: list[str] = []
    if not isinstance(payload, Mapping):
        return ["顶层必须为 JSON 对象"]
    version = payload.get("version")
    if not isinstance(version, str) or not version.strip():
        errors.append("version 必须为非空字符串")
    try:
        cases_raw = _extract_cases_raw(payload)
    except GoldenError as exc:
        return [str(exc)]

    if not cases_raw:
        errors.append("cases 不能为空")
    if require_full_set and len(cases_raw) < 3:
        errors.append(f"案例数不足 3 套（当前 {len(cases_raw)}）")

    seen_case_ids: set[str] = set()
    seen_qids: set[str] = set()
    total_questions = 0
    total_refuses = 0
    for idx, case in enumerate(cases_raw):
        tag = f"cases[{idx}]"
        cid = case.get("case_id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"{tag}.case_id 必须为非空字符串")
            cid = f"<case{idx}>"
        elif cid in seen_case_ids:
            errors.append(f"case_id 重复: {cid}")
        else:
            seen_case_ids.add(cid)
        title = case.get("title")
        if not isinstance(title, str) or not title.strip():
            errors.append(f"{cid}: title 必须为非空字符串")
        questions = case.get("questions")
        if not isinstance(questions, list):
            errors.append(f"{cid}: questions 必须为数组")
            continue
        if len(questions) < 10:
            errors.append(f"{cid}: 题量不足 10 题（当前 {len(questions)}）")
        cats: set[str] = set()
        case_refuse = 0
        for qidx, q in enumerate(questions):
            qtag = f"{cid}.questions[{qidx}]"
            if not isinstance(q, Mapping):
                errors.append(f"{qtag} 必须为对象")
                continue
            qid = q.get("id")
            if not isinstance(qid, str) or not qid.strip():
                errors.append(f"{qtag}.id 必须为非空字符串")
            elif qid in seen_qids:
                errors.append(f"question id 重复: {qid}")
            else:
                seen_qids.add(qid)
            cat = q.get("category")
            if cat not in REQUIRED_CATEGORIES:
                errors.append(f"{qtag}.category 非法: {cat}")
            else:
                cats.add(str(cat))
            if not isinstance(q.get("question"), str) or not q["question"].strip():
                errors.append(f"{qtag}.question 必须为非空字符串")
            et = q.get("expected_tools")
            if not isinstance(et, list) or not et:
                errors.append(f"{qtag}.expected_tools 必须为非空数组")
            else:
                for t in et:
                    if t not in VALID_TOOL_NAMES:
                        errors.append(f"{qtag}.expected_tools 含未知工具: {t}")
            etc = q.get("expected_tool_calls")
            if not isinstance(etc, list) or not etc:
                errors.append(f"{qtag}.expected_tool_calls 必须为非空数组")
            else:
                for cidx, call in enumerate(etc):
                    if not isinstance(call, Mapping):
                        errors.append(f"{qtag}.expected_tool_calls[{cidx}] 必须为对象")
                        continue
                    if call.get("tool") not in VALID_TOOL_NAMES:
                        errors.append(f"{qtag}.expected_tool_calls[{cidx}].tool 未知: {call.get('tool')}")
                    if not isinstance(call.get("arguments", {}), Mapping):
                        errors.append(f"{qtag}.expected_tool_calls[{cidx}].arguments 必须为对象")
            ef = q.get("expected_facts")
            if not isinstance(ef, list) or not ef or not all(isinstance(x, str) and x.strip() for x in ef):
                errors.append(f"{qtag}.expected_facts 必须为非空字符串数组")
            if not isinstance(q.get("must_cite_evidence"), bool):
                errors.append(f"{qtag}.must_cite_evidence 必须为布尔值")
            if not isinstance(q.get("should_refuse"), bool):
                errors.append(f"{qtag}.should_refuse 必须为布尔值")
            if not isinstance(q.get("grading_notes"), str) or not q["grading_notes"].strip():
                errors.append(f"{qtag}.grading_notes 必须为非空字符串")
            if q.get("should_refuse") is True:
                case_refuse += 1
                total_refuses += 1
            total_questions += 1
        missing_cats = sorted(set(REQUIRED_CATEGORIES) - cats)
        if missing_cats:
            errors.append(f"{cid}: 未覆盖题型: {missing_cats}")
        if not (2 <= case_refuse <= 3):
            errors.append(f"{cid}: 越界拒答题数量应在 2~3 题（当前 {case_refuse}）")

    if require_full_set:
        if total_questions < 30:
            errors.append(f"总题量不足 30 题（当前 {total_questions}）")
        if total_refuses < 7:
            errors.append(f"越界拒答题不足 7 题（当前 {total_refuses}）")
    return errors


def load_golden(
    path: str | Path,
    *,
    expected_sha256: str | None = None,
    require_full_set: bool = True,
) -> GoldenSet:
    p = Path(path).expanduser()
    if not p.is_file():
        raise GoldenError(f"题库文件不存在: {p}")
    raw = p.read_text(encoding="utf-8")
    digest = sha256_file(p)
    if expected_sha256 and digest.lower() != expected_sha256.strip().lower():
        raise GoldenError(f"题库 SHA-256 不匹配: 期望 {expected_sha256}，实际 {digest}")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GoldenError(f"题库 JSON 解析失败: {exc}") from None
    errors = validate_golden(payload, require_full_set=require_full_set)
    if errors:
        raise GoldenError("题库校验失败:\n- " + "\n- ".join(errors[:30]))

    cases: list[GoldenCase] = []
    for raw_case in _extract_cases_raw(payload):
        cid = str(raw_case["case_id"])
        qs = [GoldenQuestion.from_dict(cid, q) for q in raw_case.get("questions", [])]
        cases.append(GoldenCase(case_id=cid, title=str(raw_case.get("title") or ""), questions=qs))
    return GoldenSet(
        version=str(payload.get("version") or ""),
        sha256=digest,
        source_path=str(p),
        cases=cases,
    )


def load_case_goldens(cases_dir: str | Path) -> dict[str, dict[str, Any]]:
    """读取 `cases/<case_id>/golden_qa.json`（单案格式）并返回原始 case 字典。"""
    root = Path(cases_dir).expanduser()
    result: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        raise GoldenError(f"案例目录不存在: {root}")
    for sub in sorted(p for p in root.iterdir() if p.is_dir()):
        gpath = sub / "golden_qa.json"
        if not gpath.is_file():
            continue
        payload = json.loads(gpath.read_text(encoding="utf-8"))
        for case in _extract_cases_raw(payload):
            result[str(case.get("case_id") or sub.name)] = case
    return result


def discover_case_projects(cases_dir: str | Path) -> dict[str, Path]:
    """发现案例目录下各 case 的 `.eprj3` 工程目录（含 project/ 子目录）。"""
    root = Path(cases_dir).expanduser()
    projects: dict[str, Path] = {}
    if not root.is_dir():
        return projects
    if (root / "project").is_dir():
        projects[root.name] = root / "project"
        return projects
    for sub in sorted(p for p in root.iterdir() if p.is_dir()):
        proj = sub / "project"
        if proj.is_dir():
            projects[sub.name] = proj
    return projects


def attach_golden_evidence(
    golden: GoldenSet,
    cases_dir: str | Path,
    *,
    strict: bool = True,
) -> dict[str, Any]:
    """离线执行每题 expected_tool_calls，预计算 golden 证据键（不消耗任何模型 token）。"""
    from netsight.graph import SchematicGraph
    from netsight.parser import parse_eprj3_project
    from netsight.tools import SchematicToolSuite

    projects = discover_case_projects(cases_dir)
    stats: dict[str, Any] = {
        "cases_processed": 0,
        "questions_processed": 0,
        "calls_total": 0,
        "calls_ok": 0,
        "failed_calls": [],
        "missing_cases": [],
    }
    for case in golden.cases:
        proj_dir = projects.get(case.case_id)
        if proj_dir is None:
            stats["missing_cases"].append(case.case_id)
            if strict:
                raise GoldenError(f"案例目录缺少工程 project/: {case.case_id}（cases_dir={cases_dir}）")
            continue
        proj = parse_eprj3_project(proj_dir)
        graph = SchematicGraph.from_project(proj)
        suite = SchematicToolSuite(graph)
        summary_dict = graph.to_summary_dict()
        known_entities: set[str] = {case.case_id, str(proj.name or "")}
        for key in ("sheets", "designators", "nets", "buses"):
            for item in summary_dict.get(key) or ():
                if item:
                    known_entities.add(str(item))
        for pin in graph.pins:
            if pin.pin_name:
                known_entities.add(str(pin.pin_name))
        sorted_entities = sorted(e for e in known_entities if e)
        stats["cases_processed"] += 1
        for q in case.questions:
            q.case_known_entities = list(sorted_entities)
            ev_by_key: dict[tuple[str, str, str, str], dict[str, Any]] = {}
            coord_keys: set[tuple[str, str, float, float]] = set()
            ok_count = 0
            for call in q.expected_tool_calls:
                tool_name = str(call.get("tool") or "")
                arguments = dict(call.get("arguments") or {})
                stats["calls_total"] += 1
                try:
                    res = suite.call(tool_name, arguments)
                except Exception as exc:  # pragma: no cover - defensive
                    stats["failed_calls"].append({"question_id": q.id, "tool": tool_name, "error": str(exc)})
                    continue
                if res.ok:
                    ok_count += 1
                    stats["calls_ok"] += 1
                else:
                    stats["failed_calls"].append(
                        {"question_id": q.id, "tool": tool_name, "arguments": arguments, "summary": res.summary}
                    )
                for ev in res.evidences:
                    d = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
                    k = evidence_key_from_dict(d)
                    if k not in ev_by_key:
                        ev_by_key[k] = d
                    ck = evidence_coord_key_from_dict(d)
                    if ck is not None:
                        coord_keys.add(ck)
            q.golden_evidence = list(ev_by_key.values())
            q.golden_evidence_keys = [list(k) for k in sorted(ev_by_key.keys())]
            q.golden_coord_keys = [list(c) for c in sorted(coord_keys)]
            q.golden_calls_ok = ok_count
            q.golden_calls_total = len(q.expected_tool_calls)
            stats["questions_processed"] += 1
    return stats
