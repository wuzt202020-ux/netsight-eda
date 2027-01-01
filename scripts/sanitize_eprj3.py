#!/usr/bin/env python3
"""将待公开提交的 `.eprj3` 工程目录自动脱敏（清理个人账号 UUID 与客户端标识）。

用法：
  python scripts/sanitize_eprj3.py <eprj3_project_dir>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ANON_UUID_32 = "00000000000000000000000000000000"
ANON_CLIENT_16 = "0000000000000000"


def sanitize_index(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("owner_uuid", "creator_uuid", "modifier_uuid"):
        if key in data and isinstance(data[key], str) and len(data[key]) == 32:
            data[key] = ANON_UUID_32
    owner = data.get("profile", {}).get("owner")
    if isinstance(owner, dict) and isinstance(owner.get("uuid"), str):
        owner["uuid"] = ANON_UUID_32
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sanitize_record_file(path: Path) -> None:
    out_lines: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        trailing = raw.endswith("|")
        line = raw[:-1] if trailing else raw
        if "||" not in line:
            out_lines.append(raw)
            continue
        head_s, body_s = line.split("||", 1)
        try:
            head = json.loads(head_s)
            body = json.loads(body_s) if body_s.strip() else None
        except json.JSONDecodeError:
            out_lines.append(raw)
            continue
        if head.get("type") == "DOCHEAD" and isinstance(body, dict):
            if "client" in body:
                body["client"] = ANON_CLIENT_16
            if isinstance(body.get("user"), dict) and "uuid" in body["user"]:
                body["user"]["uuid"] = ANON_CLIENT_16
            rebuilt = (
                json.dumps(head, ensure_ascii=False, separators=(",", ":"))
                + "||"
                + json.dumps(body, ensure_ascii=False, separators=(",", ":"))
                + ("|" if trailing else "")
            )
            out_lines.append(rebuilt)
        else:
            out_lines.append(raw)
    path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def main() -> int:
    if len(sys.argv) != 2:
        print("用法: python scripts/sanitize_eprj3.py <eprj3_project_dir>", file=sys.stderr)
        return 2
    root = Path(sys.argv[1]).expanduser().resolve()
    if not root.is_dir():
        print(f"错误: 目录不存在 {root}", file=sys.stderr)
        return 2

    count = 0
    for idx in root.glob("*.eprj3"):
        sanitize_index(idx)
        count += 1
    for ext in ("*.esch2", "*.ecfg", "*.epcb2", "*.epan2"):
        for f in root.rglob(ext):
            sanitize_record_file(f)
            count += 1
    print(f"已完成脱敏清洗，共处理 {count} 个文件：{root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
