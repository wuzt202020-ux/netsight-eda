"""统一多厂商大模型对话适配层（纯 Python 标准库实现，兼容 OpenAI Chat Completions 协议）。

支持 DeepSeek、阿里云百炼（通义千问）、智谱 GLM、月之暗面 Kimi、硅基流动、
OpenAI 及本地 Ollama / llama.cpp 等所有 OpenAI 兼容接口；内置密钥脱敏与 429/5xx 退避重试。
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\bAQ\.[A-Za-z0-9._\-]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{12,}\b", re.IGNORECASE),
    re.compile(r"(api[_-]?key[\"']?\s*[:=]\s*[\"']?)([^\"'\s,}]{8,})", re.IGNORECASE),
    re.compile(r"([?&]key=)([^&\s\"']{8,})", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    """脱敏日志或错误消息中的潜在密钥与 Authorization 头，避免泄露。"""
    out = str(text)
    out = _SECRET_PATTERNS[0].sub("<REDACTED_KEY>", out)
    out = _SECRET_PATTERNS[1].sub("<REDACTED_KEY>", out)
    out = _SECRET_PATTERNS[2].sub("<REDACTED_KEY>", out)
    out = _SECRET_PATTERNS[3].sub("Bearer <REDACTED_TOKEN>", out)
    out = _SECRET_PATTERNS[4].sub(r"\1<REDACTED>", out)
    out = _SECRET_PATTERNS[5].sub(r"\1<REDACTED>", out)
    return out


def load_dotenv_if_present(start_dir: str | Path | None = None) -> None:
    """轻量读取本地 `.env` 文件中尚未设置的环境变量（绝不覆盖已有环境变量）。"""
    candidates = []
    if start_dir is not None:
        candidates.append(Path(start_dir) / ".env")
    candidates.append(Path.cwd() / ".env")
    for env_path in candidates:
        if not env_path.is_file():
            continue
        for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and v and not os.environ.get(k):
                os.environ[k] = v
        break


@dataclass
class ProviderConfig:
    """厂商接入配置（仅保存环境变量名，不保存明文密钥）。"""

    id: str
    vendor: str
    model: str
    base_url: str
    api_key_env: str
    adapter: str = "openai_compat"
    model_version: str = ""
    temperature: float | None = 0.0
    max_tokens: int = 2048
    timeout_sec: float = 120.0
    retries: int = 4

    @classmethod
    def deepseek_default(cls) -> "ProviderConfig":
        load_dotenv_if_present()
        return cls(
            id="deepseek",
            vendor="DeepSeek",
            model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
            base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
            api_key_env="DEEPSEEK_API_KEY",
            model_version=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        )


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments_raw: str


@dataclass
class ChatResponse:
    content: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    model_reported: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    raw_message: dict[str, Any] = field(default_factory=dict)
    retries_used: int = 0


class ChatAdapter(Protocol):
    config: ProviderConfig

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ChatResponse:
        ...


class OpenAICompatAdapter:
    """基于 urllib 的零依赖 OpenAI Chat Completions 兼容客户端。"""

    def __init__(self, config: ProviderConfig) -> None:
        load_dotenv_if_present()
        self.config = config

    def _resolve_api_key(self) -> str:
        if not self.config.api_key_env:
            return "local-no-key"
        candidates = [
            name.strip()
            for name in re.split(r"[,|]", self.config.api_key_env)
            if name.strip()
        ]
        for env_name in candidates:
            key = os.environ.get(env_name, "").strip()
            if key:
                return key
        raise RuntimeError(
            f"缺少厂商 {self.config.vendor} 的环境变量 {self.config.api_key_env}，"
            f"请在本地 `.env` 或系统环境变量中配置后重试。"
        )

    @staticmethod
    def _retry_wait_seconds(code: int, attempt: int, headers: Any = None) -> float:
        base = (4.0 if code == 429 else 2.0) * (2**attempt)
        retry_after = 0.0
        if headers is not None:
            raw_ra = headers.get("Retry-After") or headers.get("retry-after")
            if raw_ra:
                try:
                    retry_after = float(str(raw_ra).strip())
                except ValueError:
                    retry_after = 0.0
        return min(max(base, retry_after), 65.0)

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ChatResponse:
        api_key = self._resolve_api_key()
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "max_tokens": self.config.max_tokens,
        }
        if self.config.temperature is not None:
            payload["temperature"] = self.config.temperature
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        last_err: Exception | None = None
        for attempt in range(self.config.retries + 1):
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.config.timeout_sec) as resp:
                    raw_text = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw_text)
                choice = (data.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                content = msg.get("content") or ""
                parsed_tcs: list[ToolCallRequest] = []
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    parsed_tcs.append(
                        ToolCallRequest(
                            id=str(tc.get("id") or ""),
                            name=str(fn.get("name") or ""),
                            arguments_raw=str(fn.get("arguments") or "{}"),
                        )
                    )
                usage_raw = data.get("usage") or {}
                usage = {
                    "prompt_tokens": int(usage_raw.get("prompt_tokens") or 0),
                    "completion_tokens": int(usage_raw.get("completion_tokens") or 0),
                    "total_tokens": int(usage_raw.get("total_tokens") or 0),
                }
                return ChatResponse(
                    content=str(content),
                    tool_calls=parsed_tcs,
                    model_reported=str(data.get("model") or self.config.model),
                    usage=usage,
                    raw_message=msg,
                    retries_used=attempt,
                )
            except urllib.error.HTTPError as exc:
                err_body = ""
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")[:300]
                except Exception:
                    pass
                last_err = RuntimeError(
                    redact_secrets(f"HTTP {exc.code} 调用 {self.config.vendor} 失败: {err_body}")
                )
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.config.retries:
                    time.sleep(self._retry_wait_seconds(exc.code, attempt, getattr(exc, "headers", None)))
                    continue
                raise last_err from None
            except Exception as exc:
                last_err = RuntimeError(redact_secrets(f"调用 {self.config.vendor} 异常: {exc}"))
                if attempt < self.config.retries:
                    time.sleep(self._retry_wait_seconds(500, attempt))
                    continue
                raise last_err from None

        raise last_err or RuntimeError("未知调用异常")
