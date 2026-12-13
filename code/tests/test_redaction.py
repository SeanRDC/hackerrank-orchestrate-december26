from __future__ import annotations

import logging

from agent.redaction import (MASK, RedactingFormatter, redact, redact_exception, redact_text, register_secret)
from tests.conftest import FAKE_KEY


def test_groq_keys_and_bearer_tokens() -> None:
    out = redact_text(f"key={FAKE_KEY} Authorization: Bearer {FAKE_KEY} raw {FAKE_KEY}")
    assert FAKE_KEY not in out and "gsk_T3st" not in out
    assert redact_text("Authorization: Bearer abc.def-ghi_123") == f"Authorization: Bearer {MASK}"
    assert redact_text("authorization=sk-live-xyz123") == f"authorization={MASK}"
    assert redact_text('{"api_key": "hunter2-abcdef"}') == '{"api_key": "' + MASK + '"}'


def test_emails() -> None:
    assert redact_text("contact jane.doe+x@example.co.uk now") == "contact <redacted-email> now"


def test_windows_posix_and_gitbash_home_paths() -> None:
    assert redact_text(r"C:\Users\someone\Documents\repo\x.py") == r"~\Documents\repo\x.py"
    assert redact_text("C:/Users/someone/AppData/x") == "~/AppData/x"
    assert redact_text(r'"C:\\Users\\someone\\proj"') == r'"~\\proj"'       # JSON-escaped form
    assert redact_text("/c/Users/someone/proj") == "~/proj"
    assert redact_text("/home/someone/proj and /Users/other/x") == "~/proj and ~/x"


def test_registered_secret_and_nested_payloads() -> None:
    register_secret("custom-secret-value-123")
    payload = {"Authorization": "Bearer whatever", "nested": [{"msg": "custom-secret-value-123 leaked"}],
               "headers": {"X-Api-Key": "abc"}, "count": 3}
    out = redact(payload)
    assert out["Authorization"] == MASK and out["headers"]["X-Api-Key"] == MASK
    assert out["nested"][0]["msg"] == f"{MASK} leaked" and out["count"] == 3


def test_exceptions_and_log_records_are_scrubbed() -> None:
    try:
        raise RuntimeError(f"boom {FAKE_KEY} at C:\\Users\\someone\\x")
    except RuntimeError as exc:
        text = redact_exception(exc)
    assert FAKE_KEY not in text and "someone" not in text
    record = logging.LogRecord("t", logging.ERROR, __file__, 1, "auth %s", (f"Bearer {FAKE_KEY}",), None)
    assert FAKE_KEY not in RedactingFormatter("%(message)s").format(record)


def test_ordinary_text_untouched() -> None:
    text = "ad_12 in scope_110 cost $9.00 per order; 3 of 25 uninstalls (12%)."
    assert redact_text(text) == text
