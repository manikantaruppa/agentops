from __future__ import annotations

import re
from typing import List, Tuple


EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
PHONE_RE = re.compile(r"\b(\+?\d[\d\s().-]{7,}\d)\b")


def detect_pii(text: str) -> List[Tuple[str, str]]:
    matches: List[Tuple[str, str]] = []
    for match in EMAIL_RE.findall(text or ""):
        matches.append(("email", match))
    for match in PHONE_RE.findall(text or ""):
        matches.append(("phone", match))
    return matches


def redact_pii(text: str) -> str:
    if not text:
        return text
    redacted = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    redacted = PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    return redacted
