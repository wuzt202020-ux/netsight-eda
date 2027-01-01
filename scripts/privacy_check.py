#!/usr/bin/env python3
"""仓库公开上传前隐私与敏感信息自动门禁扫描脚本。

检查所有 Git 跟踪/待提交文本文件，拦截：
1. 本机 Windows/macOS/Linux 真实用户绝对路径（如 C:\\Users\\<name>）
2. 电子邮箱地址（允许 example.com / users.noreply.github.com）
3. 常见 API Key / Token 模式（sk-..., ghp_..., AIza...）
4. 未脱敏的嘉立创工程个人账号字段（若为真实非占位 32 位 hex owner_uuid/creator_uuid）
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

PATTERNS: list[tuple[str, re.Pattern[str], list[str]]] = [
    (
        "本机绝对用户路径",
        re.compile(r"(?:[A-Za-z]:[\\/]+Users[\\/]+(?!<|username|user\b|your)[^\s\"'`\\/]+|/Users/(?!<|username)[^\s\"'`/]+|/home/(?!<|username)[^\s\"'`/]+)"),
        [],
    ),
    (
        "个人电子邮箱",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        ["example.com", "users.noreply.github.com", "localhost"],
    ),
    (
        "疑似 API Key / Token",
        re.compile(r"\b(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z\-_]{20,})\b"),
        [],
    ),
    (
        "未脱敏嘉立创账号 UUID",
        re.compile(r'"(?:owner_uuid|creator_uuid|modifier_uuid)"\s*:\s*"(?!0{32}|anon[0-9a-f]{28})[0-9a-f]{32}"'),
        [],
    ),
]

SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".eext", ".pyc"}


def iter_candidate_files() -> list[Path]:
    res = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    files = []
    for rel in res.stdout.splitlines():
        rel = rel.strip()
        if not rel:
            continue
        p = REPO_ROOT / rel
        if p.is_file() and p.suffix.lower() not in SKIP_SUFFIXES:
            files.append(p)
    return files


def main() -> int:
    findings: list[str] = []
    for path in iter_candidate_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel == "scripts/privacy_check.py":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for label, regex, allow_domains in PATTERNS:
                for m in regex.finditer(line):
                    val = m.group(0)
                    if any(dom in val.lower() for dom in allow_domains):
                        continue
                    findings.append(f"[{label}] {rel}:{lineno} -> {val}")

    if findings:
        print(f"FAIL: 发现 {len(findings)} 处疑似隐私/敏感信息，禁止推送：")
        for f in findings:
            print("  -", f)
        return 1

    print(f"PASS: 已扫描全部候选文件，未发现个人隐私或密钥泄露。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
