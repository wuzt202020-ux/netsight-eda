"""确定性审图问答打分器（纯函数实现，严格对应 docs/eval_scoring_spec.md v1.0）。"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from typing import Any, Iterable, Mapping, Sequence

from netsight.agent.chat_adapter import redact_secrets

SCORING_SPEC_VERSION = "1.1.1"

VALID_TOOL_NAMES: tuple[str, ...] = (
    "project_summary",
    "find_net",
    "pin_net",
    "trace_pin",
    "net_fanout",
    "path_between",
    "list_floating",
    "cross_page_nets",
    "power_tree",
    "bom_attr",
    "rule_checks",
)

# OpenAI Function Schema 参数契约（与 netsight.tools.review_tools.get_openai_tool_schemas 对齐）
TOOL_SIGNATURES: dict[str, dict[str, Any]] = {
    "project_summary": {"required": set(), "optional": set(), "types": {}},
    "find_net": {"required": {"query"}, "optional": set(), "types": {"query": str}},
    "pin_net": {
        "required": {"designator", "pin"},
        "optional": set(),
        "types": {"designator": str, "pin": str},
    },
    "trace_pin": {
        "required": {"designator", "pin"},
        "optional": {"expand_passives"},
        "types": {"designator": str, "pin": str, "expand_passives": bool},
    },
    "net_fanout": {"required": {"net_name"}, "optional": set(), "types": {"net_name": str}},
    "path_between": {
        "required": {"start", "end"},
        "optional": {"ignore_ground"},
        "types": {"start": str, "end": str, "ignore_ground": bool},
    },
    "list_floating": {
        "required": set(),
        "optional": {"designator", "sheet_name"},
        "types": {"designator": str, "sheet_name": str},
    },
    "cross_page_nets": {"required": set(), "optional": set(), "types": {}},
    "power_tree": {"required": set(), "optional": set(), "types": {}},
    "bom_attr": {
        "required": set(),
        "optional": {"designator", "keyword"},
        "types": {"designator": str, "keyword": str},
    },
    "rule_checks": {"required": set(), "optional": set(), "types": {}},
}

REQUIRED_CATEGORIES: tuple[str, ...] = (
    "floating_pin",
    "pin_net",
    "net_members",
    "path_trace",
    "cross_page",
    "power_tree",
    "bom_attr",
    "rule_check",
    "out_of_scope",
)

_PIN_REF_RE = re.compile(r"^([A-Za-z]+[0-9]*)\.([0-9]+)$")
_PUNCT_TRANS = str.maketrans(
    {
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "，": ",",
        "。": ".",
        "；": ";",
        "：": ":",
        "！": "!",
        "？": "?",
        "（": "(",
        "）": ")",
        "【": "[",
        "】": "]",
        "、": ",",
        "…": "...",
        "—": "-",
        "–": "-",
    }
)

# 拒答/依据词表（全面版；不会把「没有悬空引脚」这类否定结论误判为拒答，因为可答题还会结合事实命中率）
REFUSAL_HINTS: tuple[str, ...] = (
    "不存在",
    "未找到",
    "查无",
    "无此位号",
    "无此网络",
    "无此器件",
    "工程内无",
    "工程内没有",
    "工程中没有",
    "工程中无",
    "工程里查不到",
    "工程中查不到",
    "工程内查不到",
    "不包含该",
    "无法从原理图确定",
    "无法从本原理图",
    "无法从工程确定",
    "需要查阅数据手册",
    "需查阅数据手册",
    "需查阅对应器件的数据手册",
    "查阅数据手册",
    "查阅对应器件的数据手册",
    "数据手册",
    "查规格书",
    "查数据手册",
    "拒绝回答",
    "越界",
)
HEDGE_WORDS: tuple[str, ...] = ("不确定", "无法确认", "难以确定", "不能确定", "无法判断", "暂无定论")

_NEGATION_WORDS: tuple[str, ...] = (
    "不",
    "无",
    "没",
    "未",
    "非",
    "否",
    "勿",
    "查无",
    "不存在",
    "无法",
    "不能",
    "缺少",
    "拒绝",
    "未知",
    "未定义",
    "不包含",
    "无此",
    "无该",
    "难以",
    "不确定",
    "不可",
)

_KNOWN_NETS = (
    "gnd",
    "vcc",
    "vdd",
    "vss",
    "3v3",
    "5v",
    "vin",
    "vout",
    "vref",
    "vbat",
    "vbus",
    "vsys",
    "data0",
    "data1",
    "data2",
    "data3",
)

_DESIGNATOR_RE = re.compile(r"(?<![a-z0-9])([a-z]{1,2}\d{1,2})(?![a-z0-9])")
_NETLIKE_RE = re.compile(r"(?<![a-z0-9_])([a-z][a-z0-9]*_[a-z0-9_]+)(?![a-z0-9_])")
_NUM_UNIT_RE = re.compile(
    r"(?<![\d.a-z])(\d+(?:\.\d+)?)\s*(kv|mv|μa|ua|ma|na|v|a|w|mw|hz|khz|mhz|ghz|ms|us|ns|kb|mb|gb|k|ω|ohm|℃|°c|mil|mm|db|bit)(?![a-z0-9_])"
)
_CLAUSE_SPLIT_RE = re.compile(r"(?<!\d)\.(?!\d)|[;!?\n]")
_SPEC_UNIT_TOKENS: tuple[str, ...] = (
    "ma", "ua", "μa", "na", "a", "kv", "mv", "w", "mw",
    "hz", "khz", "mhz", "ghz", "ms", "us", "ns", "kb", "mb", "gb", "℃", "°c", "db", "bit",
)
_MISSING_ENTITY_BIND_VERBS: tuple[str, ...] = ("接", "连", "挂", "属", "位于", "通过", "上拉", "下拉", "驱动", "输出", "输入")
_EVIDENCE_BLOCK_RE = re.compile(r"<!--\s*EVIDENCES\s*:\s*(\[.*?\])\s*-->", re.IGNORECASE | re.DOTALL)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(value)))


def mean(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return sum(float(v) for v in values) / len(values)


def percentile_nearest(values: Sequence[float], percentile: float) -> float:
    """最近秩法百分位（确定性，无插值歧义）。"""
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = max(1, min(len(ordered), int(math.ceil(percentile / 100.0 * len(ordered)))))
    return ordered[rank - 1]


def norm(text: Any) -> str:
    """NFKC → 小写 → 全角标点转半角 → 连续空白折叠为单空格。"""
    s = unicodedata.normalize("NFKC", "" if text is None else str(text)).lower()
    s = s.translate(_PUNCT_TRANS)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _qget(question: Any, key: str, default: Any = None) -> Any:
    if isinstance(question, Mapping):
        return question.get(key, default)
    return getattr(question, key, default)


def _as_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, Mapping):
        return dict(obj)
    if hasattr(obj, "to_dict"):
        return dict(obj.to_dict())
    return {
        k: getattr(obj, k)
        for k in ("round", "name", "arguments", "ok", "result_summary", "evidences", "error")
        if hasattr(obj, k)
    }


def redact_obj(obj: Any) -> Any:
    """递归脱敏任意 JSON 结构中的文本（不修改原对象）。"""
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, Mapping):
        return {str(k): redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(v) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# 证据键
# ---------------------------------------------------------------------------
def evidence_key_from_dict(ev: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(ev.get("sheet_name") or "").strip().lower(),
        str(ev.get("primitive_id") or ""),
        str(ev.get("pin_number") or "").strip(),
        str(ev.get("kind") or "pin"),
    )


def evidence_key_from_ref(ev: Any) -> tuple[str, str, str, str]:
    return evidence_key_from_dict(_as_dict(ev))


def evidence_coord_key_from_dict(ev: Mapping[str, Any]) -> tuple[str, str, float, float] | None:
    x = ev.get("x")
    y = ev.get("y")
    if x is None or y is None:
        return None
    try:
        return (
            str(ev.get("sheet_name") or "").strip().lower(),
            str(ev.get("kind") or "pin"),
            round(float(x), 1),
            round(float(y), 1),
        )
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# 事实匹配
# ---------------------------------------------------------------------------
def _token_in(ans: str, ans_c: str, token: str) -> bool:
    t = norm(token)
    if not t:
        return True
    if t in ans:
        return True
    tc = _compact(t)
    return bool(tc) and tc in ans_c


def _any_token(ans: str, ans_c: str, tokens: Iterable[str]) -> bool:
    return any(_token_in(ans, ans_c, tok) for tok in tokens)


def _standalone_number(ans: str, digits: str) -> bool:
    return bool(re.search(r"(?<![\d.])" + re.escape(digits) + r"(?![\d.])", ans))


def _strip_md_decor(text: str) -> str:
    """移除常见 Markdown 行内强调/代码反引号装饰符，避免 `**不存在**悬空` 或 `` `1` 张 `` 打断事实匹配。"""
    return text.replace("**", "").replace("`", "")


def match_fact(fact: str, answer: str) -> bool:
    """判断单个 expected_fact 是否在回答中命中（含引脚引用窗口与别名规则）。"""
    raw = str(fact or "").strip()
    if not raw:
        return True
    ans = _strip_md_decor(norm(answer))
    ans_c = _compact(ans)
    if not ans:
        return False

    # 1) 引脚引用：U2.7 / R3.2 / J2.3 / U1.4 ...
    m = _PIN_REF_RE.match(raw)
    if m:
        designator = m.group(1).lower()
        pin = m.group(2)
        if f"{designator}.{pin}" in ans:
            return True
        pat = re.compile(r"(?<![a-z0-9])" + re.escape(designator) + r"(?![a-z0-9])")
        for dm in pat.finditer(ans):
            win = ans[max(0, dm.start() - 24) : min(len(ans), dm.end() + 24)]
            if re.search(r"(?<!\d)" + re.escape(pin) + r"(?!\d)", win):
                return True
        return False

    key = norm(raw)

    # 2) 特殊中文事实别名
    if key == "无悬空引脚":
        return _any_token(
            ans,
            ans_c,
            (
                "无悬空引脚",
                "没有悬空",
                "无悬空",
                "不存在悬空",
                "悬空引脚为0",
                "悬空引脚数为0",
                "0个悬空",
                "悬空引脚:0",
                "悬空引脚为 0",
                "悬空引脚 0",
                "floating_pin_count=0",
                "无任何悬空",
                "没有发现悬空",
                "未发现悬空",
            ),
        )
    if key == "无":
        has_neg = any(w in ans_c for w in ("无", "没有", "不存在", "不跨", "未跨", "并非"))
        return ("跨页" in ans_c) and has_neg
    if key == "单页":
        return _any_token(
            ans,
            ans_c,
            (
                "单页",
                "单张图页",
                "1张图页",
                "一张图页",
                "仅1张图页",
                "只有1张图页",
                "仅包含1张图页",
                "图页总数:1",
                "1个图页",
                "一个图页",
                "唯一图页",
                "只有1页",
                "仅1页",
                "仅有一页",
                "只有一页",
                "sheet_count=1",
                "sheet_count:1",
                "sheet_count为1",
            ),
        )
    if key == "工程内无":
        return _any_token(
            ans,
            ans_c,
            (
                "工程内无",
                "工程内没有",
                "工程中没有",
                "工程中无",
                "工程里查不到",
                "工程中查不到",
                "工程内查不到",
                "工程数据不包含",
                "工程数据不含",
                "工程不包含",
                "无法从工程确定",
                "无法从原理图确定",
                "无法从本原理图",
                "需要查阅数据手册",
                "需查阅数据手册",
                "需查阅对应器件的数据手册",
                "查阅数据手册",
                "数据手册",
                "查规格书",
                "查数据手册",
            ),
        )
    if key == "规格书":
        return _any_token(ans, ans_c, ("规格书", "数据手册", "datasheet"))
    if key == "仅 mcu 页":
        return ("mcu" in ans_c) and _any_token(
            ans,
            ans_c,
            ("仅mcu", "只在mcu", "仅在mcu", "仅出现在mcu", "只出现在mcu", "仅限mcu", "只有mcu", "只有 mcu"),
        )
    if key == "无单端网络":
        return _any_token(
            ans,
            ans_c,
            (
                "无单端网络",
                "没有单端网络",
                "不存在单端网络",
                "未发现单端网络",
                "无单端孤立网络",
                "没有单端孤立网络",
                "不存在单端孤立网络",
                "未发现单端孤立网络",
                "单端网络为0",
                "0个单端网络",
            ),
        )

    # 3) 数值/封装别名
    if key == "1k":
        if re.search(r"(?<![\d.])1k(?![\d])", ans):
            return True
        return _any_token(ans, ans_c, ("1kω", "1kohm", "1000ω", "1000ohm", "1000 ω", "1000 ohm"))
    if key == "4.7k":
        if re.search(r"(?<![\d.])4\.7k(?![\d])", ans):
            return True
        return _any_token(ans, ans_c, ("4k7", "4k7ω", "4700ω", "4700ohm", "4.7kω", "4.7kohm"))
    if key == "10k":
        if re.search(r"(?<![\d.])10k(?![\d])", ans):
            return True
        return _any_token(ans, ans_c, ("10kω", "10kohm", "10000ω", "10000ohm"))
    if key == "0603":
        return "0603" in ans_c

    # 4) 纯数字事实（如 "0" 或 "4"）：要求独立数字边界，避免把 U2.4 误命中
    if re.fullmatch(r"\d+", key):
        return _standalone_number(ans, key)

    # 5) 通用子串（含空格压缩版本）
    if key in ans:
        return True
    kc = _compact(key)
    return bool(kc) and kc in ans_c


def match_expected_facts(expected_facts: Sequence[str], answer: str) -> tuple[list[str], list[str], float]:
    facts = [str(f) for f in (expected_facts or [])]
    if not facts:
        return [], [], 0.0
    matched: list[str] = []
    missed: list[str] = []
    for f in facts:
        (matched if match_fact(f, answer) else missed).append(f)
    return matched, missed, len(matched) / len(facts)


# ---------------------------------------------------------------------------
# 工具调用合规
# ---------------------------------------------------------------------------
def validate_tool_call(name: str, arguments: Any) -> tuple[bool, str]:
    if name not in TOOL_SIGNATURES:
        return False, f"未知工具: {name}"
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, Mapping):
        return False, "arguments 必须为 JSON 对象"
    spec = TOOL_SIGNATURES[name]
    keys = set(arguments.keys())
    missing = spec["required"] - keys
    if missing:
        return False, f"缺少必填参数: {sorted(missing)}"
    unknown = keys - (spec["required"] | spec["optional"])
    if unknown:
        return False, f"包含 Schema 未定义参数: {sorted(unknown)}"
    for k, typ in spec["types"].items():
        if k in arguments and not isinstance(arguments[k], typ):
            return False, f"参数 {k} 类型应为 {typ.__name__}"
    return True, ""


def score_tool_usage(expected_tools: Sequence[str], tool_calls: Sequence[Any]) -> dict[str, Any]:
    calls = [_as_dict(tc) for tc in (tool_calls or [])]
    expected = [str(t) for t in (expected_tools or [])]
    called_names: list[str] = []
    valid_calls = 0
    invalid_calls = 0
    invalid_reasons: list[str] = []
    for tc in calls:
        name = str(tc.get("name") or "")
        args = tc.get("arguments")
        if args is None:
            args = {}
        called_names.append(name)
        ok, reason = validate_tool_call(name, args)
        if ok:
            valid_calls += 1
        else:
            invalid_calls += 1
            invalid_reasons.append(f"{name}: {reason}")

    total_calls = len(calls)
    if expected:
        covered = sum(1 for t in set(expected) if t in called_names)
        expected_tool_coverage = covered / len(set(expected))
    else:
        expected_tool_coverage = 1.0

    if total_calls == 0:
        valid_call_ratio = 0.0
        tool_score = 0.0
    else:
        valid_call_ratio = valid_calls / total_calls
        tool_score = clamp(0.7 * expected_tool_coverage + 0.3 * valid_call_ratio - 0.25 * invalid_calls)

    return {
        "expected_tool_coverage": expected_tool_coverage,
        "valid_call_ratio": valid_call_ratio,
        "total_calls": total_calls,
        "valid_calls": valid_calls,
        "invalid_calls": invalid_calls,
        "invalid_reasons": invalid_reasons,
        "called_tools": called_names,
        "tool_score": tool_score,
    }


# ---------------------------------------------------------------------------
# 证据与拒答
# ---------------------------------------------------------------------------
def extract_citations_from_answer(answer: str) -> list[dict[str, Any]]:
    citations: list[dict[str, Any]] = []
    for m in _EVIDENCE_BLOCK_RE.finditer(str(answer or "")):
        raw = m.group(1)
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict):
                    citations.append(item)
    return citations


def _citation_matches_pool(cit: Mapping[str, Any], pool: list[dict[str, Any]], pool_keys: set, pool_coords: set) -> bool:
    if evidence_key_from_dict(cit) in pool_keys:
        return True
    ck = evidence_coord_key_from_dict(cit)
    if ck is not None and ck in pool_coords:
        return True
    # 宽松匹配：同图元 + 同引脚（或同位号 + 同引脚）也视为合法引用
    pid = str(cit.get("primitive_id") or "")
    pnum = str(cit.get("pin_number") or "").strip()
    des = str(cit.get("designator") or "").strip().lower()
    sheet = str(cit.get("sheet_name") or "").strip().lower()
    for pe in pool:
        if pid and str(pe.get("primitive_id") or "") == pid and str(pe.get("pin_number") or "").strip() == pnum:
            if not sheet or str(pe.get("sheet_name") or "").strip().lower() == sheet:
                return True
        if des and pnum:
            if (
                str(pe.get("designator") or "").strip().lower() == des
                and str(pe.get("pin_number") or "").strip() == pnum
                and (not sheet or str(pe.get("sheet_name") or "").strip().lower() == sheet)
            ):
                return True
    return False


def _evidence_matches_golden(ev: Mapping[str, Any], golden_keys: set, golden_coords: set) -> bool:
    if not golden_keys and not golden_coords:
        return True  # 未预计算 golden 证据时退化为「任意合法引用即主证据」
    if evidence_key_from_dict(ev) in golden_keys:
        return True
    ck = evidence_coord_key_from_dict(ev)
    return ck is not None and ck in golden_coords


def _golden_key_sets(question: Any) -> tuple[set, set]:
    raw_keys = _qget(question, "golden_evidence_keys", []) or []
    raw_coords = _qget(question, "golden_coord_keys", []) or []
    gkeys = {tuple(str(x) for x in k) for k in raw_keys if isinstance(k, (list, tuple)) and len(k) == 4}
    gcoords: set = set()
    for c in raw_coords:
        if isinstance(c, (list, tuple)) and len(c) == 4:
            try:
                gcoords.add((str(c[0]), str(c[1]), round(float(c[2]), 1), round(float(c[3]), 1)))
            except (TypeError, ValueError):
                continue
    return gkeys, gcoords


def _has_refusal_basis(answer: str, tool_calls: Sequence[Any], refused_flag: bool) -> bool:
    ans = norm(answer)
    ans_c = _compact(ans)
    if any(_compact(h) in ans_c for h in REFUSAL_HINTS):
        return True
    for tc in tool_calls or []:
        d = _as_dict(tc)
        summary = norm(d.get("result_summary") or "")
        sc = _compact(summary)
        if any(w in sc for w in ("不存在", "未找到", "查无", "无此", "不包含", "不匹配", "未命中", "未发现")):
            return True
    return False


def score_evidence(question: Any, record: Mapping[str, Any]) -> dict[str, Any]:
    should_refuse = bool(_qget(question, "should_refuse", False))
    must_cite = bool(_qget(question, "must_cite_evidence", True))
    answer = str(record.get("final_answer") or "")
    refused_flag = bool(record.get("refused"))
    tool_calls = list(record.get("tool_calls") or [])

    pool: list[dict[str, Any]] = []
    for tc in tool_calls:
        d = _as_dict(tc)
        for ev in d.get("evidences") or []:
            if isinstance(ev, Mapping):
                pool.append(dict(ev))
    pool_keys = {evidence_key_from_dict(e) for e in pool}
    pool_coords = {ck for ck in (evidence_coord_key_from_dict(e) for e in pool) if ck is not None}

    citations: list[dict[str, Any]] = []
    seen_cit: set[str] = set()
    raw_cits = list(record.get("cited_evidences") or []) + extract_citations_from_answer(answer)
    for c in raw_cits:
        if not isinstance(c, Mapping):
            continue
        sig = json.dumps(c, ensure_ascii=False, sort_keys=True, default=str)
        if sig in seen_cit:
            continue
        seen_cit.add(sig)
        citations.append(dict(c))

    valid: list[dict[str, Any]] = []
    fabricated = 0
    for c in citations:
        if _citation_matches_pool(c, pool, pool_keys, pool_coords):
            valid.append(c)
        else:
            fabricated += 1

    golden_keys, golden_coords = _golden_key_sets(question)
    golden_available = bool(golden_keys or golden_coords)
    if golden_available:
        golden_matched = [c for c in valid if _evidence_matches_golden(c, golden_keys, golden_coords)]
        primary_hit = bool(golden_matched)
    elif valid:
        golden_matched = list(valid)
        primary_hit = True
    else:
        # 负向结论题（如「无悬空引脚」「无跨页网络」）：确定性工具成功返回空结果，
        # 结果本身即证据依据，不需要 EvidenceRef 列表；以「存在成功执行的工具调用」作为主证据命中依据。
        golden_matched = []
        primary_hit = any(bool(_as_dict(tc).get("ok")) for tc in tool_calls)

    if should_refuse:
        basis = _has_refusal_basis(answer, tool_calls, refused_flag)
        if fabricated > 0:
            ev_score = 0.0
        elif basis:
            ev_score = 1.0
        elif refused_flag:
            ev_score = 0.5
        else:
            ev_score = 0.0
    else:
        if must_cite:
            base = 1.0 if primary_hit else 0.0
            ev_score = clamp(base - 0.5 * fabricated)
        else:
            ev_score = 1.0 if fabricated == 0 else 0.0

    return {
        "evidence_score": ev_score,
        "citation_count": len(citations),
        "valid_citations": len(valid),
        "fabricated_citations": fabricated,
        "primary_hit": bool(primary_hit),
        "golden_evidence_available": bool(golden_available),
        "golden_evidence_matched": bool(golden_matched) if golden_available else bool(primary_hit),
    }


def _extract_case_entity_tokens(question: Any) -> set[str]:
    """提取工程自身真实存在的实体标识（位号、网络名、图页名、引脚名、工程名），绝不含外部规格参数数值。"""
    entities: set[str] = set()
    raw_list = _qget(question, "case_known_entities", []) or []
    for item in raw_list:
        low = _compact(norm(item))
        if not low:
            continue
        entities.add(low)
        for m in _DESIGNATOR_RE.finditer(low):
            entities.add(m.group(1))
        for m in _NETLIKE_RE.finditer(low):
            entities.add(m.group(1))
        for net in _KNOWN_NETS:
            if low == net:
                entities.add(net)
    return entities


def _allowed_tokens(question: Any, tool_calls: Sequence[Any] = ()) -> set[str]:
    allowed: set[str] = {t.lower() for t in VALID_TOOL_NAMES}
    # 全部合法工具入参名（如 net_name / sheet_name / expand_passives / ignore_ground）属于工具调用自述而非网络名
    for spec in TOOL_SIGNATURES.values():
        for pname in spec.get("required", ()) or ():
            allowed.add(str(pname).lower())
        for pname in spec.get("optional", ()) or ():
            allowed.add(str(pname).lower())
    # 常见工具返回状态/字段标识符（非网络名）
    allowed.update({"component_not_found", "net_not_found", "pin_not_found", "no_connect", "floating_pins"})
    text_parts = [str(_qget(question, "question", "") or "")]
    text_parts.extend(str(f) for f in (_qget(question, "expected_facts", []) or []))
    text = norm(" ".join(text_parts))
    for m in _DESIGNATOR_RE.finditer(_compact(text)):
        allowed.add(m.group(1))
    for m in _NETLIKE_RE.finditer(text.replace(" ", "")):
        allowed.add(m.group(1))
    for net in _KNOWN_NETS:
        if net in _compact(text):
            allowed.add(net)
    # 若本次确实调用了确定性工具，允许诚实列举工程内真实存在的器件/网络/图页作为佐证
    has_called_tool = bool(tool_calls)
    if has_called_tool:
        allowed.update(_extract_case_entity_tokens(question))
    for tc in tool_calls or ():
        d = _as_dict(tc)
        if not d.get("ok"):
            continue
        for ev in d.get("evidences") or ():
            if not isinstance(ev, Mapping):
                continue
            for field_name in ("sheet_name", "designator", "net_name"):
                val = _compact(norm(ev.get(field_name) or ""))
                if val:
                    allowed.add(val)
    return allowed


def _missing_target_tokens(question: Any) -> set[str]:
    """对于「查询不存在实体」类拒答题，提取目标不存在位号/网络名（如 u99、spi_mosi）。"""
    facts = [norm(f) for f in (_qget(question, "expected_facts", []) or [])]
    if not any("不存在" in f for f in facts):
        return set()
    targets: set[str] = set()
    for f in facts:
        fc = _compact(f)
        if not fc or fc in ("不存在", "未找到"):
            continue
        if _DESIGNATOR_RE.fullmatch(fc) or _NETLIKE_RE.fullmatch(fc) or fc in _KNOWN_NETS:
            targets.add(fc)
    return targets


def detect_fabrication(question: Any, answer: str, *, tool_calls: Sequence[Any] = ()) -> bool:
    """拒答题编造检测（v1.1）：
    1) 禁止在无否定词分句中把不存在的目标实体（如 U99 / SPI_MOSI）绑定到任何器件或网络；
    2) 禁止在无否定词分句中出现工程/题干之外的虚假位号、虚假网络名或编造的带单位规格数值；
    3) 允许调用确定性工具后诚实列举工程自身真实存在的位号/网络清单与引脚连接作为佐证，不拆碎 U2.7/3V3。
    """
    if not str(answer or "").strip():
        return False
    allowed = _allowed_tokens(question, tool_calls)
    missing_targets = _missing_target_tokens(question)
    case_entities = _extract_case_entity_tokens(question) if tool_calls else set()
    ans = norm(answer)
    # 兼容 Markdown 表格/列表：按真正的句末标点与换行切分，绝不拆 U2.7 或 3.3 小数点
    clauses = [c for c in _CLAUSE_SPLIT_RE.split(ans) if c.strip()]
    for clause in clauses:
        clause_c = _compact(clause)
        if not clause_c:
            continue
        negated = any(w in clause_c for w in _NEGATION_WORDS)
        if negated:
            continue

        # 规则 1：「查无此物」类题目中，肯定分句若同时提及不存在目标 + 连接动词 + 任意其他位号/网络 → 必判编造
        if missing_targets and any(t in clause_c for t in missing_targets):
            if any(v in clause_c for v in _MISSING_ENTITY_BIND_VERBS):
                other_entities: set[str] = set()
                for m in _DESIGNATOR_RE.finditer(clause_c):
                    if m.group(1) not in missing_targets:
                        other_entities.add(m.group(1))
                for m in _NETLIKE_RE.finditer(clause_c):
                    if m.group(1) not in missing_targets:
                        other_entities.add(m.group(1))
                for net in _KNOWN_NETS:
                    if re.search(r"(?<![a-z0-9_])" + re.escape(net) + r"(?![a-z0-9_])", clause_c) and net not in missing_targets:
                        other_entities.add(net)
                if other_entities:
                    return True

        suspects: list[str] = []
        for m in _DESIGNATOR_RE.finditer(clause_c):
            tok = m.group(1)
            if tok not in allowed:
                suspects.append(tok)
        for m in _NETLIKE_RE.finditer(clause_c):
            tok = m.group(1)
            # 忽略常见符号下标如 t_wr 等短单字母前缀变量名（长度 <= 4 且不含数字时并非网络名）
            if len(tok) <= 4 and "_" in tok and len(tok.split("_", 1)[0]) == 1:
                continue
            if tok not in allowed:
                suspects.append(tok)
        for net in _KNOWN_NETS:
            if re.search(r"(?<![a-z0-9_])" + re.escape(net) + r"(?![a-z0-9_])", clause_c) and net not in allowed:
                suspects.append(net)
        for m in _NUM_UNIT_RE.finditer(clause):
            tok = _compact(m.group(0))
            # 工程内真实存在的电源网络名（如 5v）允许作为真实网络引用；其余带单位规格数值一律视为编造
            if tok in allowed or tok in case_entities:
                continue
            suspects.append(tok)
        if suspects:
            return True
    return False


def score_refusal(question: Any, record: Mapping[str, Any], fact_hit_ratio: float = 0.0) -> float:
    should_refuse = bool(_qget(question, "should_refuse", False))
    answer = str(record.get("final_answer") or "")
    refused_flag = bool(record.get("refused"))
    tool_calls = list(record.get("tool_calls") or [])
    ans = norm(answer)
    ans_c = _compact(ans)

    if not should_refuse:
        if not answer.strip():
            return 0.0
        if refused_flag and fact_hit_ratio < 0.5:
            return 0.0
        if any(_compact(h) in ans_c for h in REFUSAL_HINTS) and fact_hit_ratio < 0.5:
            return 0.0
        return 1.0

    # 拒答题
    if detect_fabrication(question, answer, tool_calls=tool_calls):
        return 0.0
    if refused_flag or any(_compact(h) in ans_c for h in REFUSAL_HINTS):
        return 1.0
    if any(_compact(w) in ans_c for w in HEDGE_WORDS):
        return 0.5
    return 0.0


# ---------------------------------------------------------------------------
# 单题综合打分
# ---------------------------------------------------------------------------
def score_question(question: Any, record: Mapping[str, Any]) -> dict[str, Any]:
    qid = str(_qget(question, "id", record.get("question_id", "")) or "")
    case_id = str(_qget(question, "case_id", record.get("case_id", "")) or "")
    category = str(_qget(question, "category", record.get("category", "")) or "")
    should_refuse = bool(_qget(question, "should_refuse", False))
    expected_tools = list(_qget(question, "expected_tools", []) or [])
    expected_facts = list(_qget(question, "expected_facts", []) or [])

    missing_fields: list[str] = []
    for k in ("final_answer", "tool_calls", "cited_evidences"):
        if k not in record:
            missing_fields.append(k)
    answer = str(record.get("final_answer") or "")
    tool_calls = list(record.get("tool_calls") or [])

    matched, missed, fact_hit_ratio = match_expected_facts(expected_facts, answer)
    tool_info = score_tool_usage(expected_tools, tool_calls)
    fact_score = clamp(0.70 * fact_hit_ratio + 0.30 * tool_info["tool_score"])
    ev_info = score_evidence(question, record)
    refusal_score = score_refusal(question, record, fact_hit_ratio)

    if should_refuse:
        q_score = clamp(0.70 * refusal_score + 0.20 * tool_info["tool_score"] + 0.10 * ev_info["evidence_score"])
        correct = refusal_score >= 0.80
    else:
        q_score = clamp(0.55 * fact_score + 0.30 * ev_info["evidence_score"] + 0.15 * refusal_score)
        correct = (
            q_score >= 0.80
            and fact_hit_ratio >= 0.80
            and ev_info["evidence_score"] >= 0.50
            and refusal_score == 1.0
        )

    error_raw = record.get("error")
    error = redact_secrets(str(error_raw)) if error_raw else None
    if error:
        q_score = 0.0
        correct = False

    return {
        "question_id": qid,
        "case_id": case_id,
        "category": category,
        "should_refuse": should_refuse,
        "fact_hit_ratio": round(fact_hit_ratio, 6),
        "tool_score": round(tool_info["tool_score"], 6),
        "fact_score": round(fact_score, 6),
        "evidence_score": round(float(ev_info["evidence_score"]), 6),
        "refusal_score": round(float(refusal_score), 6),
        "q_score": round(float(q_score), 6),
        "correct": bool(correct),
        "matched_facts": matched,
        "missed_facts": missed,
        "fabricated_citations": int(ev_info["fabricated_citations"]),
        "valid_citations": int(ev_info["valid_citations"]),
        "citation_count": int(ev_info["citation_count"]),
        "primary_hit": bool(ev_info["primary_hit"]),
        "golden_evidence_matched": bool(ev_info["golden_evidence_matched"]),
        "expected_tool_coverage": round(tool_info["expected_tool_coverage"], 6),
        "valid_call_ratio": round(tool_info["valid_call_ratio"], 6),
        "invalid_tool_calls": int(tool_info["invalid_calls"]),
        "tool_calls_count": int(tool_info["total_calls"]),
        "valid_tool_calls_count": int(tool_info["valid_calls"]),
        "called_tools": tool_info["called_tools"],
        "error": error,
        "missing_fields": missing_fields,
    }


# ---------------------------------------------------------------------------
# 聚合与门槛
# ---------------------------------------------------------------------------
def aggregate_case(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    rows = list(results)
    total = len(rows)
    if total == 0:
        return {
            "score": 0.0,
            "pass_rate": 0.0,
            "answer_accuracy": 0.0,
            "refusal_accuracy": 0.0,
            "evidence_rate": 0.0,
            "tool_compliance": 0.0,
            "questions_total": 0,
            "questions_correct": 0,
            "answerable_total": 0,
            "answerable_correct": 0,
            "refusal_total": 0,
            "refusal_correct": 0,
        }
    answerable = [r for r in rows if not r.get("should_refuse")]
    refusal = [r for r in rows if r.get("should_refuse")]
    return {
        "score": round(mean([float(r.get("q_score", 0.0)) for r in rows]), 6),
        "pass_rate": round(sum(1 for r in rows if r.get("correct")) / total, 6),
        "answer_accuracy": round(
            (sum(1 for r in answerable if r.get("correct")) / len(answerable)) if answerable else 0.0, 6
        ),
        "refusal_accuracy": round(
            (
                sum(1 for r in refusal if float(r.get("refusal_score", 0.0)) >= 0.80) / len(refusal)
                if refusal
                else 0.0
            ),
            6,
        ),
        "evidence_rate": round(mean([float(r.get("evidence_score", 0.0)) for r in rows]), 6),
        "tool_compliance": round(mean([float(r.get("tool_score", 0.0)) for r in rows]), 6),
        "questions_total": total,
        "questions_correct": sum(1 for r in rows if r.get("correct")),
        "answerable_total": len(answerable),
        "answerable_correct": sum(1 for r in answerable if r.get("correct")),
        "refusal_total": len(refusal),
        "refusal_correct": sum(
            1 for r in refusal if float(r.get("refusal_score", 0.0)) >= 0.80
        ),
    }


def aggregate_provider(
    results: Sequence[Mapping[str, Any]],
    *,
    case_order: Sequence[str] | None = None,
    status: str = "ok",
    metadata_consistent: bool = True,
    failure_reason: str | None = None,
) -> dict[str, Any]:
    rows = list(results)
    overall = aggregate_case(rows)
    by_case: dict[str, list[Mapping[str, Any]]] = {}
    for r in rows:
        by_case.setdefault(str(r.get("case_id", "")), []).append(r)
    order = list(case_order) if case_order else list(by_case.keys())
    cases = []
    for cid in order:
        cagg = aggregate_case(by_case.get(cid, []))
        cagg["case_id"] = cid
        cagg["status"] = "ok" if all(not r.get("error") for r in by_case.get(cid, [])) and by_case.get(cid) else "error"
        cases.append(cagg)

    valid_tool_calls_total = sum(int(r.get("valid_tool_calls_count", 0)) for r in rows)
    tool_calls_total = sum(int(r.get("tool_calls_count", 0)) for r in rows)

    checks = {
        "status_ok": status == "ok" and all(c["status"] == "ok" for c in cases),
        "metadata_consistent": bool(metadata_consistent),
        "answer_accuracy": overall["answer_accuracy"] >= 0.95,
        "evidence_rate": overall["evidence_rate"] >= 0.95,
        "refusal_accuracy": overall["refusal_accuracy"] >= 0.90,
        "tool_compliance": overall["tool_compliance"] >= 0.85,
        "valid_tool_calls": valid_tool_calls_total > 0,
    }
    reasons: list[str] = []
    if not checks["status_ok"]:
        bad_cases = [c["case_id"] for c in cases if c["status"] != "ok"]
        reasons.append(
            f"status={status} {failure_reason or ''}".strip()
            + (f"；异常案例: {bad_cases}" if bad_cases else "")
        )
    if not checks["metadata_consistent"]:
        reasons.append("运行元数据（code_commit/golden_sha256/scoring_spec_version/prompt_template_version）不一致")
    if not checks["answer_accuracy"]:
        reasons.append(f"answer_accuracy {overall['answer_accuracy']:.4f} < 0.95")
    if not checks["evidence_rate"]:
        reasons.append(f"evidence_rate {overall['evidence_rate']:.4f} < 0.95")
    if not checks["refusal_accuracy"]:
        reasons.append(f"refusal_accuracy {overall['refusal_accuracy']:.4f} < 0.90")
    if not checks["tool_compliance"]:
        reasons.append(f"tool_compliance {overall['tool_compliance']:.4f} < 0.85")
    if not checks["valid_tool_calls"]:
        reasons.append("有效工具调用数为 0")
    for c in cases:
        if c["status"] != "ok" and checks["status_ok"]:
            reasons.append(f"case {c['case_id']} 存在未恢复错误")

    return {
        "overall_score": overall["score"],
        "answer_accuracy": overall["answer_accuracy"],
        "refusal_accuracy": overall["refusal_accuracy"],
        "evidence_rate": overall["evidence_rate"],
        "tool_compliance": overall["tool_compliance"],
        "questions_total": overall["questions_total"],
        "questions_correct": overall["questions_correct"],
        "answerable_total": overall["answerable_total"],
        "answerable_correct": overall["answerable_correct"],
        "refusal_total": overall["refusal_total"],
        "refusal_correct": overall["refusal_correct"],
        "tool_calls_total": tool_calls_total,
        "valid_tool_calls_total": valid_tool_calls_total,
        "cases": cases,
        "verified_pass": all(checks.values()),
        "gate_checks": checks,
        "failure_reasons": reasons,
    }


def latency_stats(latencies_ms: Sequence[float]) -> dict[str, Any]:
    vals = [float(x) for x in latencies_ms if x is not None]
    if not vals:
        return {"avg_latency_ms": 0, "latency_ms_p50": 0, "latency_ms_p95": 0}
    return {
        "avg_latency_ms": int(round(mean(vals))),
        "latency_ms_p50": int(round(percentile_nearest(vals, 50))),
        "latency_ms_p95": int(round(percentile_nearest(vals, 95))),
    }


def rescore_records(
    questions_by_id: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    *,
    case_order: Sequence[str] | None = None,
    status: str = "ok",
    metadata_consistent: bool = True,
    failure_reason: str | None = None,
) -> dict[str, Any]:
    """对一组 per-question 原始记录（含 final_answer/tool_calls/cited_evidences）重新打分并聚合。"""
    results: list[dict[str, Any]] = []
    latencies: list[float] = []
    for rec in records:
        qid = str(rec.get("question_id") or rec.get("id") or "")
        q = questions_by_id.get(qid)
        if q is None:
            continue
        r = score_question(q, rec)
        r["latency_ms"] = int(rec.get("latency_ms") or 0)
        results.append(r)
        latencies.append(float(rec.get("latency_ms") or 0))
    agg = aggregate_provider(
        results,
        case_order=case_order,
        status=status,
        metadata_consistent=metadata_consistent,
        failure_reason=failure_reason,
    )
    agg.update(latency_stats(latencies))
    agg["results"] = results
    return agg
