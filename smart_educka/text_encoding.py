from __future__ import annotations

import re

MOJIBAKE_MARKERS = ("Ã", "Â", "â", "€", "™", "�")
KNOWN_REPLACEMENTS = {
    "Scolarit�": "Scolarité",
    "ScolaritÃ©": "Scolarité",
}
ORDINAL_PATTERNS = (
    (re.compile(r"(?P<number>\d+)�re"), r"\g<number>ère"),
    (re.compile(r"(?P<number>\d+)�me"), r"\g<number>ème"),
)


def _badness(value: str) -> int:
    return sum(value.count(marker) for marker in MOJIBAKE_MARKERS)


def _decode_utf8_mojibake(value: str) -> str:
    if not any(marker in value for marker in ("Ã", "Â", "â", "€", "™")):
        return value

    candidates = []
    for source_encoding in ("latin-1", "cp1252"):
        try:
            candidates.append(value.encode(source_encoding).decode("utf-8"))
        except UnicodeError:
            continue

    if not candidates:
        return value

    return min(candidates, key=_badness)


def repair_text_encoding(value: str) -> str:
    if not isinstance(value, str) or not value:
        return value

    repaired = _decode_utf8_mojibake(value)
    for bad, good in KNOWN_REPLACEMENTS.items():
        repaired = repaired.replace(bad, good)

    for pattern, replacement in ORDINAL_PATTERNS:
        repaired = pattern.sub(replacement, repaired)

    return repaired
