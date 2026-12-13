"""Redaction middleware for logs, exceptions and trace/usage payloads (spec §5.4).

Scrubs: Groq keys (`gsk_…`), Authorization / Bearer credentials, api-key style assignments, email
addresses, explicitly registered secrets, and absolute home-directory prefixes (Windows, Git-Bash and
POSIX forms) which are rewritten to `~`.
"""
from __future__ import annotations

import logging
import re
import threading
import traceback
from pathlib import Path
from typing import Any

MASK = "***REDACTED***"
SENSITIVE_KEYS = frozenset({"authorization", "api_key", "apikey", "x-api-key", "groq_api_key", "cookie",
                            "set-cookie", "proxy-authorization", "password", "secret", "token"})

_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"gsk_[A-Za-z0-9]{10,}"), "gsk_" + MASK),
    (re.compile(r"(?i)\b(bearer)\s+(?!\*\*\*REDACTED)[A-Za-z0-9._~+/=\-]{6,}"), r"\1 " + MASK),
    (re.compile(r"(?i)((?:proxy-)?authorization\s*[:=]\s*)(?!bearer\b)(?!\*\*\*REDACTED)[^\s,;'\"}]+"), r"\1" + MASK),
    (re.compile(r"(?i)([\"']?(?:groq_api_key|api[_-]?key|x-api-key|access[_-]?token|secret)[\"']?\s*[:=]\s*[\"']?)"
                r"(?!\*\*\*REDACTED)[^\s\"',;}]+"), r"\1" + MASK),
    (re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"), "<redacted-email>"),
    # Home directories → "~" (Windows drive form, escaped-backslash JSON form, Git-Bash /c/Users, POSIX).
    (re.compile(r"(?i)\b[A-Z]:(?:\\\\|\\|/)+Users(?:\\\\|\\|/)+[^\\/\s\"':;|]+"), "~"),
    (re.compile(r"(?i)(?<![\w])/[a-z]/Users/[^/\s\"':;|]+"), "~"),
    (re.compile(r"(?<![\w.])/(?:home|Users)/[^/\s\"':;|]+"), "~"),
]

_secrets: set[str] = set()
_lock = threading.Lock()


def register_secret(value: str | None) -> None:
    """Mask an exact secret value wherever it appears (e.g. the loaded GROQ_API_KEY)."""
    if value and len(value) >= 6:
        with _lock:
            _secrets.add(value)


def contains_registered_secret(text: str) -> bool:
    """True if any exact registered secret occurs in ``text`` (used to refuse writes that must stay verbatim)."""
    with _lock:
        secrets = tuple(_secrets)
    return any(s in text for s in secrets)


def _home_variants() -> list[str]:
    try:
        home = str(Path.home())
    except RuntimeError:  # pragma: no cover - no home in some sandboxes
        return []
    forms = {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}
    if len(home) > 2 and home[1] == ":":
        forms.add("/" + home[0].lower() + home[2:].replace("\\", "/"))
    return sorted(forms, key=len, reverse=True)


def redact_text(text: str) -> str:
    if not text:
        return text
    with _lock:
        secrets = sorted(_secrets, key=len, reverse=True)
    for s in secrets:
        text = text.replace(s, MASK)
    for home in _home_variants():
        text = re.sub(re.escape(home) + r"(?=$|[\\/\s\"':;|])", "~", text, flags=re.IGNORECASE)
    for pattern, repl in _RULES:
        text = pattern.sub(repl, text)
    return text


def redact(obj: Any) -> Any:
    """Recursively redact strings; mask values of sensitive keys entirely."""
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            key = redact_text(k) if isinstance(k, str) else k
            if isinstance(k, str) and k.lower() in SENSITIVE_KEYS and v not in (None, ""):
                out[key] = MASK
            else:
                out[key] = redact(v)
        return out
    if isinstance(obj, (list, tuple)):
        return type(obj)(redact(v) for v in obj)
    return obj


def redact_exception(exc: BaseException) -> str:
    """Formatted traceback with secrets, emails and home paths scrubbed."""
    return redact_text("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))


class RedactingFormatter(logging.Formatter):
    """Redacts the fully formatted record, including exception text and stack info."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def install_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for noisy in ("httpx", "httpcore"):     # httpx logs full URLs/headers at DEBUG
        logging.getLogger(noisy).setLevel(logging.WARNING)
