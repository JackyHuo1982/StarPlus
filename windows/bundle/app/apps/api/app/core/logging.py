"""结构化脱敏日志模块（严禁记录题图、题干原文、学生作答、令牌、签名 URL 或 API 密钥）。"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

# 严禁在日志中输出明文的敏感键名（小写匹配）
_FORBIDDEN_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "api_key_encrypted",
        "secret",
        "secret_key",
        "password",
        "passwd",
        "token",
        "admin_token",
        "authorization",
        "cookie",
        "signed_url",
        "presigned_url",
        "image",
        "image_base64",
        "image_bytes",
        "raw_image",
        "stem_md",
        "stem_plain",
        "private_stem_md",
        "answer_md",
        "solution_md",
        "student_answer",
        "user_wrong_answer",
        "prompt",
        "system_prompt",
        "messages",
        "content_md",
    }
)

# 文本中可能泄露的密钥/凭据正则脱敏
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(bearer\s+)[a-z0-9._\-+/=]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"\bsk-[a-zA-Z0-9_\-]{12,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)[^\s,;\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]+"), "[REDACTED_IMAGE_DATA_URI]"),
)


def _redact_string(text: str) -> str:
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def sanitize_log_payload(value: Any, *, _depth: int = 0) -> Any:
    """递归脱敏日志字典/列表，拦截题图、题干与密钥字段。"""
    if _depth > 6:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if key_lower in _FORBIDDEN_KEYS or any(
                sensitive in key_lower for sensitive in ("api_key", "secret", "password", "token")
            ):
                sanitized[str(k)] = "[REDACTED]"
            else:
                sanitized[str(k)] = sanitize_log_payload(v, _depth=_depth + 1)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [sanitize_log_payload(item, _depth=_depth + 1) for item in value[:50]]
    if isinstance(value, bytes):
        return f"[BYTES:{len(value)}]"
    if isinstance(value, str):
        return _redact_string(value)
    return value


class StructuredJsonFormatter(logging.Formatter):
    """输出单行 JSON 脱敏日志，便于按 request_id / solve_id 串联指标。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": _redact_string(record.getMessage()),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(sanitize_log_payload(extra_fields))
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            payload["exc_msg"] = _redact_string(str(record.exc_info[1]))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    """初始化全局结构化脱敏日志。"""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredJsonFormatter())

    root.handlers.clear()
    root.addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
